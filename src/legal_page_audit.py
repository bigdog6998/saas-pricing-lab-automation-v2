"""Read-only audit of the site's required legal and trust pages.

This module only compares an inventory with an expected page registry. It does
not create, edit, publish, delete, or otherwise contact WordPress.
"""
import re
import unicodedata


REQUIRED_LEGAL_PAGES = (
    {"key": "about", "title": "About", "slug": "about"},
    {"key": "privacy_policy", "title": "Privacy Policy", "slug": "privacy-policy"},
    {"key": "terms_of_use", "title": "Terms of Use", "slug": "terms-of-use"},
    {"key": "general_disclaimer", "title": "General Disclaimer", "slug": "general-disclaimer"},
    {"key": "contact", "title": "Contact", "slug": "contact"},
    {"key": "editorial_policy", "title": "Editorial Policy", "slug": "editorial-policy"},
    {"key": "corrections_policy", "title": "Corrections Policy", "slug": "corrections-policy"},
)


def _normalize(value):
    if not isinstance(value, str):
        return ""
    normalized = unicodedata.normalize("NFKD", value)
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", "-", normalized.lower()).strip("-")


def audit_legal_pages(published_inventory, known_drafts=()):
    """Report required pages as published, draft-held, or missing.

    known_drafts must come from a human dashboard review; the public WordPress
    API cannot expose private drafts. This function never fetches or changes them.
    """
    if not isinstance(published_inventory, list):
        raise ValueError("Published WordPress inventory must be a list.")
    if not isinstance(known_drafts, (list, tuple)):
        raise ValueError("Known draft inventory must be a list.")

    published_pages = []
    for item in published_inventory:
        if not isinstance(item, dict):
            raise ValueError("Published WordPress inventory contains an invalid item.")
        if item.get("type") != "page":
            continue
        if item.get("status") != "publish":
            raise ValueError("Public inventory included a page that is not published.")
        if (
            not isinstance(item.get("id"), int)
            or isinstance(item.get("id"), bool)
            or item["id"] <= 0
        ):
            raise ValueError("Published page is missing a valid ID.")
        if not isinstance(item.get("title"), str) or not isinstance(item.get("slug"), str):
            raise ValueError("Published page is missing a valid title or slug.")
        published_pages.append(item)

    draft_keys = set()
    for draft in known_drafts:
        if not isinstance(draft, dict):
            raise ValueError("Known draft inventory contains an invalid item.")
        title = draft.get("title")
        slug = draft.get("slug")
        if not isinstance(title, str) or not title.strip():
            raise ValueError("Known draft is missing its title.")
        if slug is not None and not isinstance(slug, str):
            raise ValueError("Known draft slug is invalid.")
        draft_keys.add((_normalize(title), _normalize(slug or "")))

    results = []
    for expected in REQUIRED_LEGAL_PAGES:
        wanted_title = _normalize(expected["title"])
        wanted_slug = _normalize(expected["slug"])
        matches = [
            page for page in published_pages
            if _normalize(page["slug"]) == wanted_slug
            or _normalize(page["title"]) == wanted_title
        ]
        if len(matches) > 1:
            status = "multiple_published_matches_review"
            matched_id = None
        elif matches:
            status = "published"
            matched_id = matches[0]["id"]
        elif (
            (wanted_title, wanted_slug) in draft_keys
            or any(title == wanted_title for title, _ in draft_keys)
            or any(slug == wanted_slug for _, slug in draft_keys)
        ):
            status = "draft_exists_do_not_recreate"
            matched_id = None
        else:
            status = "missing_review_before_creation"
            matched_id = None

        results.append({
            "key": expected["key"],
            "title": expected["title"],
            "slug": expected["slug"],
            "status": status,
            "published_page_id": matched_id,
            "automatic_changes_allowed": False,
        })

    return {
        "mode": "read_only_audit",
        "required_pages": results,
        "missing_count": sum(item["status"] == "missing_review_before_creation" for item in results),
        "draft_hold_count": sum(item["status"] == "draft_exists_do_not_recreate" for item in results),
        "published_count": sum(item["status"] == "published" for item in results),
        "automatic_changes_allowed": False,
    }
