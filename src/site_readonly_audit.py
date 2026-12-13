"""Read-only production inventory audit for AdSense-only and legal-page readiness.

The live entry point uses unauthenticated WordPress GET requests only. It never
creates, edits, publishes, deletes, or authenticates to WordPress.
"""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlsplit

from .legal_page_audit import audit_legal_pages
from .wordpress_inventory import WordPressPublicInventory
from .wordpress_publisher import _is_affiliate_or_tracking_url

PRODUCTION_SITE_URL = "https://saaspricinglab.com"
STAGING_HOST = "staging.saaspricinglab.com"
MAX_INVENTORY_ITEMS = 4000


def audit_public_inventory(inventory):
    """Audit published content links and required legal pages without writes."""
    if not isinstance(inventory, list) or len(inventory) > MAX_INVENTORY_ITEMS:
        raise ValueError("Published site inventory is invalid or exceeds its safe limit.")

    affiliate_tracking_links = []
    insecure_http_links = []
    staging_links = []
    unsafe_scheme_links = []
    total_links = 0
    post_count = 0
    page_count = 0

    for item in inventory:
        if not isinstance(item, dict):
            raise ValueError("Published site inventory contains an invalid item.")
        item_id = item.get("id")
        if (
            not isinstance(item_id, int)
            or isinstance(item_id, bool)
            or item_id <= 0
            or item.get("status") != "publish"
            or not isinstance(item.get("title"), str)
            or not item.get("title", "").strip()
            or not isinstance(item.get("slug"), str)
        ):
            raise ValueError("Published site inventory contains an invalid or non-public record.")
        item_type = item.get("type")
        if item_type == "post":
            post_count += 1
        elif item_type == "page":
            page_count += 1
        else:
            raise ValueError("Published site inventory contains an unknown content type.")

        links = item.get("links", [])
        if not isinstance(links, list) or len(links) > 500:
            raise ValueError("Published content contains an invalid link list.")
        total_links += len(links)

        for href in links:
            if not isinstance(href, str) or not href.strip() or len(href) > 2048:
                unsafe_scheme_links.append({
                    "content_type": item_type,
                    "content_id": item.get("id"),
                    "title": item.get("title"),
                    "href": "[invalid or oversized link]",
                })
                continue

            href = href.strip()
            reference = {
                "content_type": item_type,
                "content_id": item.get("id"),
                "title": item.get("title"),
                "href": href,
            }
            if _is_affiliate_or_tracking_url(href):
                affiliate_tracking_links.append(reference)

            try:
                parsed = urlsplit(href)
                host = (parsed.hostname or "").casefold().rstrip(".")
            except ValueError:
                unsafe_scheme_links.append(reference)
                continue

            if parsed.scheme.casefold() == "http":
                insecure_http_links.append(reference)
            if host == STAGING_HOST:
                staging_links.append(reference)
            if parsed.scheme and parsed.scheme.casefold() not in {"http", "https", "mailto"}:
                unsafe_scheme_links.append(reference)

    legal = audit_legal_pages(inventory)
    return {
        "mode": "read_only_public_inventory",
        "site_url": PRODUCTION_SITE_URL,
        "published_posts": post_count,
        "published_pages": page_count,
        "total_links": total_links,
        "affiliate_or_tracking_link_count": len(affiliate_tracking_links),
        "affiliate_or_tracking_links": affiliate_tracking_links,
        "insecure_http_link_count": len(insecure_http_links),
        "insecure_http_links": insecure_http_links,
        "staging_link_count": len(staging_links),
        "staging_links": staging_links,
        "unsafe_scheme_link_count": len(unsafe_scheme_links),
        "unsafe_scheme_links": unsafe_scheme_links,
        "legal_pages": legal,
        "automatic_changes_allowed": False,
        "limitations": [
            "Only publicly published WordPress posts and pages are visible.",
            "Private drafts are not included in the public inventory.",
            "This audit does not verify Google Search Console, AdSense approval, cookie consent, or actual search-engine indexing.",
            "A detected link is reported for owner review; this tool never edits or removes it.",
        ],
    }


def audit_live_production_site():
    inventory = WordPressPublicInventory(PRODUCTION_SITE_URL).fetch()
    return audit_public_inventory(inventory)


def main():
    report = audit_live_production_site()
    output = Path("site-readonly-audit-report.json")
    output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Public posts: {report['published_posts']}")
    print(f"Public pages: {report['published_pages']}")
    print(f"Links inspected: {report['total_links']}")
    print(f"Affiliate/tracking links flagged: {report['affiliate_or_tracking_link_count']}")
    print(f"Insecure HTTP links flagged: {report['insecure_http_link_count']}")
    print(f"Staging links flagged: {report['staging_link_count']}")
    print(f"Unsafe-scheme links flagged: {report['unsafe_scheme_link_count']}")
    print(f"Legal pages published: {report['legal_pages']['published_count']}/7")
    print(f"Legal pages missing review: {report['legal_pages']['missing_count']}")
    print("WordPress writes: 0")
    print("Public publishing: 0")
    print("Automatic changes allowed: false")
    print(f"Report file: {output}")


if __name__ == "__main__":
    main()
