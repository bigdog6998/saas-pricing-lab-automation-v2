"""Read-only diagnostics for the approved WordPress staging site.

This module performs identity verification and page lookups only. It has no
page creation, update, publish, delete, or production-site code path.
"""
from __future__ import annotations

import json
import os

from src.wordpress_page_builder import (
    PAGES,
    PageBuilderError,
    WordPressPageBuilder,
)


def diagnose(builder: WordPressPageBuilder, pages=PAGES):
    """Return page status summaries using GET requests only."""
    if not isinstance(pages, (tuple, list)) or not pages:
        raise ValueError("A non-empty page manifest is required.")
    builder.verify_identity()
    results = []
    for spec in pages:
        found = builder._lookup(spec.slug)
        results.append({
            "slug": spec.slug,
            "matches_found": len(found),
            "statuses": sorted({
                page.get("status", "unknown")
                for page in found
                if isinstance(page, dict)
            }),
        })
    return results


def main():
    site_url = os.getenv("WP_URL", "").strip()
    username = os.getenv("WP_USER", "").strip()
    password = os.getenv("WP_APP_PASSWORD", "").strip()
    builder = WordPressPageBuilder(site_url, username, password)
    try:
        results = diagnose(builder)
    except PageBuilderError as error:
        # PageBuilderResponseError contains only sanitized server diagnostics.
        raise SystemExit(f"Read-only WordPress diagnostic failed: {error}") from None
    print(json.dumps({
        "target": "staging.saaspricinglab.com",
        "mode": "read-only",
        "writes_performed": False,
        "production_accessed": False,
        "pages": results,
    }, indent=2))


if __name__ == "__main__":
    main()
