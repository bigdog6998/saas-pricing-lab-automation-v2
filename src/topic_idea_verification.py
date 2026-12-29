"""Deterministic official vendor-page checks for candidate topic ideas.

A vendor domain must come from a trusted vendor record, never from the search
result itself. The fetched page is checked against that domain and must contain
pricing-relevant content. Search snippets are never used as evidence.
"""
import re
from urllib.parse import urlparse

from .official_sources import fetch_official_page, normalize_hostname


PRICING_SIGNALS = (
    "pricing", "price", "plans", "billing", "subscription", "per user",
    "per seat", "per site", "per month", "per year", "free plan",
    "free trial", "monthly billing", "annual billing", "usage-based pricing",
    "overage", "starting at", "contact sales", "request a quote",
    "volume discount", "packages", "editions", "tiers", "usage credits",
    "add-ons", "minimum commitment", "seat-based", "per transaction",
)
# Count independent evidence families rather than overlapping synonyms.
# For example, "pricing, price, and plans" is only two families, not three.
PRICING_SIGNAL_GROUPS = (
    ("price_terms", ("pricing", "price", "starting at")),
    ("plan_terms", ("plans", "free plan", "free trial", "packages", "editions", "tiers")),
    ("billing_terms", ("billing", "subscription", "monthly billing", "annual billing", "billing cycle")),
    ("unit_terms", ("per user", "per seat", "per site", "per month", "per year", "per transaction")),
    ("usage_terms", ("usage-based pricing", "overage", "usage credits", "consumption-based")),
    ("sales_terms", ("contact sales", "request a quote", "pricing available upon request")),
    ("discount_terms", ("volume discount", "annual discount", "multi-year discount")),
    ("add_on_terms", ("add-on pricing", "paid add-ons", "additional credits", "minimum commitment")),
)
PRICING_INTENT_PATTERN = re.compile(
    r"\b(?:pricing|prices?|price\s+(?:per|of|for|comparison|comparisons)|"
    r"how much(?: does| do| is| are)?|"
    r"costs?(?!\s+(?:management|optimization|optimisation|strategy|strategies))|"
    r"licensing|licenses?|"
    r"per[- ](?:seat|user|month|year|site|license|api call|row|record|event|gb)|"
    r"free[- ](?:plan|trial)|"
    r"free[- ]vs[- ]paid[- ]plans?|plans?\s+comparisons?|"
    r"compare\s+(?:the\s+)?plans?|usage[- ]based pricing|"
    r"(?:subscription|site|product|service)\s+(?:plans?|packages?|tiers?|editions?)|"
    r"billing(?!\s+(?:settings|updates|support|help))(?!\s+and\s+subscriptions)|"
    r"(?:ai|usage) credits|"
    r"(?:pricing|price)\s+(?:tiers?|packages?|editions?|add-ons?)|"
    r"(?:usage|seat|license|transaction)[- ]based\s+(?:pricing|plans?))\b",
    re.IGNORECASE,
)
HARD_PRICING_EVIDENCE = re.compile(
    r"(?:\$\s?\d+(?:[,.]\d{2})?|\bUSD\s?\d+|"
    r"\bper\s+(?:user|seat|site|month|year|license|api call|row|record|event|gb)\b|"
    r"\b(?:monthly|annual|yearly)\s+(?:billing|subscription)\b|"
    r"\bcontact sales\b|\btalk to sales\b|"
    r"\brequest (?:a )?(?:quote|pricing)\b|\bstarting at\b|"
    r"\bfree plan\b|\bfree trial\b|"
    r"\busage[- ]based pricing\b|\bvolume discounts?\b|"
    r"\b(?:pricing|price) (?:tiers?|packages?|editions?)\b|"
    r"\b(?:additional|extra) (?:credits|users|seats)\b|"
    r"\bminimum commitment\b|\badd-on pricing\b|"
    r"\bpricing (?:is )?available (?:upon|on) request\b)",
    re.IGNORECASE,
)
COMMUNITY_PATH_SEGMENTS = {
    "answers", "community", "forum", "forums", "questions", "discussions",
    "q-and-a", "q&a", "marketplace", "made-in-webflow", "tools", "showcase",
    "templates", "jobs", "careers", "apply",
}
NON_PRICING_SUBDOMAINS = {
    "community", "forums", "forum", "jobs", "job-boards", "apply",
    "careers", "marketplace", "discuss", "talk",
}


