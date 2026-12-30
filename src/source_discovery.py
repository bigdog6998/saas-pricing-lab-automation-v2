"""Discover topic-relevant public research pages using grounded web search.

The curated source catalogue is not a discovery boundary. Search results are
untrusted candidates; evidence requires safe fetching, deduplication, and
claim-appropriate source-quality review.
"""
import hashlib
import ipaddress
import os
import re
import ssl
from html.parser import HTMLParser
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urljoin, urlparse

from google import genai
from google.genai import types

from .gemini_retry import (
    GeminiConfigurationError,
    gemini_http_options,
    generate_content_with_fallback,
)
from .official_sources import (
    ApprovedRedirectHandler,
    PinnedHTTPSHandler,
    normalize_approved_domains,
    normalize_hostname,
    validate_source_url,
)
from .approved_sources import (
    MAX_SOURCES_PER_DOMAIN,
    is_independent_source_role,
    source_domain,
    source_role,
)


DISCOVERY_POLICY_VERSION = 8
MAX_DISCOVERY_CANDIDATES = 40
# Search providers that return no usable candidates or a network/access error
# twice in one process are skipped for the remainder of that run. This avoids
# repeating the same blocked request for every research sub-query.
_SEARCH_PROVIDER_FAILURES = {}
_SEARCH_PROVIDER_FAILURE_LIMIT = 2
MAX_DISCOVERY_ATTEMPTS = 5
MAX_DISCOVERY_PROVENANCE_RECORDS = MAX_DISCOVERY_CANDIDATES * MAX_DISCOVERY_ATTEMPTS
BLOCKED_DISCOVERY_HOSTS = {
    "google.com", "googleusercontent.com", "vertexaisearch.cloud.google.com",
    "bing.com", "search.yahoo.com",
    "facebook.com", "instagram.com", "tiktok.com", "x.com", "twitter.com",
    "pinterest.com", "youtube.com", "youtu.be",
}


class DiscoveryResult(list):
    """List-compatible URL result with bounded, structured diagnostics."""

    def __init__(self, urls, report):
        super().__init__(urls)
        self.report = report


