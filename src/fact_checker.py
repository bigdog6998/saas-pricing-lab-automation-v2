import re

from .research_pipeline import valid_https_url, valid_timestamp


def verify_research_record(research_record: dict) -> dict:
    """Check that research is linked to a valid official HTTPS source."""

    errors = []
    warnings = []

    if not isinstance(research_record, dict):
        return {
            "passed": False,
            "errors": ["Research record must be a dictionary."],
            "warnings": [],
        }

    research = research_record.get("research")
    source_url = research_record.get("source_url")
    checked_at = research_record.get("checked_at")

    if not isinstance(research, str) or not research.strip():
        errors.append("Research content is missing.")
    elif len(research) < 100:
        warnings.append("Research content is unusually short.")

    if not isinstance(source_url, str) or not source_url.strip():
        errors.append("Source URL is missing.")
    elif not valid_https_url(source_url):
        errors.append("Source URL must be a valid HTTPS address.")

    if isinstance(checked_at, str) and not checked_at.strip():
        warnings.append("Source verification date is missing.")
    elif not isinstance(checked_at, str):
        errors.append("Source verification date is invalid.")
        warnings.append("Source verification date could not be validated.")
    elif not valid_timestamp(checked_at):
        errors.append("Source verification date is invalid.")
        warnings.append("Source verification date could not be validated.")

    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
    }


def find_unsupported_numeric_claims(
    article: str,
    research: str,
) -> list:
    """Find article numbers absent from supplied research.

    This is a basic screening check, not proof of factual accuracy.
    """

    if not isinstance(article, str) or not isinstance(research, str):
        raise ValueError("Article and research must be text.")

    number_pattern = r"\b\d+(?:[.,]\d+)?%?(?!\w)"

    article_numbers = set(
        re.findall(number_pattern, article)
    )

    research_numbers = set(
        re.findall(number_pattern, research)
    )

    return sorted(article_numbers - research_numbers)


def check_article_against_research(
    article: str,
    research_record: dict,
) -> dict:
    """Run basic checks against the supplied research record."""

    source_check = verify_research_record(research_record)

    if not isinstance(article, str) or not article.strip():
        return {
            "passed": False,
            "errors": ["Article content is empty."],
            "warnings": source_check["warnings"],
            "unsupported_numbers": [],
        }

    if not source_check["passed"]:
        return {
            "passed": False,
            "errors": source_check["errors"],
            "warnings": source_check["warnings"],
            "unsupported_numbers": [],
        }

    unsupported_numbers = find_unsupported_numeric_claims(
        article,
        research_record["research"],
    )

    errors = []
    warnings = list(source_check["warnings"])

    if unsupported_numbers:
        errors.append(
            "Unverified numbers require review: "
            + ", ".join(unsupported_numbers)
        )

    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "unsupported_numbers": unsupported_numbers,
    }




