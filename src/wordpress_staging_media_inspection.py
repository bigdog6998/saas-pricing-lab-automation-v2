"""Read-only inspection for the image possibly left by the earlier staging test.

This module performs authenticated GET requests only. It never uploads, edits,
deletes, creates drafts, or publishes content.
"""
import os
from urllib.parse import urlencode, urlsplit

from .wordpress_client import WordPressDraftClient

STAGING_SITE_URL = "https://staging.saaspricinglab.com"
EXPECTED_USERNAME = "saas_automation"
CONFIRMATION_ENV = "CONFIRM_STAGING_MEDIA_INSPECTION"
TEST_FILENAME = "spl-staging-featured-image-test.png"
MAX_PAGES = 5
PER_PAGE = 100


def _media_filename(item):
    source_url = item.get("source_url")
    if isinstance(source_url, str):
        return urlsplit(source_url).path.rsplit("/", 1)[-1]
    return None


def _title(item):
    value = item.get("title")
    if isinstance(value, dict):
        raw = value.get("raw")
        if isinstance(raw, str):
            return raw
        return value.get("rendered") if isinstance(value.get("rendered"), str) else ""
    return value if isinstance(value, str) else ""


def find_possible_test_media(client):
    """Inspect at most the 500 newest image records and return exact filename matches."""
    matches = []
    for page in range(1, MAX_PAGES + 1):
        query = urlencode({
            "context": "edit",
            "media_type": "image",
            "orderby": "date",
            "order": "desc",
            "per_page": PER_PAGE,
            "page": page,
            "_fields": "id,date,slug,media_type,mime_type,alt_text,source_url,title",
        })
        records = client._request("GET", client.api_root + "/media?" + query)
        if not isinstance(records, list):
            raise RuntimeError("WordPress returned an invalid media inspection response.")
        for item in records:
            if not isinstance(item, dict):
                continue
            filename = _media_filename(item)
            if filename == TEST_FILENAME or _title(item) == TEST_FILENAME:
                matches.append({
                    "id": item.get("id"),
                    "date": item.get("date"),
                    "slug": item.get("slug"),
                    "media_type": item.get("media_type"),
                    "mime_type": item.get("mime_type"),
                    "filename": filename or TEST_FILENAME,
                    "title_matches_filename": _title(item) == TEST_FILENAME,
                    "alt_text_present": bool(
                        isinstance(item.get("alt_text"), str)
                        and item["alt_text"].strip()
                    ),
                    "source_file_matches": filename == TEST_FILENAME,
                })
        if len(records) < PER_PAGE:
            break
    return matches


def run_inspection():
    if os.getenv(CONFIRMATION_ENV, "").strip().lower() != "true":
        raise SystemExit(
            "Explicit read-only inspection confirmation is required; no WordPress request was made."
        )
    username = os.getenv("WP_USER", "").strip()
    application_password = os.getenv("WP_APP_PASSWORD", "").strip()
    if not username or not application_password:
        raise SystemExit("Required staging WordPress secrets are not configured.")
    if username != EXPECTED_USERNAME:
        raise SystemExit("Inspection only permits the dedicated SaaS Automation account.")

    client = WordPressDraftClient(STAGING_SITE_URL, username, application_password)
    identity = client.verify_current_user()
    if identity.get("username") != EXPECTED_USERNAME or "saas_automation" not in identity.get("roles", []):
        raise SystemExit("The authenticated account does not have the expected SaaS Automation role.")

    matches = find_possible_test_media(client)
    return {
        "inspection": "read-only",
        "target": "staging.saaspricinglab.com",
        "filename_searched": TEST_FILENAME,
        "records_scanned_limit": MAX_PAGES * PER_PAGE,
        "matches_found": len(matches),
        "matches": matches,
        "uploads_performed": 0,
        "edits_performed": 0,
        "deletions_performed": 0,
        "drafts_created": 0,
        "public_publishing_performed": 0,
    }


def main():
    result = run_inspection()
    print("Staging media inspection completed.")
    for key, value in result.items():
        print(f"{key}: {value}")


if __name__ == "__main__":
    main()
