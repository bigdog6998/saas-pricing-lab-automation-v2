"""Owner-approved end-to-end staging test for featured-image upload and draft attachment.

Creates or safely recovers one deterministic test image and one unpublished test
draft on staging only. No public publishing endpoint is called.
"""
import os
import struct
import zlib

from .wordpress_client import WordPressDraftClient


STAGING_SITE_URL = "https://staging.saaspricinglab.com"
EXPECTED_USERNAME = "saas_automation"
CONFIRMATION_ENV = "CONFIRM_STAGING_MEDIA_DRAFT_TEST"
TOPIC_ID = "staging-featured-image-verification"
TITLE = "TEST ONLY — SaaS Pricing Lab featured image verification (DO NOT PUBLISH)"
ALT_TEXT = "Small test image used only to verify the staging featured-image integration."
EXCERPT = "Technical staging test only. Not an editorial article; do not publish."


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    payload = kind + data
    return struct.pack(">I", len(data)) + payload + struct.pack(">I", zlib.crc32(payload) & 0xFFFFFFFF)


def make_test_png() -> bytes:
    """Return a tiny valid RGB PNG using only Python's standard library."""
    signature = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0)
    # Two scanlines; each starts with PNG filter byte 0, followed by RGB pixels.
    pixels = b"\x00\xff\x00\xff\x00\xff\x00\xff\x00\x00\x00\xff\x00\xff\x00\xff"
    return signature + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", zlib.compress(pixels)) + _png_chunk(b"IEND", b"")


def run_test():
    if os.getenv(CONFIRMATION_ENV, "").strip().lower() != "true":
        raise SystemExit("Explicit workflow confirmation is required; no WordPress request was made.")

    username = os.getenv("WP_USER", "").strip()
    application_password = os.getenv("WP_APP_PASSWORD", "").strip()
    if not username or not application_password:
        raise SystemExit("Required staging WordPress secrets are not configured.")
    if username != EXPECTED_USERNAME:
        raise SystemExit("The staging test only permits the dedicated automation account.")

    client = WordPressDraftClient(STAGING_SITE_URL, username, application_password)
    identity = client.verify_current_user()
    if identity.get("username") != EXPECTED_USERNAME or "saas_automation" not in identity.get("roles", []):
        raise SystemExit("The authenticated account does not have the expected SaaS Automation role.")

    media = client.upload_image(
        "spl-staging-featured-image-test.png",
        make_test_png(),
        ALT_TEXT,
        content_type="image/png",
    )
    media_id = media.get("media_id")
    if not isinstance(media_id, int) or isinstance(media_id, bool) or media_id <= 0:
        raise SystemExit("WordPress did not confirm a valid staging media ID.")

    content = (
        "<p>This is a technical test draft created only to verify the "
        "SaaS Pricing Lab staging featured-image integration.</p>"
        "<p>This is not an editorial article and must not be published.</p>"
    )
    draft = client.create_draft(
        TOPIC_ID, TITLE, content, excerpt=EXCERPT, featured_media=media_id
    )
    post_id = draft.get("post_id") if isinstance(draft, dict) else None
    if not isinstance(post_id, int) or isinstance(post_id, bool) or post_id <= 0:
        raise SystemExit("WordPress did not confirm a valid unpublished staging draft.")

    verified = client._get_post_by_id(post_id)
    if (
        verified.get("id") != post_id
        or verified.get("slug") != "spl-" + TOPIC_ID
        or verified.get("status") != "draft"
        or verified.get("featured_media") != media_id
        or not client._matches(verified, "spl-" + TOPIC_ID, TITLE, content, EXCERPT, media_id)
    ):
        raise SystemExit("The staging draft or its featured image failed exact read-back verification.")

    return {
        "media_id": media_id,
        "media_slug": media.get("slug"),
        "media_recovered": media.get("recovered") is True,
        "post_id": post_id,
        "post_slug": verified.get("slug"),
        "post_status": verified.get("status"),
        "draft_recovered": draft.get("recovered") is True,
        "featured_media_matches": verified.get("featured_media") == media_id,
    }


def main():
    result = run_test()
    print("Staging featured-image end-to-end test: SUCCESS")
    for key, value in result.items():
        print(f"{key}: {value}")
    print("Target: https://staging.saaspricinglab.com")
    print("Public publishing performed: 0")
    print("Live website requests performed: 0")


if __name__ == "__main__":
    main()
