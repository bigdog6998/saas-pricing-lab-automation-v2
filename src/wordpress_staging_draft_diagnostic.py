"""Read-only diagnosis of existing staging integration test drafts."""
import os

from .wordpress_client import WordPressDraftClient
from .wordpress_staging_draft_test import (
    EXPECTED_USERNAME, STAGING_SITE_URL, TEST_CONTENT, TEST_TITLE, TEST_TOPIC_ID,
)

# These are the three known test drafts created during earlier verification.
# Inspecting by ID is read-only. Content is compared locally and never printed.
KNOWN_STAGING_TEST_DRAFT_IDS = (15, 16, 17)


def main():
    username = os.getenv("WP_USER", "").strip()
    password = os.getenv("WP_APP_PASSWORD", "").strip()
    if username != EXPECTED_USERNAME or not password:
        raise SystemExit("Expected staging automation credentials are not configured.")

    client = WordPressDraftClient(STAGING_SITE_URL, username, password)
    identity = client.verify_current_user()
    if (
        identity.get("username") != EXPECTED_USERNAME
        or identity.get("roles") != ["saas_automation"]
    ):
        raise SystemExit("Authenticated identity is not the expected staging SaaS Automation role.")

    result = client.inspect_draft(TEST_TOPIC_ID, TEST_TITLE, TEST_CONTENT)
    print("Read-only staging draft diagnostic")
    print(f"Target: {STAGING_SITE_URL}")
    print(f"Matching marker-slug draft records: {result.get('count')}")
    print(f"Lookup method: {result.get('lookup_method', 'slug')}")
    if result.get("count") == 1:
        print(f"Marker draft ID: {result.get('post_id')}")
        print(f"Actual WordPress slug: {result.get('actual_slug')}")
        print(f"Slug matches: {result.get('slug_matches')}")
        print(f"Status: {result.get('status')}")
        print(f"Title matches exactly: {result.get('title_matches')}")
        print(f"Content matches exactly: {result.get('content_matches')}")
        print(f"Returned title value type: {result.get('title_value_type')}")
        print(f"Returned content value type: {result.get('content_value_type')}")
        print(f"Raw content available: {result.get('content_raw_available')}")
        print(f"Returned content length: {result.get('content_length')}")
        print(f"All exact checks pass: {result.get('matches')}")
    else:
        print(f"Lookup result: {result.get('reason')}")

    print("Known test draft ID inventory (content compared; content not displayed)")
    for post_id in KNOWN_STAGING_TEST_DRAFT_IDS:
        try:
            item = client.inspect_post_content_by_id(post_id, TEST_TITLE, TEST_CONTENT)
        except Exception as error:
            print(f"Draft ID {post_id}: inspection failed ({type(error).__name__})")
            continue
        print(
            f"Draft ID {post_id}: returned ID={item.get('post_id')}, "
            f"ID matches={item.get('id_matches')}, "
            f"status={item.get('status')}, "
            f"slug={item.get('actual_slug')}, "
            f"title matches={item.get('title_matches')}, "
            f"content matches={item.get('content_matches')}, "
            f"content length={item.get('content_length')}"
        )

    print("WordPress writes performed: 0")
    print("Public publishing performed: 0")
    print("Live website requests performed: 0")


if __name__ == "__main__":
    main()
