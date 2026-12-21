import os

from .gemini_research import research


def main():
    """Test the Gemini research connection without contacting WordPress."""

    if not os.getenv("GEMINI_API_KEY", "").strip():
        raise RuntimeError(
            "GEMINI_API_KEY is not configured in GitHub Secrets."
        )

    print("Testing Gemini research connection...")

    result = research(
        prompt=(
            "Summarize the supplied test material. "
            "Identify the stated product name and pricing details. "
            "Do not invent missing information."
        ),
        source_content=(
            "Test product: Example CRM. "
            "The supplied material does not state a price."
        ),
    )

    if not isinstance(result, dict):
        raise RuntimeError("Gemini returned an invalid research result.")

    research_text = result.get("research")

    if not isinstance(research_text, str) or not research_text.strip():
        raise RuntimeError("Gemini returned empty research.")

    source_length = result.get("source_content_length")
    if (
        not isinstance(source_length, int)
        or isinstance(source_length, bool)
        or source_length <= 0
    ):
        raise RuntimeError("Source content was not processed.")

    print("Gemini research connection successful.")
    print("Research output received.")
    print("No WordPress actions were performed.")


if __name__ == "__main__":
    main()

