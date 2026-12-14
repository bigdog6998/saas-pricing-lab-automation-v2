"""Manual, read-only check of the dedicated staging WordPress account."""
import os

from .wordpress_client import WordPressDraftClient


def main() -> None:
    site_url = "https://staging.saaspricinglab.com"
    username = os.getenv("WP_USER", "").strip()
    application_password = os.getenv("WP_APP_PASSWORD", "").strip()
    if not username or not application_password:
        raise SystemExit("Required staging WordPress secrets are not configured.")

    client = WordPressDraftClient(site_url, username, application_password)
    identity = client.verify_current_user()
    print("Staging WordPress authentication: successful")
    print(f"Verified account: {identity['username']}")
    print(f"WordPress user ID: {identity['user_id']}")
    print(f"Verified role: {', '.join(identity['roles'])}")
    print("Request type: read-only GET")
    print("Posts created or modified: 0")


if __name__ == "__main__":
    main()
