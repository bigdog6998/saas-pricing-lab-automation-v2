from src.gemini_research import research


def main():
    print("Testing Gemini research and Google Search...")

    result = research(
        "Find the official pricing page for HubSpot CRM. "
        "Summarize what the official page says about its pricing. "
        "Use reliable sources and provide citations."
    )

    print("\nRESEARCH RESULT:")
    print(result["research"])

    print("\nSOURCES FOUND:")
    for citation in result["citations"]:
        print(f'{citation["title"]}: {citation["url"]}')

    if not result["citations"]:
        raise RuntimeError("No source citations were returned.")

    print("\nGemini research test successful!")


if __name__ == "__main__":
    main()
