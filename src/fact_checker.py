import re

from .research_pipeline import valid_https_url, valid_timestamp


MIN_RESEARCH_LENGTH = 100
MAX_RESEARCH_LENGTH = 30000
MAX_ARTICLE_LENGTH = 100000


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
    model = research_record.get("model")
    source_content = research_record.get("source_content")

    if not isinstance(research, str) or not research.strip():
        errors.append("Research content is missing.")
    else:
        if len(research) > MAX_RESEARCH_LENGTH:
            errors.append("Research content exceeds the allowed size.")
        elif len(research) < MIN_RESEARCH_LENGTH:
            warnings.append("Research content is unusually short.")

    if (
        not isinstance(source_content, str)
        or not source_content.strip()
        or len(source_content) > MAX_RESEARCH_LENGTH
        or research_record.get("source_content_length") != len(source_content)
    ):
        errors.append("Original official source evidence is missing or invalid.")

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

    if not isinstance(model, str) or not model.strip():
        warnings.append("Research model information is missing.")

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

    # Ignore numbers that are only Markdown structure (for example,
    # "1. First step" or "## 2. Pricing"). Keep numbers in the actual
    # sentence/list content so unsupported prices, percentages, dates,
    # limits, and quantities remain subject to evidence checks.
    article_numbers = set()
    for match in re.finditer(number_pattern, article):
        line_start = article.rfind("\\n", 0, match.start()) + 1
        line_prefix = article[line_start:match.start()]
        line = article[line_start:article.find("\\n", match.start()) if "\\n" in article[match.start():] else len(article)]

        is_numbered_list_marker = bool(
            re.match(r"^\\s*\\d+[.)]\\s+$", line_prefix)
        )
        is_numbered_heading_marker = bool(
            re.match(r"^\\s*#{1,6}\\s+\\d+[.)]?\\s+$", line_prefix)
        )

        if is_numbered_list_marker or is_numbered_heading_marker:
            continue

        article_numbers.add(match.group(0))

    research_numbers = set(re.findall(number_pattern, research))

    return sorted(article_numbers - research_numbers)


def find_missing_evidence_sections(research: str) -> list:
    """Check whether the research contains its expected evidence sections."""

    if not isinstance(research, str):
        raise ValueError("Research must be text.")

    required_sections = [
        "Source-Based Findings",
        "Pricing and Plans",
        "Features and Limitations",
        "Missing Information",
        "Conflicting Information",
        "General Observations",
    ]

    missing = []

    for section in required_sections:
        pattern = (
            r"^\s*#{1,6}\s*"
            + re.escape(section)
            + r"\s*$"
        )

        if not re.search(
            pattern,
            research,
            flags=re.IGNORECASE | re.MULTILINE,
        ):
            missing.append(section)

    return missing


def find_unsupported_claim_phrases(
    article: str,
    research: str,
) -> list:
    """Flag selected factual claim phrases absent from the research.

    This is a conservative text screening check. It does not establish
    that a claim is true or false.
    """

    if not isinstance(article, str) or not isinstance(research, str):
        raise ValueError("Article and research must be text.")

    claim_patterns = [
        r"\bguarantees?\b",
        r"\bfree\s+(?:plan|trial|forever)\b",
        r"\bunlimited\b",
        r"\bno\s+(?:limits|restrictions|fees)\b",
        r"\bSOC\s*2\b",
        r"\bGDPR\b",
        r"\bHIPAA\b",
        r"\bSSO\b",
        r"\bSAML\b",
        r"\bAPI\s+access\b",
        r"\b24\s*/\s*7\b",
        r"\bround[- ]the[- ]clock\b",
    ]

    article_claims = set()
    research_lower = research.casefold()

    for pattern in claim_patterns:
        for match in re.finditer(
            pattern,
            article,
            flags=re.IGNORECASE,
        ):
            phrase = match.group(0)

            if phrase.casefold() not in research_lower:
                article_claims.add(phrase)

    return sorted(article_claims, key=str.casefold)


def check_article_against_research(
    article: str,
    research_record: dict,
) -> dict:
    """Run basic evidence and consistency checks against supplied research."""

    source_check = verify_research_record(research_record)

    if not isinstance(article, str) or not article.strip():
        return {
            "passed": False,
            "errors": ["Article content is empty."],
            "warnings": source_check["warnings"],
            "unsupported_numbers": [],
            "unsupported_claim_phrases": [],
            "missing_evidence_sections": [],
        }

    if len(article) > MAX_ARTICLE_LENGTH:
        return {
            "passed": False,
            "errors": ["Article content exceeds the allowed size."],
            "warnings": source_check["warnings"],
            "unsupported_numbers": [],
            "unsupported_claim_phrases": [],
            "missing_evidence_sections": [],
        }

    if not source_check["passed"]:
        return {
            "passed": False,
            "errors": source_check["errors"],
            "warnings": source_check["warnings"],
            "unsupported_numbers": [],
            "unsupported_claim_phrases": [],
            "missing_evidence_sections": [],
        }

    # Screen factual claims against the fetched official page, not only
    # the AI-generated summary of that page. Validate the required
    # research structure against Gemini's structured research output.
    source_content = research_record["source_content"]
    research_summary = research_record["research"]

    unsupported_numbers = find_unsupported_numeric_claims(
        article,
        source_content,
    )

    unsupported_claim_phrases = find_unsupported_claim_phrases(
        article,
        source_content,
    )

    missing_evidence_sections = find_missing_evidence_sections(
        research_summary,
    )

    errors = []
    warnings = list(source_check["warnings"])

    if unsupported_numbers:
        errors.append(
            "Unverified numbers require review: "
            + ", ".join(unsupported_numbers)
        )

    if unsupported_claim_phrases:
        errors.append(
            "Potentially unsupported factual claims require review: "
            + ", ".join(unsupported_claim_phrases)
        )

    if missing_evidence_sections:
        errors.append(
            "Research is missing required evidence sections: "
            + ", ".join(missing_evidence_sections)
        )

    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "unsupported_numbers": unsupported_numbers,
        "unsupported_claim_phrases": unsupported_claim_phrases,
        "missing_evidence_sections": missing_evidence_sections,
    }





