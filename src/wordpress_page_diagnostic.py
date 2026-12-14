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
    """Return safe page summaries and exact-field comparisons using GET only."""
    if not isinstance(pages, (tuple, list)) or not pages:
        raise ValueError("A non-empty page manifest is required.")
    builder.verify_identity()
    results = []
    for spec in pages:
        found = builder._lookup(spec.slug)
        matches = []
        for page in found:
            title = builder._raw(page.get("title"))
            content = builder._raw(page.get("content"))
            matches.append({
                "id": page.get("id"),
                "slug_matches": page.get("slug") == spec.slug,
                "status": page.get("status", "unknown"),
                "is_draft": page.get("status") == "draft",
                "title_matches": title == spec.title,
                "title_length": len(title) if isinstance(title, str) else None,
                "content_matches": content == spec.content,
                "content_length": len(content) if isinstance(content, str) else None,
                "expected_title_length": len(spec.title),
                "expected_content_length": len(spec.content),
            })
        results.append({
            "slug": spec.slug,
            "matches_found": len(found),
            "statuses": sorted({
                page.get("status", "unknown")
                for page in found
                if isinstance(page, dict)
            }),
            "pages": matches,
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