def has_pricing_intent(value):
    """Require explicit pricing language in a topic or source path."""
    return bool(PRICING_INTENT_PATTERN.search(str(value or "")))


def idea_has_pricing_intent(idea):
    """Accept clear keyword intent or a clean, non-concatenated title fallback.

    Search-result titles sometimes append unrelated results. Therefore a title
    can supply intent only when it is short and contains no result separators.
    Explicitly administrative cost/billing keywords cannot be rescued by a
    generic pricing word elsewhere in the title.
    """
    if not isinstance(idea, dict):
        return False
    keyword = str(idea.get("primary_keyword", "") or "")
    title = str(idea.get("title", "") or "")
    administrative = re.compile(
        r"\b(?:cost management|cost optimization|cost optimisation|"
        r"billing settings|billing updates|billing support|"
        r"manage billing|account billing|billing and subscriptions|"
        r"manage (?:your )?.*subscription.*billing|"
        r"turn recurring billing on or off)\b",
        re.IGNORECASE,
    )
    if has_pricing_intent(keyword):
        return True
    if administrative.search(keyword):
        return False
    if len(title) > 180 or "|" in title or "…" in title or "..." in title:
        return False
    return has_pricing_intent(title)


def is_non_pricing_source_url(url):
    """Reject community, marketplace, job, tool, and user-generated pages."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").casefold()
    first_label = host.split(".", 1)[0]
    path_segments = {
        segment.casefold()
        for segment in parsed.path.split("/")
        if segment
    }
    return first_label in NON_PRICING_SUBDOMAINS or bool(
        path_segments & COMMUNITY_PATH_SEGMENTS
    )


def _matches_vendor_domain(hostname, vendor_domain):
    return hostname == vendor_domain or hostname.endswith("." + vendor_domain)


def _reject_community_page(url):
    """Reject community, marketplace, tool, and user-generated pages."""
    if is_non_pricing_source_url(url):
        raise ValueError(
            "Community, marketplace, tool, job, and user-generated pages are not authoritative pricing sources."
        )


def verify_official_vendor_page(candidate_url, vendor_domain, fetcher=None):
    """Fetch and validate one page against a trusted vendor root domain.

    The trusted vendor root must be supplied by a caller that obtained it from
    a vetted vendor registry or a separate owner-reviewed record. This helper
    cannot independently prove corporate ownership from a URL.
    """
    if not isinstance(candidate_url, str) or not candidate_url.strip():
        raise ValueError("A candidate URL is required.")
    trusted_root = normalize_hostname(vendor_domain)
    parsed = urlparse(candidate_url)
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise ValueError("The candidate must be an HTTPS publisher page.")
    _reject_community_page(candidate_url)
    candidate_host = normalize_hostname(parsed.hostname)
    if not _matches_vendor_domain(candidate_host, trusted_root):
        raise ValueError("Candidate page does not match the trusted vendor domain.")
    page_fetcher = fetcher or fetch_official_page
    page = page_fetcher(candidate_url, sorted({trusted_root, candidate_host}))
    final = urlparse(page.get("source_url", ""))
    if not final.hostname or not _matches_vendor_domain(
        normalize_hostname(final.hostname), trusted_root
    ):
        raise ValueError("Fetched page redirected outside the trusted vendor domain.")
    _reject_community_page(page["source_url"])
    content = page.get("content")
    if not isinstance(content, str) or len(content.strip()) < 80:
        raise ValueError("Fetched vendor page has insufficient readable content.")
    lowered = content.casefold()
    matched = [signal for signal in PRICING_SIGNALS if signal in lowered]
    matched_groups = [
        group for group, signals in PRICING_SIGNAL_GROUPS
        if any(signal in lowered for signal in signals)
    ]
    if len(matched_groups) < 2 or not HARD_PRICING_EVIDENCE.search(content):
        raise ValueError(
            "Fetched vendor page lacks explicit pricing evidence such as a price, billing unit, plan term, or sales quote."
        )
    return {
        "source_url": page["source_url"],
        "vendor_domain": trusted_root,
        "checked_at": page["checked_at"],
        "content_sha256": __import__("hashlib").sha256(
            content.encode("utf-8")
        ).hexdigest(),
        "pricing_signals": matched,
        "pricing_signal_groups": matched_groups,
        "verification_method": "trusted_vendor_domain_two_distinct_pricing_signal_groups_and_fetched_page_evidence",
    }


def _is_retryable_source_error(error):
    """Treat network/unknown fetch failures as retryable, never as proof of invalidity."""
    if isinstance(error, OSError):
        return True
    message = str(error or "").casefold()
    retryable_markers = (
        "timed out", "timeout", "connection reset", "connection refused",
        "connection aborted", "temporary", "temporarily", "try again",
        "hostname could not be resolved", "name or service not known",
        "temporary failure in name resolution", "too many requests",
        "rate limit", "http error 429", "http error 500", "http error 502",
        "http error 503", "http error 504", "service unavailable",
        "bad gateway", "gateway timeout", "captcha", "cloudflare",
        "bot protection", "access denied",
    )
    permanent_markers = (
        "does not explicitly identify a pricing topic",
        "no_unique_trusted_vendor_domain",
        "candidate does not map to one curated vendor root",
        "candidate page does not match the trusted vendor domain",
        "community, marketplace, tool, job, and user-generated pages are not authoritative",
        "candidate must be an https publisher page",
        "must not target a local host",
        "ip addresses cannot be approved",
    )
    if any(marker in message for marker in retryable_markers):
        return True
    if any(marker in message for marker in permanent_markers):
        return False
    # An unrecognized failure is safer to retry than to use as a rejection signal.
    return True


def verify_idea_vendor_sources(idea, vendor_domains, fetcher=None):
    """Return a source-validation report; never mutates the supplied idea."""
    if not isinstance(idea, dict):
        raise ValueError("A topic idea record is required.")
    if not isinstance(vendor_domains, dict) or not vendor_domains:
        raise ValueError("A trusted vendor-domain mapping is required.")
    results = []
    failures = []
    if not idea_has_pricing_intent(idea):
        return {
            "passed": False,
            "official_source_urls": [],
            "checked_at": "",
            "results": [],
            "failures": [{
                "url": "",
                "reason": "Idea title or primary keyword does not explicitly identify a pricing topic.",
                "failure_type": "PolicyError",
                "retryable": False,
            }],
        }
    source_urls = list(dict.fromkeys(
        list(idea.get("candidate_source_urls", []))
        + list(idea.get("official_source_urls", []))
    ))
    if not source_urls:
        failures.append({
            "url": "",
            "reason": "No candidate or saved official source URL is available; source discovery is required.",
            "failure_type": "MissingSource",
            # Missing evidence calls for source discovery; it does not prove
            # that a previously validated idea is invalid.
            "retryable": True,
        })
    for url in source_urls:
        host = urlparse(url).hostname or ""
        matches = [
            root for root in vendor_domains.values()
            if isinstance(root, str)
            and _matches_vendor_domain(
                normalize_hostname(host), normalize_hostname(root)
            )
        ]
        if len(matches) != 1:
            failures.append({
                "url": url,
                "reason": "no_unique_trusted_vendor_domain",
                "failure_type": "PolicyError",
                "retryable": False,
            })
            continue
        try:
            results.append(verify_official_vendor_page(url, matches[0], fetcher))
        except (TypeError, ValueError, OSError) as error:
            failures.append({
                "url": url,
                "reason": str(error)[:240],
                "failure_type": type(error).__name__,
                "retryable": _is_retryable_source_error(error),
            })
    return {
        "passed": bool(results),
        "official_source_urls": [item["source_url"] for item in results],
        "checked_at": results[0]["checked_at"] if results else "",
        "results": results,
        "failures": failures,
    }