class _SearchResultParser(HTMLParser):
    """Extract candidate links from common Google/Bing/Yahoo/Ask/DDG markup."""

    RESULT_CLASS_TOKENS = {
        "result__a", "b_algo", "ac-algo", "algo", "dd-algo",
        "web-result", "result-link", "algo-sr",
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.urls = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() != "a":
            return
        values = dict(attrs)
        href = values.get("href")
        # Google and Ask often put result classes on a parent element rather
        # than the anchor itself. Collect anchors broadly, then reject search
        # redirects and unsafe destinations during provider-specific parsing.
        if href:
            self.urls.append(href)


_SEARCH_ENGINE_ENDPOINTS = (
    ("duckduckgo", "https://html.duckduckgo.com/html/", "q",
     {"html.duckduckgo.com", "duckduckgo.com"}),
    ("google", "https://www.google.com/search", "q",
     {"www.google.com", "google.com"}),
    ("bing", "https://www.bing.com/search", "q",
     {"www.bing.com", "bing.com"}),
    ("yahoo", "https://search.yahoo.com/search", "p",
     {"search.yahoo.com", "yahoo.com"}),
    ("ask", "https://www.ask.com/web", "q",
     {"www.ask.com", "ask.com"}),
    ("brave", "https://search.brave.com/search", "q",
     {"search.brave.com", "brave.com"}),
    ("mojeek", "https://www.mojeek.com/search", "q",
     {"www.mojeek.com", "mojeek.com"}),
    ("ecosia", "https://www.ecosia.org/search", "q",
     {"www.ecosia.org", "ecosia.org"}),
)


def _search_engine_urls(query, limit=12):
    """Query multiple independent search engines and return safe URL candidates.

    Providers are attempted independently. A block, timeout, or markup change
    on one engine never prevents trying the others. Search snippets are not
    treated as evidence; publisher pages must still be fetched and audited.
    """
    from urllib.request import ProxyHandler, Request, build_opener
    from .run_deadline import remaining_timeout_seconds

    results = []
    seen = set()
    errors = []
    provider_results = []
    per_provider_limit = max(
        2, min(4, (limit + len(_SEARCH_ENGINE_ENDPOINTS) - 1) // len(_SEARCH_ENGINE_ENDPOINTS))
    )
    for provider, endpoint, query_key, allowed_hosts in _SEARCH_ENGINE_ENDPOINTS:
        if len(results) >= limit:
            break
        if _SEARCH_PROVIDER_FAILURES.get(provider, 0) >= _SEARCH_PROVIDER_FAILURE_LIMIT:
            print(f"[SOURCE SEARCH] provider={provider} skipped=circuit_open")
            continue
        search_url = endpoint + "?" + urlencode({query_key: query, "count": min(limit, 20)})
        request = Request(
            search_url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                ),
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            },
        )
        try:
            opener = build_opener(
                ProxyHandler({}),
                PinnedHTTPSHandler(context=ssl.create_default_context()),
                ApprovedRedirectHandler(allowed_hosts),
            )
            with opener.open(request, timeout=remaining_timeout_seconds(2)) as response:
                body = response.read(2 * 1024 * 1024 + 1)
            if len(body) > 2 * 1024 * 1024:
                raise ValueError("Search results page exceeded the 2 MiB safety limit.")
            decoded_body = body.decode("utf-8", errors="replace")
            lowered_body = decoded_body.casefold()
            access_challenge_markers = (
                "verify you are human",
                "unusual traffic",
                "automated queries",
                "complete the captcha",
                "access denied",
                "request blocked",
                "robot check",
                "security challenge",
            )
            if any(marker in lowered_body for marker in access_challenge_markers):
                raise ValueError("Search provider returned an access-challenge page.")

            parser = _SearchResultParser()
            parser.feed(decoded_body)
            parser.close()
            provider_count = 0
            for href in parser.urls:
                candidate = href
                if candidate.startswith("//"):
                    candidate = "https:" + candidate
                elif candidate.startswith("/"):
                    candidate = urljoin(endpoint, candidate)
                try:
                    parsed_link = urlparse(candidate)
                    link_host = (parsed_link.hostname or "").lower().rstrip(".")
                except ValueError:
                    continue

                # Unwrap only known search-engine redirect formats.
                if provider == "duckduckgo" and link_host.endswith("duckduckgo.com"):
                    targets = parse_qs(parsed_link.query, keep_blank_values=True).get("uddg", [])
                    if len(targets) != 1:
                        continue
                    candidate = targets[0]
                elif provider == "google" and link_host in {"google.com", "www.google.com"}:
                    targets = parse_qs(parsed_link.query, keep_blank_values=True).get("url", [])
                    if len(targets) == 1:
                        candidate = targets[0]
                    elif not parsed_link.path.startswith("/url"):
                        continue
                elif provider == "bing" and link_host.endswith("bing.com"):
                    targets = parse_qs(parsed_link.query, keep_blank_values=True).get("url", [])
                    if len(targets) == 1:
                        candidate = targets[0]
                    else:
                        continue
                elif provider == "yahoo" and link_host.endswith("yahoo.com"):
                    targets = parse_qs(parsed_link.query, keep_blank_values=True).get("RU", [])
                    if len(targets) == 1:
                        candidate = targets[0]
                    else:
                        continue
                elif provider == "ask" and link_host.endswith("ask.com"):
                    continue

                try:
                    parsed = validate_discovered_source_url(candidate)
                except (TypeError, ValueError):
                    continue
                canonical = _canonical_url(candidate)
                if canonical not in seen:
                    seen.add(canonical)
                    results.append(parsed._replace(query="", fragment="").geturl())
                    provider_count += 1
                if len(results) >= limit or provider_count >= per_provider_limit:
                    break
            provider_results.append({
                "provider": provider,
                "status": "success",
                "candidate_count": provider_count,
            })
            # A reachable search engine returning zero matching links is
            # not a provider outage. Only transport/access errors should open
            # the per-topic circuit breaker.
            _SEARCH_PROVIDER_FAILURES.pop(provider, None)
            print(
                f"[SOURCE SEARCH] provider={provider} candidates={provider_count}"
            )
        except Exception as error:
            reason = "".join(ch for ch in str(error) if ch.isprintable())[:160]
            errors.append(f"{provider}:{type(error).__name__}:{reason}")
            _SEARCH_PROVIDER_FAILURES[provider] = (
                _SEARCH_PROVIDER_FAILURES.get(provider, 0) + 1
            )
            provider_results.append({
                "provider": provider,
                "status": "unavailable",
                "error": f"{type(error).__name__}: {reason}",
            })
            print(
                f"[SOURCE SEARCH] provider={provider} unavailable; "
                f"continuing with next engine ({type(error).__name__})."
            )

    _search_engine_urls.last_errors = errors
    _search_engine_urls.last_provider_results = provider_results
    return results


_search_engine_urls.last_errors = []
_search_engine_urls.last_provider_results = []


def validate_discovered_source_url(url):
    """Validate URL shape without requiring a pre-existing publisher allowlist."""
    if not isinstance(url, str) or not url.strip():
        raise ValueError("A discovered source URL must be non-empty text.")
    parsed = urlparse(url.strip())
    if (
        parsed.scheme.lower() != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port not in (None, 443)
        or any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in url)
        or "\\" in url
    ):
        raise ValueError("Discovered source URL failed HTTPS safety checks.")
    hostname = normalize_hostname(parsed.hostname)
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        normalized_host = hostname.casefold().rstrip(".")
        if (
            normalized_host == "localhost"
            or normalized_host.endswith((".localhost", ".local", ".internal"))
        ):
            raise ValueError("Discovered source URL must not target a local host.")
    else:
        if not address.is_global:
            raise ValueError("Discovered source URL must not target a local or private address.")
    if parsed.path.lower().endswith((".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx")):
        raise ValueError("Direct document downloads are not supported by the HTML research fetcher.")
    if hostname in BLOCKED_DISCOVERY_HOSTS or any(
        hostname.endswith("." + blocked) for blocked in BLOCKED_DISCOVERY_HOSTS
    ):
        raise ValueError("Search or social platform pages are not research publishers.")
    return parsed


