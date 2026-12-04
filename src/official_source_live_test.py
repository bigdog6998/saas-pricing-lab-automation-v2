from src.official_sources import fetch_official_page


SOURCE_URL = "https://www.hubspot.com/pricing"
APPROVED_DOMAINS = ["hubspot.com"]


def main():
    print("Testing a live official pricing-page fetch.")
    print("No website content will be published or changed.")

    result = fetch_official_page(
        SOURCE_URL,
        APPROVED_DOMAINS,
    )

    content = result["content"]

    print("\n--- Diagnostic results ---")
    print(f"Fetched URL: {result['source_url']}")
    print(f"Checked at: {result['checked_at']}")
    print(f"Readable characters: {len(content)}")
    print("\nPage text preview:")
    print(content[:500])
    print("\n--- End diagnostic results ---")

    if len(content) < 100:
        raise RuntimeError(
            "The page returned too little readable text."
        )

    print("\nLive official-source fetch successful.")


if __name__ == "__main__":
    main()
