import os
from google import genai


def research(prompt: str) -> dict:
    """Research a topic using Gemini and Google Search citations."""

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured.")

    model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

    client = genai.Client(api_key=api_key)

    interaction = client.interactions.create(
        model=model,
        input=prompt,
        tools=[{"type": "google_search"}],
    )

    research_text = interaction.output_text or ""
    if not research_text.strip():
        raise RuntimeError("Gemini returned an empty research response.")

    citations = []

    for step in interaction.steps or []:
        if step.type == "model_output":
            for block in step.content or []:
                if block.type == "text":
                    for annotation in block.annotations or []:
                        if annotation.type == "url_citation":
                            citations.append({
                                "title": annotation.title,
                                "url": annotation.url,
                            })

    return {
        "research": research_text,
        "citations": citations,
    }