def _grounded_publisher_url(uri):
    """Unwrap Google's documented outbound redirect only when its target is HTTPS.

    Grounding metadata can expose a Google /url redirect rather than the
    publisher URL. The target remains untrusted and is subjected to the full
    discovered-URL safety validation before it can become a candidate.
    """
    if not isinstance(uri, str):
        raise ValueError("grounding URL is not text")
    parsed = urlparse(uri.strip())
    hostname = normalize_hostname(parsed.hostname) if parsed.hostname else ""
    if hostname in {"google.com", "www.google.com"} and parsed.path == "/url":
        params = parse_qs(parsed.query, keep_blank_values=True)
        targets = params.get("url") or params.get("q") or []
        if len(targets) != 1 or not targets[0].strip():
            raise ValueError("Google redirect has no single publisher target")
        uri = targets[0].strip()
    validate_discovered_source_url(uri)
    return uri




def _grounding_publisher_domain(web):
    """Read a publisher host hint from grounding metadata without resolving redirects."""
    if web is None:
        return None
    for raw in (getattr(web, "domain", None), getattr(web, "title", None)):
        if not isinstance(raw, str) or not raw.strip():
            continue
        value = raw.strip()
        if "://" in value:
            try:
                value = urlparse(value).hostname or ""
            except ValueError:
                continue
        value = value.strip().rstrip(".,;)")
        if not value or "/" in value or " " in value:
            continue
        try:
            host = normalize_hostname(value)
        except (TypeError, ValueError):
            continue
        if "." in host and host not in BLOCKED_DISCOVERY_HOSTS:
            return host
    return None


def _publisher_urls_from_grounding_text(response_text, publisher_domains):
    """Accept model-printed publisher URLs only when their host matches grounding metadata.

    Google documents that vertexaisearch grounding redirect URIs must not be
    queried programmatically. We therefore do not follow those redirects.
    Instead, a publisher URL explicitly printed in the grounded response is
    treated only as an untrusted candidate, constrained to a publisher domain
    named by the same response's grounding metadata and later fetched and
    validated by the normal research pipeline.
    """
    if not isinstance(response_text, str) or not publisher_domains:
        return []
    allowed = set(publisher_domains)
    found = []
    seen_urls = set()
    for match in re.findall(r"https://\S+", response_text):
        candidate = match.rstrip(".,;:!?)]}`")
        try:
            parsed = validate_discovered_source_url(candidate)
        except (TypeError, ValueError):
            continue
        host = normalize_hostname(parsed.hostname)
        if not any(host == domain or host.endswith("." + domain) for domain in allowed):
            continue
        canonical = _canonical_url(candidate)
        if canonical not in seen_urls:
            seen_urls.add(canonical)
            found.append(candidate)
    return found

def _canonical_url(url):
    parsed = urlparse(url)
    hostname = normalize_hostname(parsed.hostname)
    if hostname.startswith("www."):
        hostname = hostname[4:]
    return parsed._replace(
        netloc=hostname,
        fragment="",
    ).geturl().rstrip("/")


def _independent_domains(urls, vendor_domains):
    return {
        source_domain(url)
        for url in urls
        if is_independent_source_role(source_role(url, vendor_domains))
    }


def _select_candidates(
    seed_urls,
    candidates,
    max_sources,
    vendor_domains,
    target_sources,
    target_domains,
    target_independent_domains,
):
    """Prefer recognized independent publishers, preserving grounded-search relevance order."""
    domain_counts = {}
    for url in seed_urls:
        domain = source_domain(url)
        domain_counts[domain] = domain_counts.get(domain, 0) + 1

    remaining = list(candidates)
    chosen = []
    while remaining and len(seed_urls) + len(chosen) < max_sources:
        # Return a reserve of grounded candidates up to max_sources, even
        # after discovery targets are met. The fetch pipeline must be able to
        # replace candidates that fail fetching, are duplicates, or contain
        # unusable text; only successfully fetched pages count as evidence.
        eligible_new_independent = next(
            (
                index for index, candidate in enumerate(remaining)
                if domain_counts.get(source_domain(candidate), 0) == 0
                and is_independent_source_role(source_role(candidate, vendor_domains))
                and domain_counts.get(source_domain(candidate), 0) < MAX_SOURCES_PER_DOMAIN
            ),
            None,
        )
        eligible_new_domain = next(
            (
                index for index, candidate in enumerate(remaining)
                if domain_counts.get(source_domain(candidate), 0) == 0
                and domain_counts.get(source_domain(candidate), 0) < MAX_SOURCES_PER_DOMAIN
            ),
            None,
        )
        eligible_any = next(
            (
                index for index, candidate in enumerate(remaining)
                if domain_counts.get(source_domain(candidate), 0) < MAX_SOURCES_PER_DOMAIN
            ),
            None,
        )
        selected_index = (
            eligible_new_independent
            if eligible_new_independent is not None
            else (eligible_new_domain if eligible_new_domain is not None else eligible_any)
        )
        if selected_index is None:
            break
        candidate = remaining.pop(selected_index)
        domain = source_domain(candidate)
        chosen.append(candidate)
        domain_counts[domain] = domain_counts.get(domain, 0) + 1
    return chosen


