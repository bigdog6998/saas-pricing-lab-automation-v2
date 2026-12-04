import os

from google import genai

from .gemini_retry import run_with_retry


MAX_RESEARCH_LENGTH = 30000
MAX_ARTICLE_LENGTH = 30000


def write_article(
    title: str,
    research_record: dict,
    primary_keyword: str,
    word_target: int = 1800,
) -> dict:
    """Draft an original article using supplied official-source research."""

    if not isinstance(title, str) or not title.strip():
        raise ValueError("A valid article title is required.")

    if not isinstance(primary_keyword, str) or not primary_keyword.strip():
        raise ValueError("A primary keyword is required.")

    if not isinstance(research_record, dict):
        raise ValueError("A valid research record is required.")

    research_text = research_record.get("research")
    source_url = research_record.get("source_url")

    if not isinstance(research_text, str) or not research_text.strip():
        raise ValueError("Verified research content is required.")

    if len(research_text) > MAX_RESEARCH_LENGTH:
        raise ValueError("Research content exceeds the allowed size.")

    if not isinstance(source_url, str) or not source_url.startswith("https://"):
        raise ValueError("A verified HTTPS source URL is required.")

    if not isinstance(word_target, int) or not 500 <= word_target <= 3000:
        raise ValueError("Word target must be between 500 and 3000.")

    api_key = os.getenv("GEMINI_API_KEY")

    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured.")

    model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

    prompt = f"""
You are an experienced SaaS researcher and editorial writer.

Write an original, genuinely useful article using only the research
provided below for factual claims about the product or company.

ARTICLE TITLE:
{title}

PRIMARY KEYWORD:
{primary_keyword}

TARGET LENGTH:
Approximately {word_target} words. Do not add filler to reach the target.

RESEARCH:
{research_text}

OFFICIAL SOURCE:
{source_url}

STRICT FACTUAL RULES:
- Do not invent prices, plans, features, limits, discounts, or billing terms.
- Do not present assumptions as facts.
- Do not invent customer quotes, statistics, testimonials, or case studies.
- If information is missing from the research, clearly say it was not
  stated in the supplied source.
- Preserve currencies, billing periods, conditions, and limitations exactly.
- Do not claim that information is current beyond the source's checked date.
- Do not invent additional sources or citations.
- Clearly distinguish factual information from general explanations.

EDITORIAL REQUIREMENTS:
- Write naturally for people evaluating SaaS software.
- Make the article original, specific, and practical.
- Avoid keyword stuffing and repetitive paragraphs.
- Use a clear introduction and descriptive Markdown headings.
- Explain important differences and trade-offs where the research supports them.
- Include a useful conclusion.
- Include a short FAQ only when the research supports the answers.
- Do not make unsupported claims about which product is best.

OUTPUT:
Return the complete article in Markdown.
Do not include commentary about these instructions.
"""

    client = genai.Client(api_key=api_key)

    try:
        response = run_with_retry(
            lambda: client.models.generate_content(
                model=model,
                contents=prompt,
            )
        )
    finally:
        client.close()

    article = getattr(response, "text", None)

    if not isinstance(article, str) or not article.strip():
        raise RuntimeError("Gemini returned an empty article.")

    article = article.strip()

    if len(article) > MAX_ARTICLE_LENGTH:
        raise ValueError("The generated article exceeds the allowed size.")

    return {
        "title": title.strip(),
        "primary_keyword": primary_keyword.strip(),
        "article": article,
        "model": model,
        "source_url": source_url,
        "word_count": len(article.split()),
    }
