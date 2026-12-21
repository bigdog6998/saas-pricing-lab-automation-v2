"""One-time, tightly scoped metadata correction for staging media item 22.

The command checks the dedicated staging account and exact source filename,
updates only title and alt_text on media ID 22, then verifies those fields.
It never uploads files, creates drafts, deletes media, or publishes content.
"""
import os
from urllib.parse import urlencode, urlsplit

from .wordpress_client import WordPressDraftClient, WordPressTransportError

STAGING_SITE_URL = "https://staging.saaspricinglab.com"
EXPECTED_USERNAME = "saas_automation"
CONFIRMATION_ENV = "CONFIRM_STAGING_MEDIA_METADATA_FIX"
TARGET_MEDIA_ID = 22
TARGET_FILENAME = "spl-staging-featured-image-test.png"
TARGET_TITLE = "SaaS Pricing Lab Staging Featured Image Test"
TARGET_ALT_TEXT = (
    "Small test image used only to verify the staging featured-image integration."
)


def _media_filename(item):
    source_url = item.get("source_url")
    if not isinstance(source_url, str):
        return None
    return urlsplit(source_url).path.rsplit("/", 1)[-1]


def _media_url(client, media_id):
    query = urlencode({
        "context": "edit",
        "_fields": "id,slug,media_type,mime_type,alt_text,source_url,title",
    })
    return client.api_root + "/media/" + str(media_id) + "?" + query


def correct_test_media_metadata(client, media_id=TARGET_MEDIA_ID):
    """Guarded single-item PATCH followed by GET verification; never retries PATCH."""
    if media_id != TARGET_MEDIA_ID:
        raise ValueError("Only the approved staging test media ID may be changed.")

    before = client._request("GET", _media_url(client, media_id))
    if not isinstance(before, dict) or before.get("id") != TARGET_MEDIA_ID:
        raise RuntimeError("The expected staging media item could not be verified.")
    if (
        _media_filename(before) != TARGET_FILENAME
        or before.get("media_type") != "image"
        or not isinstance(before.get("slug"), str)
        or not before["slug"].strip()
    ):
        raise RuntimeError(
            "Staging media ID 22 did not match the exact expected test image; no change was made."
        )

    # If the connection drops after WordPress applies the update, recover
    # with the read below. Never repeat the metadata write.
    try:
        client._request(
            "POST",
            client.api_root + "/media/" + str(TARGET_MEDIA_ID),
            {"title": TARGET_TITLE, "alt_text": TARGET_ALT_TEXT},
        )
    except WordPressTransportError:
        pass

    after = client._request("GET", _media_url(client, TARGET_MEDIA_ID))
    title_data = after.get("title") if isinstance(after, dict) else None
    verified_title = (
        title_data.get("raw")
        if isinstance(title_data, dict)
        and isinstance(title_data.get("raw"), str)
        else None
    )
    if (
        not isinstance(after, dict)
        or after.get("id") != TARGET_MEDIA_ID
        or _media_filename(after) != TARGET_FILENAME
        or verified_title != TARGET_TITLE
        or after.get("alt_text") != TARGET_ALT_TEXT
    ):
        raise RuntimeError(
            "Metadata update was sent but exact verification failed; no retry was attempted."
        )

    return {
        "target": "staging.saaspricinglab.com",
        "media_id": TARGET_MEDIA_ID,
        "filename_verified": True,
        "title_verified": True,
        "alt_text_verified": True,
        "uploads_performed": 0,
        "edits_performed": 1,
        "deletions_performed": 0,
        "drafts_created": 0,
        "public_publishing_performed": 0,
    }


def run_fix():
    if os.getenv(CONFIRMATION_ENV, "").strip().lower() != "true":
        raise SystemExit("Explicit staging metadata-fix confirmation is required.")
    username = os.getenv("WP_USER", "").strip()
    application_password = os.getenv("WP_APP_PASSWORD", "").strip()
    if username != EXPECTED_USERNAME or not application_password:
        raise SystemExit("The dedicated staging WordPress credentials are required.")

    client = WordPressDraftClient(STAGING_SITE_URL, username, application_password)
    identity = client.verify_current_user()
    if (
        identity.get("username") != EXPECTED_USERNAME
        or "saas_automation" not in identity.get("roles", [])
    ):
        raise SystemExit("The authenticated account is not the expected SaaS Automation role.")
    return correct_test_media_metadata(client)


def main():
    result = run_fix()
    print("Staging test media metadata correction completed and verified.")
    for key, value in result.items():
        print(f"{key}: {value}")


if __name__ == "__main__":
    main()