def _build_discovery_prompt(topic_id, title, research_prompt, seed_urls, attempt,
                            target_sources, target_domains, target_independent_domains,
                            vendor_domains):
    seed_text = "\n".join(seed_urls) or "(No seed page fetched successfully.)"
    vendor_text = ", ".join(sorted(set(vendor_domains))) or (
        "(No specific vendor roots supplied; the known vendor-publisher registry still applies.)"
    )
    retry_guidance = ""
    if attempt == 2:
        retry_guidance = """
RECOVERY SEARCH STRATEGY — PASS 2:
The first pass did not produce enough grounded publisher pages. Do not repeat
the same broad search. Break the research scope into its most important
subquestions and search each with focused, natural-language queries. Use
alternative terms and synonyms from the research scope. Prioritize distinct
independent publishers, including relevant analyst research, academic work,
industry surveys, specialist reporting, and transparent datasets. Return only
pages that directly help answer a named subquestion. Avoid every seed publisher
and every URL already surfaced in earlier passes where alternatives exist.
"""
    elif attempt == 3:
        retry_guidance = """
RECOVERY SEARCH STRATEGY — PASS 3:
Search the exact product and pricing subject using alternative names, plan
labels, billing terms, and documentation terminology. Prefer direct official
pricing, billing, plan-comparison, help-center, and product-catalog pages when
they contain relevant claims. Also seek independent reporting or research
articles that discuss the same specific pricing question.
"""
    elif attempt == 4:
        retry_guidance = """
RECOVERY SEARCH STRATEGY — PASS 4:
Search for accessible primary-source alternatives: official help-center
articles, product and services catalogs, pricing FAQs, release notes, billing
documentation, and plan-comparison pages. Search by exact product, plan, seat,
and billing-period terms. Do not repeat any URL from earlier passes. Avoid
review-directory landing pages and generic product listings unless they
contain directly relevant, readable evidence.
"""
    elif attempt >= 5:
        retry_guidance = """
RECOVERY SEARCH STRATEGY — PASS 5:
Use a different publisher mix and narrower question-specific searches. Find
directly relevant independent articles, analyst material, specialist
publications, public datasets, or official documentation not already surfaced.
Prioritize actual article/document pages over review directories, category
pages, and generic product listings. Do not repeat earlier URLs. Return only
URLs present in Google Search grounding metadata; search snippets and
ungrounded model-suggested URLs are not candidates.
"""
    return f"""
Find additional directly relevant research pages across the open web for the specific research topic.

Topic ID: {topic_id}
Article title: {title}
Research scope: {research_prompt[:3500]}
Already supplied seed pages:
{seed_text}
Vendor-primary domains for this topic:
{vendor_text}

Do not count vendor-primary pages as independent publishers. The application
also recognizes a versioned registry of common commercial publishers, so a
known vendor remains vendor-primary even if discovered during web search.
Only publishers with a recognized independent role (such as established
industry reporting, independent reviews, analyst research, academic research,
government, or standards bodies) satisfy the independent-publisher target.
A newly discovered domain whose publisher role is not recognized remains
unclassified: it may still provide useful evidence, but it does not satisfy
the independent-publisher minimum. Prefer recognized independent publishers
when that minimum is required.

The minimum discovery target is one useful candidate URL. More sources
are welcome when readily available, but source count, publisher diversity,
and independent-publisher classification are soft preferences, never
requirements for an article to proceed. Do not keep searching merely to fill
a quota. Use grounded web search opportunistically to identify additional,
distinct, directly relevant pages from any suitable public publisher. A
single candidate is enough to move to the fetch-and-evidence stage. Candidate
selection is not evidence acceptance; the application must fetch the page
and count only successfully retrieved, readable, relevant content as
evidence. If the page cannot be fetched or does not support the topic, skip
that candidate and try another when practical.

Infer which source types the topic actually needs. Depending on the subject,
these may include primary documents, government and regulatory material,
standards, academic studies, transparent datasets, specialist reporting,
independent testing, practitioner communities, customer experiences, or
market analysis. Select only categories that help answer the actual questions.

Use the source type with direct authority for each claim. Do not use commentary
as proof of a current contract, legal requirement, scientific result, or product
entitlement when a primary source is available. For software pricing topics,
prefer readable official pricing pages, plan-comparison pages, product catalogs,
billing documentation, and help-center articles. Supplement these with
directly relevant independent reporting and research. Review-directory pages
(G2, Capterra, TrustRadius, and similar) are lower-priority fallback candidates,
not the default independent evidence: avoid selecting multiple directory
landing pages when substantive articles or documentation are available. Do not treat multiple pages
from one publisher as independent corroboration. Prefer distinct publishers,
avoid more than {MAX_SOURCES_PER_DOMAIN} selected pages per publisher where
possible, and skip irrelevant sources rather than filling a quota.

Do not return search-result pages, social posts, affiliate pages, generic home
pages, or duplicate/near-duplicate URLs. Do not invent URLs. For every useful
grounded publisher chunk, include its exact canonical publisher page URL in
your response text, alongside the publisher domain shown in the grounding
metadata. Return URLs as plain HTTPS links. The application treats these only
as untrusted candidates, requires their host to match a publisher domain from
the same grounding metadata, and independently fetches and validates each
page. Never reproduce a vertexaisearch redirect URL. Search snippets do not
count as research evidence.
{retry_guidance}
"""


