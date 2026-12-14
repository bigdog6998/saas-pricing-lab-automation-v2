"""Read-only diagnostics for the approved WordPress staging site.

This module performs identity verification and page/media lookups only. It has
no page creation, update, publish, delete, or production-site code path.
"""
from __future__ import annotations

import json
import os
import re
from urllib.parse import urlencode

from src.wordpress_page_builder import (
    PAGES,
    LOOKUP_STATUSES,
    PageBuilderError,
    WordPressPageBuilder,
)


def _unexpected_slug_candidates(builder, pages):
    """Find managed pages WordPress may have saved under a changed slug."""
    expected_by_title = {spec.title: spec.slug for spec in pages}
    expected_slugs = {spec.slug for spec in pages}
    candidates = {}
    # WordPress may reserve a slug for a trashed page. Inventory Trash
    # separately so a hidden canonical-slug conflict is visible without writes.
    inventory_statuses = (*LOOKUP_STATUSES, "trash")
    for status in inventory_statuses:
        query = urlencode({
            "context": "edit",
            "per_page": 100,
            "page": 1,
            "status[]": status,
            "_fields": "id,slug,status,title",
        })
        records = builder._request("GET", builder.api_root + "/pages?" + query)
        if not isinstance(records, list):
            raise PageBuilderError("WordPress returned an invalid page inventory.")
        for page in records:
            if not isinstance(page, dict):
                raise PageBuilderError("WordPress returned an invalid page inventory.")
            page_id = page.get("id")
            slug = page.get("slug")
            page_status = page.get("status")
            title = builder._raw(page.get("title"))
            if (not isinstance(page_id, int) or isinstance(page_id, bool)
                    or page_id <= 0 or not isinstance(slug, str)
                    or not re.fullmatch(r"[a-z0-9-]{1,200}", slug)
                    or not isinstance(page_status, str)):
                continue
            expected_slug = expected_by_title.get(title)
            related_slug = (
                slug in expected_slugs
                or any(slug.startswith(target + "-") for target in expected_slugs)
            )
            canonical_slug_conflict = slug == "privacy-policy" and page_status == "trash"
            if expected_slug or related_slug or canonical_slug_conflict:
                candidate = {
                    "id": page_id,
                    "slug": slug,
                    "status": page_status,
                    "expected_slug": expected_slug,
                    "canonical_slug_conflict": canonical_slug_conflict,
                }
                # Fetch only likely managed pages by ID, and compare their
                # content without returning page text or private page data.
                if expected_slug:
                    spec = next(item for item in pages if item.slug == expected_slug)
                    detail_query = urlencode({
                        "context": "edit",
                        "_fields": "id,slug,status,title,content",
                    })
                    detail = builder._request(
                        "GET", builder.api_root + f"/pages/{page_id}?" + detail_query
                    )
                    title = builder._raw(detail.get("title")) if isinstance(detail, dict) else None
                    content = builder._raw(detail.get("content")) if isinstance(detail, dict) else None
                    candidate.update({
                        "title_matches": title == spec.title,
                        "content_matches": content == spec.content,
                        "title_length": len(title) if isinstance(title, str) else None,
                        "content_length": len(content) if isinstance(content, str) else None,
                        "expected_title_length": len(spec.title),
                        "expected_content_length": len(spec.content),
                    })
                candidates[page_id] = candidate
    return sorted(candidates.values(), key=lambda item: item["id"])


def _media_slug_conflicts(builder, pages):
    """Check whether an attachment/media item reserves a managed page slug."""
    conflicts = []
    for spec in pages:
        query = urlencode({
            "slug": spec.slug,
            "context": "edit",
            "per_page": 20,
            "_fields": "id,slug,status,media_type,mime_type",
        })
        records = builder._request("GET", builder.api_root + "/media?" + query)
        if not isinstance(records, list):
            raise PageBuilderError("WordPress returned an invalid media slug lookup.")
        for item in records:
            if not isinstance(item, dict):
                raise PageBuilderError("WordPress returned an invalid media slug lookup.")
            item_id = item.get("id")
            slug = item.get("slug")
            if (
                isinstance(item_id, int) and not isinstance(item_id, bool)
                and item_id > 0 and slug == spec.slug
            ):
                conflicts.append({
                    "id": item_id,
                    "slug": slug,
                    "status": item.get("status"),
                    "media_type": item.get("media_type"),
                    "mime_type": item.get("mime_type"),
                    "conflicts_with_page_slug": spec.slug,
                })
    return sorted(conflicts, key=lambda item: (item["slug"], item["id"]))



def _other_content_type_slug_conflicts(builder, pages):
    """Check registered REST content types for exact managed-slug conflicts."""
    types = builder._request(
        "GET", builder.api_root + "/types?context=edit"
    )
    if not isinstance(types, dict):
        raise PageBuilderError("WordPress returned an invalid content-type inventory.")

    rest_bases = set()
    for type_info in types.values():
        if not isinstance(type_info, dict) or type_info.get("show_in_rest") is not True:
            continue
        rest_base = type_info.get("rest_base")
        if (
            isinstance(rest_base, str)
            and re.fullmatch(r"[a-z0-9_-]{1,80}", rest_base)
            and rest_base not in {"pages", "media"}
        ):
            rest_bases.add(rest_base)

    conflicts = []
    for rest_base in sorted(rest_bases):
        for spec in pages:
            query = urlencode({
                "slug": spec.slug,
                "context": "edit",
                "per_page": 20,
                "_fields": "id,slug,status,type",
            })
            records = builder._request(
                "GET", builder.api_root + f"/{rest_base}?" + query
            )
            if not isinstance(records, list):
                raise PageBuilderError("WordPress returned an invalid content-type slug lookup.")
            for item in records:
                if not isinstance(item, dict):
                    raise PageBuilderError("WordPress returned an invalid content-type slug lookup.")
                item_id = item.get("id")
                if (
                    isinstance(item_id, int) and not isinstance(item_id, bool)
                    and item_id > 0 and item.get("slug") == spec.slug
                ):
                    conflicts.append({
                        "content_type_endpoint": rest_base,
                        "id": item_id,
                        "slug": spec.slug,
                        "status": item.get("status"),
                        "type": item.get("type"),
                        "conflicts_with_page_slug": spec.slug,
                    })
    return sorted(
        conflicts,
        key=lambda item: (item["content_type_endpoint"], item["slug"], item["id"]),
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
    return {
        "pages": results,
        "unexpected_slug_candidates": _unexpected_slug_candidates(builder, pages),
        "media_slug_conflicts": _media_slug_conflicts(builder, pages),
        "other_content_type_slug_conflicts": _other_content_type_slug_conflicts(builder, pages),
    }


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
        **results,
    }, indent=2))


if __name__ == "__main__":
    main()
