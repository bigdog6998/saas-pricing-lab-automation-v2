from src.official_sources import fetch_official_page


SOURCE_URL = (
    "https://www.microsoft.com/en-us/"
    "power-platform/products/power-automate/pricing"
)

APPROVED_DOMAINS = ["microsoft.com"]


def main():
    print("Testing Microsoft's official pricing page.")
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
    print(content[:1000])
    print("\n--- End diagnostic results ---")

    if len(content) < 100:
        raise RuntimeError(
            "The official pricing page returned too little readable text."
        )

    print("\nMicrosoft official-source fetch successful.")


if __name__ == "__main__":
    main()

