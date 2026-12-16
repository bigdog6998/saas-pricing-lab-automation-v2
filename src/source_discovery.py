"""Discover additional approved research pages using Gemini Google Search grounding.

Search results are candidates only. A candidate counts as evidence only after
it passes the existing URL allowlist and the official page fetcher succeeds.
"""
import os
from urllib.parse import urlparse

from google import genai
from google.genai import types

from .gemini_retry import generate_content_with_fallback
from .official_sources import normalize_approved_domains, normalize_hostname, validate_source_url
from .approved_sources import (
    APPROVED_INDEPENDENT_SOURCE_DOMAINS,
    MIN_DISTINCT_SOURCE_DOMAINS,
    MAX_SOURCES_PER_DOMAIN,
    source_domain,
)


MAX_DISCOVERY_CANDIDATES = 30
BLOCKED_DISCOVERY_HOSTS = {"google.com", "googleusercontent.com", "bing.com", "search.yahoo.com", "facebook.com", "instagram.com", "tiktok.com", "x.com", "twitter.com", "pinterest.com", "youtube.com", "youtu.be"}


def validate_discovered_source_url(url):
    """Validate URL shape without requiring a pre-existing publisher allowlist."""
    if not isinstance(url, str) or not url.strip():
        raise ValueError("A discovered source URL must be non-empty text.")
    parsed = urlparse(url.strip())
    if (parsed.scheme.lower() != "https" or not parsed.hostname
        or parsed.username is not None or parsed.password is not None
        or parsed.port not in (None, 443)
        or any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in url)
        or "\\\\" in url):
        raise ValueError("Discovered source URL failed HTTPS safety checks.")
    hostname = normalize_hostname(parsed.hostname)
    if hostname in BLOCKED_DISCOVERY_HOSTS or any(hostname.endswith("." + blocked) for blocked in BLOCKED_DISCOVERY_HOSTS):
        raise ValueError("Search or social platform pages are not research publishers.")
    return parsed


def discover_official_source_urls(
    topic_id: str,
    title: str,
    research_prompt: str,
    seed_urls: list,
    approved_domains: list,
    max_sources: int = 10,
) -> list:
    """Return seed URLs plus grounded, allowlisted research-page candidates."""
    if not isinstance(seed_urls, list) or not seed_urls:
        raise ValueError("At least one seed source URL is required.")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("A topic title is required for source discovery.")
    if not isinstance(research_prompt, str) or not research_prompt.strip():
        raise ValueError("A research prompt is required for source discovery.")
    if not isinstance(max_sources, int) or isinstance(max_sources, bool) or not 5 <= max_sources <= 10:
        raise ValueError("The source discovery limit must be between five and ten.")

    approved = normalize_approved_domains(approved_domains)
    selected = []
    seen = set()
    for url in seed_urls:
        validate_source_url(url, approved)
        parsed = urlparse(url)
        canonical = parsed._replace(
            netloc=normalize_hostname(parsed.hostname),
            fragment="",
        ).geturl().rstrip("/")
        if canonical not in seen:
            selected.append(url)
            seen.add(canonical)

    if len(selected) >= max_sources:
        return selected[:max_sources]

    api_key = os.getenv("GEMINI_API_KEY")
    if not isinstance(api_key, str) or not api_key.strip():
        raise RuntimeError("GEMINI_API_KEY is not configured for source discovery.")

    domains = ", ".join(sorted(approved))
    seed_text = "\n".join(selected)
    prompt = f"""
Find additional directly relevant research pages across the open web for a SaaS buyer research project.

Topic ID: {topic_id}
Article title: {title}
Research scope: {research_prompt[:3500]}
Already supplied seed pages:
{seed_text}

Use Google Search to identify up to {MAX_DISCOVERY_CANDIDATES} additional,
distinct, directly relevant pages from any suitable public publisher.

The research must use at least {MIN_DISTINCT_SOURCE_DOMAINS} distinct
registrable publisher domains, not merely several URLs from one company.
Seek a balanced mix where relevant:
- vendor-owned pricing, product and help documentation for current product facts;
- independent software-review platforms for clearly labelled user-review context;
- established technology/business reporting and analyst research for market context;
- government, standards and institutional sources for regulatory, security or
  technical standards context.

Do not use a third-party review or news page as proof of a vendor's current
price, plan entitlement, contractual term or product feature when the vendor's
own current documentation is the proper authority. Do not treat multiple pages
from one publisher as independent corroboration. Prefer distinct publishers,
avoid more than {MAX_SOURCES_PER_DOMAIN} selected pages per publisher where
possible, and skip irrelevant sources rather than filling a quota.

Do not return search-result pages, social posts, affiliate pages, generic home
pages, or duplicate/near-duplicate URLs. Do not invent URLs. The application
extracts URLs from grounding metadata and independently fetches each page.
Search snippets do not count as research evidence.
"""

    model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
    fallback_model = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite")
    client = genai.Client(api_key=api_key.strip())
    try:
        response, _ = generate_content_with_fallback(
            client,
            prompt,
            model,
            fallback_model,
            config=types.GenerateContentConfig(
                tools=[types.Tool(google_search=types.GoogleSearch())],
                max_output_tokens=1200,
            ),
        )
    finally:
        client.close()

    candidates = []
    response_candidates = getattr(response, "candidates", None) or []
    for candidate in response_candidates:
        metadata = getattr(candidate, "grounding_metadata", None)
        chunks = getattr(metadata, "grounding_chunks", None) or []
        for chunk in chunks:
            web = getattr(chunk, "web", None)
            uri = getattr(web, "uri", None) if web is not None else None
            if not isinstance(uri, str) or not uri.strip():
                continue
            try:
                parsed = validate_discovered_source_url(uri)
            except (TypeError, ValueError):
                continue
            canonical = parsed._replace(
                netloc=normalize_hostname(parsed.hostname),
                fragment="",
            ).geturl().rstrip("/")
            if canonical in seen:
                continue
            seen.add(canonical)
            candidates.append(uri)
            if len(candidates) >= MAX_DISCOVERY_CANDIDATES:
                break
        if len(candidates) >= MAX_DISCOVERY_CANDIDATES:
            break

    # Prefer candidates from publishers not already represented, then
    # balance the remaining slots across domains. Seed URLs remain first.
    selected_domain_counts = {}
    for selected_url in selected:
        domain = source_domain(selected_url)
        selected_domain_counts[domain] = selected_domain_counts.get(domain, 0) + 1

    remaining = list(candidates)
    chosen = []
    while remaining and len(selected) + len(chosen) < max_sources:
        remaining.sort(
            key=lambda candidate: (
                selected_domain_counts.get(source_domain(candidate), 0)
                + sum(1 for item in chosen if source_domain(item) == source_domain(candidate)),
                source_domain(candidate),
            )
        )
        candidate = remaining.pop(0)
        domain = source_domain(candidate)
        current_count = selected_domain_counts.get(domain, 0) + sum(
            1 for item in chosen if source_domain(item) == domain
        )
        if current_count >= MAX_SOURCES_PER_DOMAIN:
            continue
        chosen.append(candidate)

    selected.extend(chosen)
    domain_count = len({source_domain(url) for url in selected})
    if False:
        pass
    return selected
