import re


MIN_ARTICLE_WORDS = 500
MAX_ARTICLE_WORDS = 4000
MIN_HEADINGS = 3


def check_article(article: str, primary_keyword: str) -> dict:
    """Run basic editorial, structure, and SEO checks."""

    errors = []
    warnings = []

    if not isinstance(article, str) or not article.strip():
        return {
            "passed": False,
            "errors": ["Article content is empty."],
            "warnings": [],
            "word_count": 0,
        }

    if not isinstance(primary_keyword, str) or not primary_keyword.strip():
        return {
            "passed": False,
            "errors": ["A primary keyword is required."],
            "warnings": [],
            "word_count": len(article.split()),
        }

    text = article.strip()
    words = text.split()
    word_count = len(words)

    if word_count < MIN_ARTICLE_WORDS:
        errors.append(
            f"Article is too short: {word_count} words. "
            f"Minimum is {MIN_ARTICLE_WORDS}."
        )

    if word_count > MAX_ARTICLE_WORDS:
        errors.append(
            f"Article is too long: {word_count} words. "
            f"Maximum is {MAX_ARTICLE_WORDS}."
        )

    headings = re.findall(r"^#{2,3}\s+.+$", text, flags=re.MULTILINE)

    if len(headings) < MIN_HEADINGS:
        errors.append(
            f"Article needs at least {MIN_HEADINGS} section headings."
        )

    if not re.search(r"^#\s+.+$", text, flags=re.MULTILINE):
        errors.append("Article must have one main title.")

    keyword_count = len(
        re.findall(
            re.escape(primary_keyword.strip()),
            text,
            flags=re.IGNORECASE,
        )
    )

    if keyword_count == 0:
        errors.append("The primary keyword is missing from the article.")

    keyword_density = keyword_count / max(word_count, 1)

    if keyword_density > 0.03:
        warnings.append(
            "The primary keyword may be repeated too often."
        )

    paragraphs = [
        paragraph.strip()
        for paragraph in re.split(r"\n\s*\n", text)
        if paragraph.strip()
    ]

    long_paragraphs = [
        paragraph
        for paragraph in paragraphs
        if len(paragraph.split()) > 180
    ]

    if long_paragraphs:
        warnings.append(
            "Some paragraphs are very long. Consider improving readability."
        )

    if "lorem ipsum" in text.lower():
        errors.append("Placeholder text was detected.")

    if re.search(r"\b(TODO|INSERT TEXT HERE|PLACEHOLDER)\b", text, re.IGNORECASE):
        errors.append("Unfinished placeholder text was detected.")

    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "word_count": word_count,
        "heading_count": len(headings),
        "keyword_count": keyword_count,
        "keyword_density": round(keyword_density, 4),
    }
