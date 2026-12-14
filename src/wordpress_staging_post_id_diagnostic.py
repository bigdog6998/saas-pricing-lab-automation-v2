"""Read-only inspection of the known staging test post by WordPress ID."""
import os

from .wordpress_client import WordPressDraftClient, WordPressError
from .wordpress_staging_draft_test import EXPECTED_USERNAME, STAGING_SITE_URL, TEST_TITLE

STAGING_TEST_POST_ID = 15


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

    print("Read-only staging post-ID diagnostic")
    print(f"Target: {STAGING_SITE_URL}")
    print(f"Requested post ID: {STAGING_TEST_POST_ID}")
    try:
        result = client.inspect_post_by_id(STAGING_TEST_POST_ID, TEST_TITLE)
    except WordPressError:
        print("Lookup result: WordPress API could not return this post by ID.")
        print("WordPress writes performed: 0")
        print("Public publishing performed: 0")
        print("Live website requests performed: 0")
        raise SystemExit(1)

    print(f"Post ID returned: {result.get('post_id')}")
    print(f"ID matches requested: {result.get('id_matches')}")
    print(f"Actual slug: {result.get('actual_slug')}")
    print(f"Status: {result.get('status')}")
    print(f"Title matches exactly: {result.get('title_matches')}")
    print(f"Raw title available: {result.get('title_raw_available')}")
    print("Post content retrieved: no")
    print("WordPress writes performed: 0")
    print("Public publishing performed: 0")
    print("Live website requests performed: 0")


if __name__ == "__main__":
    main()
