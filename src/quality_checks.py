import re

from .fact_checker import check_article_against_research


MIN_ARTICLE_WORDS = 500
MAX_ARTICLE_WORDS = 4000
MIN_HEADINGS = 3
MAX_KEYWORD_DENSITY = 0.03
MAX_PARAGRAPH_WORDS = 180


def _normalize_heading(heading: str) -> str:
    """Normalize a heading for duplicate detection."""

    heading = re.sub(r"^#{2,3}\s+", "", heading)
    heading = re.sub(r"\s+", " ", heading)
    return heading.strip().casefold()


def check_article(article: str, primary_keyword: str) -> dict:
    """Run editorial, structure, readability, and SEO checks."""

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

    headings = re.findall(
        r"^#{2,3}\s+.+$",
        text,
        flags=re.MULTILINE,
    )

    if len(headings) < MIN_HEADINGS:
        errors.append(
            f"Article needs at least {MIN_HEADINGS} section headings."
        )

    main_titles = re.findall(
        r"^#\s+.+$",
        text,
        flags=re.MULTILINE,
    )

    if len(main_titles) == 0:
        errors.append("Article must have one main title.")
    elif len(main_titles) > 1:
        errors.append("Article must not contain multiple main titles.")

    normalized_headings = [
        _normalize_heading(heading)
        for heading in headings
    ]

    if len(normalized_headings) != len(set(normalized_headings)):
        errors.append("Duplicate section headings were detected.")

    keyword_pattern = (
        r"(?<![\w-])"
        + re.escape(primary_keyword.strip())
        + r"(?![\w-])"
    )

    keyword_count = len(
        re.findall(
            keyword_pattern,
            text,
            flags=re.IGNORECASE,
        )
    )

    if keyword_count == 0:
        errors.append("The primary keyword is missing from the article.")

    keyword_density = keyword_count / max(word_count, 1)

    if keyword_density > MAX_KEYWORD_DENSITY:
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
        if len(paragraph.split()) > MAX_PARAGRAPH_WORDS
    ]

    if long_paragraphs:
        warnings.append(
            "Some paragraphs are very long. Consider improving readability."
        )

    if "lorem ipsum" in text.lower():
        errors.append("Placeholder text was detected.")

    if re.search(
        r"\b(TODO|INSERT TEXT HERE|PLACEHOLDER)\b",
        text,
        re.IGNORECASE,
    ):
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


def check_article_for_publication(
    article: str,
    primary_keyword: str,
    research_record: dict,
) -> dict:
    """Require editorial and source-grounding checks to pass."""

    quality_result = check_article(article, primary_keyword)

    fact_result = check_article_against_research(
        article,
        research_record,
    )

    errors = list(quality_result["errors"])
    warnings = list(quality_result["warnings"])

    warnings.extend(fact_result["warnings"])

    if not fact_result["passed"]:
        errors.extend(fact_result["errors"])

    unsupported_numbers = fact_result["unsupported_numbers"]
    unsupported_claim_phrases = fact_result[
        "unsupported_claim_phrases"
    ]
    missing_evidence_sections = fact_result[
        "missing_evidence_sections"
    ]

    return {
        "passed": (
            quality_result["passed"]
            and fact_result["passed"]
        ),
        "errors": errors,
        "warnings": warnings,
        "word_count": quality_result["word_count"],
        "unsupported_numbers": unsupported_numbers,
        "unsupported_claim_phrases": unsupported_claim_phrases,
        "missing_evidence_sections": missing_evidence_sections,
    }


