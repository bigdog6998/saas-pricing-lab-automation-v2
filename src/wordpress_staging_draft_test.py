"""Create and verify one clearly labeled test draft on staging only.

This manual utility is separate from the normal publishing pipeline. It uses a
fixed topic marker and exact fixed content so reruns recover the same draft
instead of creating duplicates.
"""
import os

from .wordpress_client import WordPressDraftClient


STAGING_SITE_URL = "https://staging.saaspricinglab.com"
EXPECTED_USERNAME = "saas_automation"
CONFIRMATION_ENV = "CONFIRM_STAGING_DRAFT_TEST"
TEST_TOPIC_ID = "staging-connection-verification"
TEST_TITLE = "TEST ONLY — SaaS Pricing Lab staging draft verification (DO NOT PUBLISH)"
TEST_CONTENT = (
    "<p>This is a technical test draft created only to verify the "
    "SaaS Pricing Lab staging WordPress integration.</p>"
    "<p>This is not an editorial article, has not passed editorial review, "
    "and must not be published. It contains no approved public-facing content.</p>"
    "<p>After the integration test is complete, the site owner may delete "
    "this test draft from the staging WordPress dashboard.</p>"
)


def run_test():
    """Verify the dedicated SaaS Automation account, then create/recover one draft."""
    if os.getenv(CONFIRMATION_ENV, "").strip().lower() != "true":
        raise SystemExit(
            "Explicit workflow confirmation is required; no WordPress request was made."
        )

    username = os.getenv("WP_USER", "").strip()
    application_password = os.getenv("WP_APP_PASSWORD", "").strip()
    if not username or not application_password:
        raise SystemExit("Required staging WordPress secrets are not configured.")
    if username != EXPECTED_USERNAME:
        raise SystemExit("The staging test only permits the dedicated automation account.")

    client = WordPressDraftClient(
        STAGING_SITE_URL, username, application_password
    )
    identity = client.verify_current_user()
    if (
        identity.get("username") != EXPECTED_USERNAME
        or "saas_automation" not in identity.get("roles", [])
    ):
        raise SystemExit("The authenticated account is not the expected staging SaaS Automation role.")

    draft = client.create_draft(
        TEST_TOPIC_ID, TEST_TITLE, TEST_CONTENT
    )
    if (
        not isinstance(draft, dict)
        or not isinstance(draft.get("post_id"), int)
        or isinstance(draft.get("post_id"), bool)
        or draft["post_id"] <= 0
        or draft.get("slug") != "spl-" + TEST_TOPIC_ID
        or draft.get("status") != "draft"
    ):
        raise SystemExit("WordPress did not confirm the exact unpublished staging test draft.")

    return draft


def main() -> None:
    draft = run_test()
    print("Staging test draft: successfully created and remotely verified")
    print(f"WordPress draft ID: {draft['post_id']}")
    print(f"Draft marker: {draft['slug']}")
    print(f"Draft status: {draft['status']}")
    print(f"Existing identical draft recovered: {draft.get('recovered') is True}")
    print("Target: https://staging.saaspricinglab.com")
    print("Public publishing performed: 0")
    print("Live website requests performed: 0")


if __name__ == "__main__":
    main()
