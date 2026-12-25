"""Deterministic official vendor-page checks for candidate topic ideas.

A vendor domain must come from a trusted vendor record, never from the search
result itself. The fetched page is checked against that domain and must contain
pricing-relevant content. Search snippets are never used as evidence.
"""
import re
from urllib.parse import urlparse

from .official_sources import fetch_official_page, normalize_hostname


PRICING_SIGNALS = (
    "pricing", "plans", "billing", "per user", "per seat", "monthly",
    "annual", "free plan", "subscription", "credits", "usage",
)
COMMUNITY_PATH_SEGMENTS = {
    "answers", "community", "forum", "forums", "questions", "discussions",
    "q-and-a", "q&a",
}


def _matches_vendor_domain(hostname, vendor_domain):
    return hostname == vendor_domain or hostname.endswith("." + vendor_domain)


def _reject_community_page(url):
    """Community Q&A and forum pages are not authoritative pricing evidence."""
    path_segments = {
        segment.casefold()
        for segment in urlparse(url).path.split("/")
        if segment
    }
    if path_segments & COMMUNITY_PATH_SEGMENTS:
        raise ValueError("Community, forum, and Q&A pages are not authoritative vendor pricing sources.")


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
    page = page_fetcher(candidate_url, [candidate_host])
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
    if len(matched) < 2:
        raise ValueError("Fetched vendor page lacks sufficient pricing-related content.")
    return {
        "source_url": page["source_url"],
        "vendor_domain": trusted_root,
        "checked_at": page["checked_at"],
        "content_sha256": __import__("hashlib").sha256(
            content.encode("utf-8")
        ).hexdigest(),
        "pricing_signals": matched,
        "verification_method": "trusted_vendor_domain_and_fetched_page_content",
    }


def verify_idea_vendor_sources(idea, vendor_domains, fetcher=None):
    """Return a source-validation report; never mutates the supplied idea."""
    if not isinstance(idea, dict):
        raise ValueError("A topic idea record is required.")
    if not isinstance(vendor_domains, dict) or not vendor_domains:
        raise ValueError("A trusted vendor-domain mapping is required.")
    results = []
    failures = []
    for url in idea.get("candidate_source_urls", []):
        host = urlparse(url).hostname or ""
        matches = [
            root for root in vendor_domains.values()
            if isinstance(root, str)
            and _matches_vendor_domain(
                normalize_hostname(host), normalize_hostname(root)
            )
        ]
        if len(matches) != 1:
            failures.append({"url": url, "reason": "no_unique_trusted_vendor_domain"})
            continue
        try:
            results.append(verify_official_vendor_page(url, matches[0], fetcher))
        except (TypeError, ValueError, OSError) as error:
            failures.append({"url": url, "reason": str(error)[:240]})
    return {
        "passed": bool(results) and not failures,
        "official_source_urls": [item["source_url"] for item in results],
        "checked_at": results[0]["checked_at"] if results else "",
        "results": results,
        "failures": failures,
    }