def discover_official_source_urls(
    topic_id: str,
    title: str,
    research_prompt: str,
    seed_urls: list,
    approved_domains: list,
    max_sources: int = 10,
    target_sources: int = None,
    target_domains: int = None,
    target_independent_domains: int = None,
    vendor_domains: list = None,
    force_fallback: bool = False,
    exclude_urls: list = None,
) -> list:
    """Return seeds plus grounded candidates with bounded retry and diagnostics."""
    # Provider failures are scoped to one topic discovery, not the whole Python
    # process. A blocked engine should be skipped for later queries on this
    # topic, but must be retried for a different topic with a fresh query.
    _SEARCH_PROVIDER_FAILURES.clear()
    if not isinstance(seed_urls, list):
        raise ValueError("Seed source URLs must be supplied as a list.")
    if vendor_domains is None:
        vendor_domains = []
    if not isinstance(vendor_domains, list):
        raise ValueError("Vendor source domains must be supplied as a list.")
    if not isinstance(force_fallback, bool):
        raise ValueError("The source-discovery fallback flag must be boolean.")
    if exclude_urls is None:
        exclude_urls = []
    if not isinstance(exclude_urls, list):
        raise ValueError("Excluded discovery URLs must be supplied as a list.")
    vendor_domains = (
        sorted(normalize_approved_domains(vendor_domains))
        if vendor_domains else []
    )
    if not isinstance(title, str) or not title.strip():
        raise ValueError("A topic title is required for source discovery.")
    if not isinstance(research_prompt, str) or not research_prompt.strip():
        raise ValueError("A research prompt is required for source discovery.")
    if (
        not isinstance(max_sources, int)
        or isinstance(max_sources, bool)
        or not 5 <= max_sources <= 10
    ):
        raise ValueError("The source discovery limit must be between five and ten.")
    target_sources = max_sources if target_sources is None else target_sources
    target_domains = min(3, max_sources) if target_domains is None else target_domains
    vendor_domains = [] if vendor_domains is None else vendor_domains
    target_independent_domains = (
        0 if target_independent_domains is None
        else target_independent_domains
    )
    if not isinstance(vendor_domains, list) or not all(
        isinstance(domain, str) and domain.strip() for domain in vendor_domains
    ):
        raise ValueError("Vendor domains for source discovery are invalid.")
    if (
        not isinstance(target_sources, int)
        or isinstance(target_sources, bool)
        or not 1 <= target_sources <= max_sources
        or not isinstance(target_domains, int)
        or isinstance(target_domains, bool)
        or not 1 <= target_domains <= target_sources
        or not isinstance(target_independent_domains, int)
        or isinstance(target_independent_domains, bool)
        or not 0 <= target_independent_domains <= target_domains
    ):
        raise ValueError("Source discovery targets are invalid.")

    # Publisher domains are classification metadata, never a discovery
    # allowlist. An empty list is valid: safe HTTPS publishers across the
    # open web remain eligible for downstream fetching and evidence review.
    if not isinstance(approved_domains, (list, tuple, set)):
        raise ValueError("Approved domains must be a list.")
    if approved_domains:
        normalize_approved_domains(approved_domains)
    selected = []
    seen = set()
    for url in seed_urls:
        validate_discovered_source_url(url)
        canonical = _canonical_url(url)
        if canonical not in seen:
            selected.append(url)
            seen.add(canonical)
    for url in exclude_urls:
        try:
            validate_discovered_source_url(url)
            seen.add(_canonical_url(url))
        except (TypeError, ValueError):
            continue
    if len(selected) > max_sources:
        raise ValueError(
            "The unique seed source count cannot exceed the configured discovery limit."
        )

    report = {
        "attempts": [],
        "target_sources": target_sources,
        "target_domains": target_domains,
        "target_independent_domains": target_independent_domains,
        "candidate_count": 0,
        "candidate_records": [],
        "rejected_unsafe_count": 0,
        "rejection_reasons": {},
        "rejected_host_examples": [],
        "duplicate_count": 0,
        "fallback_used": False,
        "selected_urls": list(selected),
        "selected_domains": sorted({source_domain(url) for url in selected}),
        "selected_independent_domains": sorted(_independent_domains(selected, vendor_domains)),
        "target_met": False,
    }

    def finish():
        selected_canonical = {
            hashlib.sha256(_canonical_url(url).encode("utf-8")).hexdigest()
            for url in selected
        }
        for candidate_record in report["candidate_records"]:
            if candidate_record["outcome"] == "eligible":
                candidate_record["outcome"] = (
                    "selected" if candidate_record["canonical_key"] in selected_canonical
                    else "reserve"
                )
        report["selected_urls"] = list(selected)
        report["selected_domains"] = sorted({source_domain(url) for url in selected})
        report["selected_independent_domains"] = sorted(_independent_domains(selected, vendor_domains))
        report["target_met"] = (
            len(selected) >= target_sources
            and len(report["selected_domains"]) >= target_domains
            and len(report["selected_independent_domains"]) >= target_independent_domains
        )
        report["fallback_used"] = bool(report.get("fallback_used")) or len(report["attempts"]) > 1
        missing_sources = max(0, target_sources - len(selected))
        missing_domains = max(0, target_domains - len(report["selected_domains"]))
        missing_independent = max(
            0, target_independent_domains - len(report["selected_independent_domains"])
        )
        if report["target_met"]:
            reason_code = "targets_met"
        elif missing_independent:
            reason_code = "insufficient_independent_publishers"
        elif missing_domains:
            reason_code = "insufficient_publisher_diversity"
        else:
            reason_code = "insufficient_source_count"
        report["shortfall"] = {
            "sources": missing_sources,
            "publisher_domains": missing_domains,
            "independent_publisher_domains": missing_independent,
        }
        report["reason_code"] = reason_code
        report["summary"] = (
            f"Found {len(selected)}/{target_sources} sources across "
            f"{len(report['selected_domains'])}/{target_domains} publisher domains, "
            f"including {len(report['selected_independent_domains'])}/"
            f"{target_independent_domains} independent publishers."
        )
        return DiscoveryResult(selected, report)

    if len(selected) >= max_sources or (
        len(selected) >= target_sources
        and len(report["selected_domains"]) >= target_domains
        and len(report["selected_independent_domains"]) >= target_independent_domains
    ):
        return finish()

    # Discover URLs from an actual search index rather than asking an LLM
    # to invent plausible publisher paths. Gemini's search-grounding response
    # can include redirect-only URIs and model-written URL paths; those are
    # not accepted as discovery evidence.
    search_queries = [
        f'"{title.strip()}" pricing',
        f'{title.strip()} official pricing documentation plans',
        f'{title.strip()} independent pricing analysis costs',
    ]
    search_errors = []
    candidates = []

    def run_search_pass(queries, attempt_number, label):
        pass_candidates = []
        pass_errors = []
        provider_diagnostics = []
        for query in queries:
            try:
                pass_candidates.extend(_search_engine_urls(query, limit=15))
                provider_diagnostics.extend(
                    getattr(_search_engine_urls, "last_provider_results", [])
                )
                pass_errors.extend(getattr(_search_engine_urls, "last_errors", []))
            except Exception as error:
                pass_errors.append(
                    f"{type(error).__name__}: {str(error)[:160]}"
                )
        report["attempts"].append({
            "attempt": attempt_number,
            "model": "multi-search-engine-html",
            "search_providers": provider_diagnostics,
            "diagnostic_code": (
                f"{label}_results_found" if pass_candidates
                else f"{label}_no_results"
            ),
            "grounded_candidates": len(pass_candidates),
            "search_queries": queries,
            "search_errors": pass_errors[:3],
        })
        return pass_candidates, pass_errors

    primary_candidates = []
    primary_errors = []
    fallback_search_queries = []
    if not force_fallback:
        primary_candidates, primary_errors = run_search_pass(
            search_queries, 1, "primary_search"
        )
        candidates.extend(primary_candidates)
        search_errors.extend(primary_errors)

    unique_candidates = []
    candidate_seen = set(seen)
    for url in candidates:
        canonical = _canonical_url(url)
        if canonical not in candidate_seen:
            candidate_seen.add(canonical)
            unique_candidates.append(url)
        if len(unique_candidates) >= MAX_DISCOVERY_CANDIDATES:
            break

    # If configured seeds fail or a first search pass yields no usable
    # publisher URLs, perform a second domain-targeted query pass. A caller
    # may also force this pass after every first-pass candidate failed fetch.
    if force_fallback or not unique_candidates:
        for domain in vendor_domains[:4]:
            fallback_search_queries.extend([
                f"site:{domain} pricing plans billing",
                f"site:{domain} official pricing fees usage limits",
                f"{domain} official pricing page",
            ])
        if not fallback_search_queries:
            fallback_search_queries = [
                f'{title.strip()} official vendor pricing page',
                f'{title.strip()} billing plans fees official website',
                f'{research_prompt.strip()[:180]} pricing official source',
            ]
        fallback_candidates, fallback_errors = run_search_pass(
            fallback_search_queries[:10], 2 if force_fallback else 2, "fallback_search"
        )
        report["fallback_used"] = True
        candidates.extend(fallback_candidates)
        search_errors.extend(fallback_errors)
        for url in fallback_candidates:
            canonical = _canonical_url(url)
            if canonical not in candidate_seen:
                candidate_seen.add(canonical)
                unique_candidates.append(url)
            if len(unique_candidates) >= MAX_DISCOVERY_CANDIDATES:
                break

    report["candidate_count"] = len(unique_candidates)
    report["candidate_records"] = [
        {
            "candidate_id": hashlib.sha256(url.encode("utf-8")).hexdigest(),
            "attempt": 2 if fallback_search_queries and url in candidates[len(primary_candidates):] else 1,
            "model": "multi-search-engine-html",
            "url": url[:2048],
            "publisher_domain": source_domain(url),
            "outcome": "eligible",
            "reason": None,
            "canonical_key": hashlib.sha256(_canonical_url(url).encode("utf-8")).hexdigest(),
        }
        for url in unique_candidates[:MAX_DISCOVERY_CANDIDATES]
    ]
    allow_legacy_gemini_fallback = (
        os.getenv("SOURCE_DISCOVERY_GEMINI_FALLBACK", "").strip().lower() == "true"
    )
    chosen = _select_candidates(
        selected,
        unique_candidates,
        max_sources,
        vendor_domains,
        target_sources,
        target_domains,
        target_independent_domains,
    )
    selected.extend(chosen)
    report["candidate_count"] = len(unique_candidates)
    report["candidate_records"] = [
        {
            "candidate_id": hashlib.sha256(url.encode("utf-8")).hexdigest(),
            "attempt": 2 if fallback_search_queries and url in candidates[len(primary_candidates):] else 1,
            "model": "multi-search-engine-html",
            "url": url[:2048],
            "publisher_domain": source_domain(url),
            "outcome": "selected" if url in chosen else "reserve",
            "reason": None,
        }
        for url in unique_candidates[:MAX_DISCOVERY_CANDIDATES]
    ]
    allow_legacy_gemini_fallback = (
        os.getenv("SOURCE_DISCOVERY_GEMINI_FALLBACK", "").strip().lower() == "true"
    )
    if not allow_legacy_gemini_fallback or unique_candidates:
        # Search-index candidates are sufficient to proceed to independent
        # URL fetching; never spend a model call merely to supplement them.
        # Production also fails closed rather than asking a language model to
        # fabricate a publisher path when both search passes are empty.
        return finish()

    api_key = os.getenv("GEMINI_API_KEY")
    if not isinstance(api_key, str) or not api_key.strip():
        raise GeminiConfigurationError(
            "GEMINI_API_KEY is not configured for source discovery."
        )

    model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
    fallback_model = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite")
    client = genai.Client(api_key=api_key.strip(), http_options=gemini_http_options())
    candidates = []
    rejection_reasons = report["rejection_reasons"]
    rejected_host_examples = report["rejected_host_examples"]
    active_model = model.strip()
    fallback_model = fallback_model.strip()
    try:
        for attempt in range(1, MAX_DISCOVERY_ATTEMPTS + 1):
            if len(candidates) >= MAX_DISCOVERY_CANDIDATES:
                break
            prompt = _build_discovery_prompt(
                topic_id, title, research_prompt, selected, attempt,
                target_sources, target_domains, target_independent_domains,
                vendor_domains,
            )
            response, used_model = generate_content_with_fallback(
                client,
                prompt,
                active_model,
                fallback_model,
                config=types.GenerateContentConfig(
                    tools=[types.Tool(google_search=types.GoogleSearch())],
                    max_output_tokens=2400,
                ),
            )

            attempt_candidates = []
            rejected_unsafe = 0
            duplicates = 0
            response_candidates = list(getattr(response, "candidates", None) or [])
            # Google grounding redirect URIs are not programmatically resolved.
            # Recover publisher URLs printed in the grounded response only when
            # their hosts match domains from this same response's metadata.
            grounding_domains = set()
            for grounded_candidate in response_candidates:
                grounded_metadata = getattr(grounded_candidate, "grounding_metadata", None)
                for grounded_chunk in (
                    getattr(grounded_metadata, "grounding_chunks", None) or []
                ):
                    grounded_web = getattr(grounded_chunk, "web", None)
                    domain = _grounding_publisher_domain(grounded_web)
                    if domain:
                        grounding_domains.add(domain)
            response_text = getattr(response, "text", None)
            response_urls = _publisher_urls_from_grounding_text(
                response_text, grounding_domains
            )
            if response_urls:
                response_candidates.append(SimpleNamespace(
                    grounding_metadata=SimpleNamespace(
                        grounding_chunks=[
                            SimpleNamespace(web=SimpleNamespace(uri=url))
                            for url in response_urls
                        ],
                        web_search_queries=[],
                    )
                ))
            metadata_count = 0
            grounding_chunk_count = 0
            web_chunk_count = 0
            search_query_count = 0
            for response_candidate_index, response_candidate in enumerate(response_candidates):
                metadata = getattr(response_candidate, "grounding_metadata", None)
                if metadata is None:
                    continue
                metadata_count += 1
                chunks = getattr(metadata, "grounding_chunks", None) or []
                grounding_chunk_count += len(chunks)
                queries = getattr(metadata, "web_search_queries", None) or []
                search_query_count += len(queries)
                for chunk_index, chunk in enumerate(chunks):
                    web = getattr(chunk, "web", None)
                    uri = getattr(web, "uri", None) if web is not None else None
                    if not isinstance(uri, str) or not uri.strip():
                        continue
                    web_chunk_count += 1
                    safe_candidate_url = "<invalid grounded URL>"
                    candidate_id = hashlib.sha256(uri.encode("utf-8", errors="replace")).hexdigest()
                    candidate_record = {
                        "candidate_id": candidate_id,
                        "attempt": attempt,
                        "model": str(used_model)[:100],
                        "response_candidate_index": response_candidate_index,
                        "grounding_chunk_index": chunk_index,
                        "search_queries": [
                            " ".join(str(query).split())[:200]
                            for query in queries[:5]
                            if isinstance(query, str) and query.strip()
                        ],
                        "url": safe_candidate_url,
                        "publisher_domain": None,
                        "outcome": "pending",
                        "reason": None,
                    }
                    try:
                        unwrapped_uri = _grounded_publisher_url(uri)
                        parsed = validate_discovered_source_url(unwrapped_uri)
                        candidate_id = hashlib.sha256(
                            unwrapped_uri.encode("utf-8", errors="replace")
                        ).hexdigest()
                        candidate_record["candidate_id"] = candidate_id
                        safe_candidate_url = parsed._replace(
                            query="", fragment=""
                        ).geturl()[:2048]
                        candidate_record["url"] = safe_candidate_url
                        candidate_record["publisher_domain"] = normalize_hostname(parsed.hostname)
                        canonical = _canonical_url(unwrapped_uri)
                        candidate_record["canonical_key"] = hashlib.sha256(
                            canonical.encode("utf-8")
                        ).hexdigest()
                    except (TypeError, ValueError) as error:
                        rejected_unsafe += 1
                        reason = str(error)[:120] or type(error).__name__
                        rejection_reasons[reason] = rejection_reasons.get(reason, 0) + 1
                        candidate_record["outcome"] = "rejected_unsafe"
                        candidate_record["reason"] = reason
                        try:
                            raw_host = urlparse(uri).hostname
                        except ValueError:
                            raw_host = None
                        if raw_host and len(rejected_host_examples) < 5:
                            try:
                                safe_host = normalize_hostname(raw_host)
                            except ValueError:
                                safe_host = None
                            if safe_host:
                                rejected_host_examples.append(safe_host)
                        if len(report["candidate_records"]) < MAX_DISCOVERY_PROVENANCE_RECORDS:
                            report["candidate_records"].append(candidate_record)
                        continue
                    if canonical in seen:
                        duplicates += 1
                        candidate_record["outcome"] = "duplicate"
                        candidate_record["reason"] = "canonical URL already encountered"
                        if len(report["candidate_records"]) < MAX_DISCOVERY_CANDIDATES:
                            report["candidate_records"].append(candidate_record)
                        continue
                    seen.add(canonical)
                    attempt_candidates.append(unwrapped_uri)
                    candidate_record["outcome"] = "eligible"
                    if len(report["candidate_records"]) < MAX_DISCOVERY_CANDIDATES:
                        report["candidate_records"].append(candidate_record)
                    if len(candidates) + len(attempt_candidates) >= MAX_DISCOVERY_CANDIDATES:
                        break
                if len(candidates) + len(attempt_candidates) >= MAX_DISCOVERY_CANDIDATES:
                    break

            if metadata_count == 0:
                diagnostic_code = "no_grounding_metadata"
            elif search_query_count and web_chunk_count == 0:
                diagnostic_code = "grounding_queries_without_web_chunks"
            elif web_chunk_count == 0:
                diagnostic_code = "no_web_grounding_chunks"
            elif not attempt_candidates and rejected_unsafe:
                diagnostic_code = "grounded_urls_rejected_as_unsafe"
            elif not attempt_candidates and duplicates:
                diagnostic_code = "only_duplicate_grounded_urls"
            elif not attempt_candidates:
                diagnostic_code = "no_new_usable_grounded_urls"
            else:
                diagnostic_code = "grounded_urls_found"

            candidates.extend(attempt_candidates)
            chosen = _select_candidates(
                selected,
                candidates,
                max_sources,
                vendor_domains,
                target_sources,
                target_domains,
                target_independent_domains,
            )
            combined = selected + chosen
            achieved_domains = {source_domain(url) for url in combined}
            achieved_independent_domains = _independent_domains(combined, vendor_domains)
            report["candidate_count"] += len(attempt_candidates)
            report["rejected_unsafe_count"] += rejected_unsafe
            report["duplicate_count"] += duplicates
            report["attempts"].append({
                "attempt": attempt,
                "model": used_model,
                "response_candidate_count": len(response_candidates),
                "grounding_metadata_count": metadata_count,
                "grounding_chunk_count": grounding_chunk_count,
                "web_grounding_chunk_count": web_chunk_count,
                "web_search_query_count": search_query_count,
                "diagnostic_code": diagnostic_code,
                "grounded_candidates": len(attempt_candidates),
                "candidate_records": sum(
                    1 for item in report["candidate_records"] if item["attempt"] == attempt
                ),
                "rejected_unsafe": rejected_unsafe,
                "rejection_reasons": dict(rejection_reasons),
                "rejected_host_examples": list(rejected_host_examples),
                "duplicates": duplicates,
                "selected_candidates": len(chosen),
                "achieved_sources": len(combined),
                "achieved_domains": len(achieved_domains),
                "achieved_independent_domains": len(achieved_independent_domains),
                "target_met": (
                    len(combined) >= target_sources
                    and len(achieved_domains) >= target_domains
                    and len(achieved_independent_domains) >= target_independent_domains
                ),
            })

            # A successful API response can still omit grounding metadata or
            # return search queries without publisher chunks. The generic
            # transport fallback cannot detect this semantic failure, so use
            # the configured fallback model on the next focused search pass.
            if diagnostic_code in {
                "no_grounding_metadata",
                "grounding_queries_without_web_chunks",
                "no_web_grounding_chunks",
            } and active_model != fallback_model:
                active_model = fallback_model
            if (
                len(combined) >= target_sources
                and len(achieved_domains) >= target_domains
                and len(achieved_independent_domains) >= target_independent_domains
            ):
                selected.extend(chosen)
                return finish()
            if attempt == MAX_DISCOVERY_ATTEMPTS:
                selected.extend(chosen)
                return finish()
    finally:
        client.close()

    selected.extend(_select_candidates(
        selected,
        candidates,
        max_sources,
        vendor_domains,
        target_sources,
        target_domains,
        target_independent_domains,
    ))
    return finish()
