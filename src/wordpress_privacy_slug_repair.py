"""One-time, tightly scoped repair for the known staging Privacy Policy slug."""
from __future__ import annotations

import json
import os
import time

from src.wordpress_page_builder import (
    PAGES,
    PageBuilderConflictError,
    PageBuilderError,
    PageBuilderUncertainError,
    PageBuilderTransportError,
    WordPressPageBuilder,
    VERIFY_ATTEMPTS,
    VERIFY_DELAY_SECONDS,
)

PAGE_ID = 35
OLD_SLUG = "privacy-policy-2"
NEW_SLUG = "privacy-policy"
SPEC = next(page for page in PAGES if page.slug == NEW_SLUG)


def repair(builder: WordPressPageBuilder):
    """Change only page 35's slug after verifying its complete expected identity."""
    builder.verify_identity()

    # Do not take the canonical slug if any page already owns it.
    canonical = builder._lookup(NEW_SLUG)
    if canonical:
        raise PageBuilderConflictError(
            "The canonical privacy-policy slug is already in use; no changes were made."
        )

    query = "context=edit&_fields=id,slug,status,title,content"
    page = builder._request("GET", builder.api_root + f"/pages/{PAGE_ID}?" + query)
    if not isinstance(page, dict):
        raise PageBuilderError("The selected staging page could not be verified.")
    if (
        page.get("id") != PAGE_ID
        or page.get("slug") != OLD_SLUG
        or page.get("status") != "draft"
        or builder._raw(page.get("title")) != SPEC.title
        or builder._raw(page.get("content")) != SPEC.content
    ):
        raise PageBuilderConflictError(
            "Page 35 no longer matches the verified Privacy Policy draft; no changes were made."
        )

    # A single targeted update: do not change title, content, or status.
    # If the connection drops after WordPress applies it, recover with GET only.
    def verify_repair():
        for attempt in range(VERIFY_ATTEMPTS):
            verified = builder._request(
                "GET", builder.api_root + f"/pages/{PAGE_ID}?" + query
            )
            if (
                isinstance(verified, dict)
                and verified.get("id") == PAGE_ID
                and verified.get("slug") == NEW_SLUG
                and verified.get("status") == "draft"
                and builder._raw(verified.get("title")) == SPEC.title
                and builder._raw(verified.get("content")) == SPEC.content
            ):
                return {
                    "page_id": PAGE_ID,
                    "old_slug": OLD_SLUG,
                    "new_slug": NEW_SLUG,
                    "status": "draft",
                    "title_unchanged": True,
                    "content_unchanged": True,
                    "published": False,
                }
            if attempt + 1 < VERIFY_ATTEMPTS:
                time.sleep(VERIFY_DELAY_SECONDS)
        raise PageBuilderUncertainError(
            "Slug repair could not be verified after read attempts; no second write was sent."
        )

    try:
        updated = builder._request(
            "POST", builder.api_root + f"/pages/{PAGE_ID}", {"slug": NEW_SLUG}
        )
    except PageBuilderTransportError as error:
        try:
            return verify_repair()
        except PageBuilderError as verify_error:
            raise PageBuilderUncertainError(
                "Slug repair outcome is uncertain; read-only verification failed. "
                "No second write was sent."
            ) from verify_error

    if not isinstance(updated, dict) or updated.get("id") != PAGE_ID:
        # A malformed acknowledgement does not prove the write failed.
        return verify_repair()
    return verify_repair()


def main():
    if os.getenv("CONFIRM_PRIVACY_SLUG_REPAIR", "").strip().lower() != "true":
        raise SystemExit("Stopped safely: explicit staging slug-repair confirmation is required.")
    builder = WordPressPageBuilder(
        os.getenv("WP_URL", "").strip(),
        os.getenv("WP_USER", "").strip(),
        os.getenv("WP_APP_PASSWORD", "").strip(),
    )
    try:
        result = repair(builder)
    except PageBuilderError as error:
        raise SystemExit(f"Staging Privacy Policy slug repair stopped safely: {error}") from None
    print(json.dumps({
        "target": "staging.saaspricinglab.com",
        "mode": "single-page-slug-repair",
        "writes_performed": True,
        "production_accessed": False,
        "other_page_ids_modified": [],
        **result,
    }, indent=2))


if __name__ == "__main__":
    main()
