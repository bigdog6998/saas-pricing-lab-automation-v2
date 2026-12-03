import os

from google import genai

from src.gemini_retry import run_with_retry


def research(prompt: str, source_content: str = "") -> dict:
    """Analyze supplied official source content using Gemini."""

    api_key = os.getenv("GEMINI_API_KEY")

    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured.")

    model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("A research prompt is required.")

    if not isinstance(source_content, str):
        raise ValueError("Source content must be text.")

    if not source_content.strip():
        raise ValueError("Official source content is required.")

    if len(source_content) > 30000:
        raise ValueError("Source content exceeds the allowed size.")

    full_prompt = (
        "You are researching SaaS pricing for SaaS Pricing Lab.\n\n"
        "Use only the supplied source content. Do not invent prices, "
        "features, billing periods, discounts, or plan details.\n"
        "If information is missing, say it is not stated in the source.\n"
        "Distinguish monthly and annual billing. Preserve currency, "
        "seat limits, usage limits, and important caveats.\n\n"
        f"RESEARCH TASK:\n{prompt.strip()}\n\n"
        f"OFFICIAL SOURCE CONTENT:\n{source_content}\n\n"
        "Return a clear factual summary. Do not claim that you "
        "independently verified anything beyond the supplied content."
    )

    client = genai.Client(api_key=api_key)

    try:
        response = run_with_retry(
            lambda: client.models.generate_content(
                model=model,
                contents=full_prompt,
            )
        )
    finally:
        client.close()

    research_text = response.text or ""

    if not research_text.strip():
        raise RuntimeError("Gemini returned an empty research response.")

    return {
        "research": research_text,
        "model": model,
        "source_content_length": len(source_content),
    }
