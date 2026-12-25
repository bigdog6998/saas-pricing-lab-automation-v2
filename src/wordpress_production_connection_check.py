"""Read-only production WordPress identity check; never creates or edits posts."""
import os
import sys

from .wordpress_production_client import WordPressProductionClient


def main():
    values = (
        os.getenv("WP_PRODUCTION_URL", "").strip(),
        os.getenv("WP_PRODUCTION_USERNAME", "").strip(),
        os.getenv("WP_PRODUCTION_APP_PASSWORD", "").strip(),
    )
    if not all(values):
        raise SystemExit("Production WordPress protected secrets are missing.")
    client = WordPressProductionClient(*values)
    identity = client.verify_current_user()
    print("Read-only production WordPress connection verified.")
    print(f"Account: {identity['username']}")
    print(f"Role: {', '.join(identity['roles'])}")
    print(f"Required capabilities verified: {', '.join(identity['capabilities_verified'])}")
    print("No posts were created, edited, or published.")


if __name__ == "__main__":
    main()
