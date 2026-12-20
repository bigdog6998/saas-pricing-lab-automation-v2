import re

from .fact_checker import check_article_against_research
from .pipeline_contract import MIN_ARTICLE_WORDS, count_article_words, required_section_headings


MIN_HEADINGS = 1
MAX_KEYWORD_DENSITY = 0.03
MAX_PARAGRAPH_WORDS = 180


def _normalize_heading(heading: str) -> str:
    """Normalize a heading for duplicate detection."""

    heading = re.sub(r"^#{2,3}\s+", "", heading)
    heading = re.sub(r"\s+", " ", heading)
    return heading.strip().casefold()


def _mask_non_prose_for_placeholder_scan(text: str) -> str:
    """Ignore code samples and comments when checking for unfinished placeholders."""
    text = re.sub(r"(?is)```.*?```|~~~.*?~~~", " ", text)
    text = re.sub(r"`[^`\\n]*`", " ", text)
    text = re.sub(r"(?is)<(pre|code)\\b[^>]*>.*?</\\1\\s*>", " ", text)
    text = re.sub(r"(?is)<!--.*?-->", " ", text)
    return text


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
            "word_count": count_article_words(article),
        }

    text = article.strip()
    word_count = count_article_words(text)

    headings = re.findall(
        r"^#{2,3}\s+.+$",
        text,
        flags=re.MULTILINE,
    )

    if word_count < MIN_ARTICLE_WORDS:
        errors.append(f"Article must contain at least {MIN_ARTICLE_WORDS} words.")


    required_headings = required_section_headings(word_count)
    if len(headings) < required_headings:
        errors.append(
            f"Article has {len(headings)} section headings; {required_headings} are required for {word_count} words."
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
        if count_article_words(paragraph) > MAX_PARAGRAPH_WORDS
    ]

    if long_paragraphs:
        warnings.append(
            "Some paragraphs are very long. Consider improving readability."
        )

    placeholder_text = _mask_non_prose_for_placeholder_scan(text)
    if "lorem ipsum" in placeholder_text.lower():
        errors.append("Placeholder text was detected.")

    if re.search(
        r"\b(TODO|INSERT TEXT HERE|PLACEHOLDER)\b",
        placeholder_text,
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



def find_duplicate_articles(article: str, existing_articles: list) -> list:
    """Find exact or near-duplicate articles using word-shingle similarity."""
    if not isinstance(article, str):
        raise ValueError("Article must be text.")
    try:
        existing_iterator = iter(existing_articles)
    except TypeError as error:
        raise ValueError("Existing articles must be iterable.") from error

    def shingles(value):
        words = re.findall(r"[a-z0-9]+", value.casefold())
        if len(words) < 8:
            return {tuple(words)} if words else set()
        return {
            tuple(words[index:index + 8])
            for index in range(len(words) - 7)
        }

    current = shingles(article)
    if not current:
        return []

    duplicates = []
    for record in existing_iterator:
        if not isinstance(record, dict):
            continue
        topic_id = record.get("topic_id")
        saved_article = record.get("article")
        if (
            not isinstance(topic_id, str)
            or not topic_id.strip()
            or not isinstance(saved_article, str)
            or not saved_article.strip()
        ):
            continue
        saved = shingles(saved_article)
        if not saved:
            continue
        similarity = len(current & saved) / len(current | saved)
        if similarity >= 0.90:
            duplicates.append(topic_id)

    return sorted(set(duplicates))

def check_article_for_publication(
    article: str,
    primary_keyword: str,
    research_record: dict,
    existing_articles: list = None,
) -> dict:
    """Require editorial and source-grounding checks to pass."""

    quality_result = check_article(article, primary_keyword)
    duplicate_article_ids = find_duplicate_articles(
        article,
        existing_articles or [],
    )

    if duplicate_article_ids:
        quality_result["errors"].append(
            "Article is too similar to existing content: "
            + ", ".join(duplicate_article_ids)
        )
        quality_result["passed"] = False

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
        # Older or test-double fact-checker results may omit optional context.
        "unsupported_number_contexts": fact_result.get(
            "unsupported_number_contexts", []
        ),
        "unsupported_claim_contexts": fact_result.get(
            "unsupported_claim_contexts", []
        ),
        "missing_evidence_sections": missing_evidence_sections,
        "duplicate_article_ids": duplicate_article_ids,
    }
