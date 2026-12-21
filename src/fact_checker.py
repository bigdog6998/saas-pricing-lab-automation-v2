import re

from .research_pipeline import valid_https_url, valid_timestamp


MIN_RESEARCH_LENGTH = 100
MAX_RESEARCH_LENGTH = 100000
MAX_SOURCE_CONTENT_LENGTH = 100000
MAX_ARTICLE_LENGTH = 100000


def verify_research_record(research_record: dict) -> dict:
    """Check that research is linked to a valid official HTTPS source."""
    errors = []
    warnings = []

    if not isinstance(research_record, dict):
        return {"passed": False, "errors": ["Research record must be a dictionary."], "warnings": []}

    research = research_record.get("research")
    source_url = research_record.get("source_url")
    checked_at = research_record.get("checked_at")
    model = research_record.get("model")
    source_content = research_record.get("source_content")

    if not isinstance(research, str) or not research.strip():
        errors.append("Research content is missing.")
    elif len(research) > MAX_RESEARCH_LENGTH:
        errors.append("Research content exceeds the allowed size.")
    elif len(research) < MIN_RESEARCH_LENGTH:
        warnings.append("Research content is unusually short.")

    if (
        not isinstance(source_content, str)
        or not source_content.strip()
        or len(source_content) > MAX_SOURCE_CONTENT_LENGTH
        or not isinstance(research_record.get("source_content_length"), int)
        or isinstance(research_record.get("source_content_length"), bool)
        or research_record.get("source_content_length") != len(source_content)
    ):
        errors.append("Original official source evidence is missing or invalid.")

    if not isinstance(source_url, str) or not source_url.strip():
        errors.append("Source URL is missing.")
    elif not valid_https_url(source_url):
        errors.append("Source URL must be a valid HTTPS address.")

    if isinstance(checked_at, str) and not checked_at.strip():
        warnings.append("Source verification date is missing.")
    elif not isinstance(checked_at, str) or not valid_timestamp(checked_at):
        errors.append("Source verification date is invalid.")
        warnings.append("Source verification date could not be validated.")

    if not isinstance(model, str) or not model.strip():
        warnings.append("Research model information is missing.")

    return {"passed": len(errors) == 0, "errors": errors, "warnings": warnings}


def find_unsupported_numeric_claims(
    article: str,
    research: str,
    trusted_verification_dates: list = None,
) -> list:
    """Screen article numbers against source evidence and verified metadata.

    Only an exact date on an explicitly labeled Verification Date line may
    be exempted, and only when that date is independently present in the
    research record's verification metadata. Other dates and numbers remain
    subject to the normal evidence check.
    """
    if not isinstance(article, str) or not isinstance(research, str):
        raise ValueError("Article and research must be text.")

    if trusted_verification_dates is None:
        trusted_verification_dates = []
    if not isinstance(trusted_verification_dates, (list, tuple, set)):
        raise ValueError("Trusted verification dates must be a collection.")

    trusted_dates = {
        value[:10]
        for value in trusted_verification_dates
        if isinstance(value, str)
        and re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:T.*)?", value.strip())
    }

    number_pattern = r"\b\d+(?:[.,]\d+)?%?(?!\w)"
    prose_lines = []

    for line in article.splitlines():
        if re.match(r"^\s{0,3}#{1,6}\s+", line):
            continue

        # Exempt only a whole, explicitly labeled metadata line whose exact
        # date matches the research record. Numeric claims remain screened.
        date_match = re.fullmatch(
            r"\s*(?:[-*+]\s*)?(?:\*\*)?Verification Date:"
            r"(?:\*\*)?\s*(?:\*\*)?(\d{4}-\d{2}-\d{2})"
            r"(?:\*\*)?\s*",
            line,
            flags=re.IGNORECASE,
        )
        if date_match and date_match.group(1) in trusted_dates:
            continue

        line = re.sub(r"^\s*\d+[.)]\s+", "", line)
        prose_lines.append(line)

    article_prose = "\n".join(prose_lines)
    article_prose = re.sub(r"https?://\S+", " ", article_prose)
    article_numbers = set(re.findall(number_pattern, article_prose))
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
        pattern = r"^\s*#{1,6}\s*" + re.escape(section) + r"\s*$"
        if not re.search(pattern, research, flags=re.IGNORECASE | re.MULTILINE):
            missing.append(section)
    return missing


def find_unsupported_claim_phrases(article: str, research: str) -> list:
    """Flag selected factual claim phrases absent from the research."""
    if not isinstance(article, str) or not isinstance(research, str):
        raise ValueError("Article and research must be text.")

    claim_patterns = [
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
    advice_opening = re.compile(
        r"^(?:(?:before|prior to)\s+(?:signing|buying|choosing|selecting|committing),?\s*)?"
        r"(?:review|compare|consider|check|ask|verify|assess|evaluate|examine|read|"
        r"discuss|document|negotiate|prioritize|avoid|choose|select|look for|"
        r"pay attention to)\b|"
        r"^you should\s+(?:review|compare|consider|check|ask|verify|assess|evaluate)\b",
        re.IGNORECASE,
    )
    asserted_fact = re.compile(
        r"\b(?:vendor|provider|company|plan|service|product)\b"
        r"(?:\s+(?:currently|also|only|actually|officially|publicly|always|never|now|still))*"
        r"\s+\b(?:costs?|charges?|includes?|offers?|provides?|"
        r"supports?|allows?|requires?|guarantees?|is|are|has|have)\b",
        re.IGNORECASE,
    )
    # The word "guarantee" can be a subject of editorial advice ("review
    # price-lock guarantees") rather than a claim that a vendor makes one.
    # Flag it only in a sentence that asserts a vendor/product promise.
    guarantee_assertions = re.compile(
        r"\b(?:vendor|provider|company|plan|service|product|contract|agreement)\b"
        r"(?:\s+(?:currently|also|only|actually|officially|publicly|always|never|now|still))*"
        r"\s+\b(guarantees?)\b|"
        r"\b(?:is|are|was|were|will be)\s+(guaranteed)\b|"
        r"\b(guaranteed)\s+(?:results?|uptime|availability|refund|price|security|performance|savings)\b",
        re.IGNORECASE,
    )
    for line in article.splitlines():
        # A clear instruction to the reader is editorial guidance, unless it
        # also asserts a vendor/product predicate that needs direct evidence.
        is_advice = bool(advice_opening.search(line.strip()))
        if is_advice and not asserted_fact.search(line):
            continue
        for match in guarantee_assertions.finditer(line):
            phrase = next((group for group in match.groups() if group), match.group(0))
            if phrase.casefold() not in research_lower:
                article_claims.add(phrase)
        for pattern in claim_patterns:
            for match in re.finditer(pattern, line, flags=re.IGNORECASE):
                phrase = match.group(0)
                if phrase.casefold() not in research_lower:
                    article_claims.add(phrase)
    return sorted(article_claims, key=str.casefold)



def _claim_contexts(article: str, claims: list, *, case_insensitive: bool = False) -> list:
    """Return short, line-numbered excerpts for flagged claims only."""
    contexts = []
    seen = set()
    flags = re.IGNORECASE if case_insensitive else 0
    patterns = [re.compile(re.escape(str(claim)), flags) for claim in claims]
    for line_number, original_line in enumerate(article.splitlines(), start=1):
        if re.match(r"^\s{0,3}#{1,6}\s+", original_line):
            continue
        line = re.sub(r"^\s*\d+[.)]\s+", "", original_line)
        line = re.sub(r"https?://\S+", "[URL omitted]", line)
        for pattern in patterns:
            match = pattern.search(line)
            if not match:
                continue
            excerpt = "".join(ch for ch in line if ch.isprintable()).strip()
            if len(excerpt) > 180:
                start = max(0, match.start() - 65)
                excerpt = ("…" if start else "") + excerpt[start:match.end() + 90]
                excerpt = excerpt[:180] + ("…" if len(line) > start + 180 else "")
            item = f"line {line_number}: {excerpt}"
            if item not in seen:
                contexts.append(item)
                seen.add(item)
            break
        if len(contexts) >= 10:
            break
    return contexts

def check_article_against_research(article: str, research_record: dict) -> dict:
    """Run basic evidence and consistency checks against supplied research."""
    source_check = verify_research_record(research_record)

    if not isinstance(article, str) or not article.strip():
        return {
            "passed": False,
            "errors": ["Article content is empty."],
            "warnings": source_check["warnings"],
            "unsupported_numbers": [],
            "unsupported_claim_phrases": [],
            "unsupported_number_contexts": [],
            "unsupported_claim_contexts": [],
            "missing_evidence_sections": [],
        }

    if len(article) > MAX_ARTICLE_LENGTH:
        return {
            "passed": False,
            "errors": ["Article content exceeds the allowed size."],
            "warnings": source_check["warnings"],
            "unsupported_numbers": [],
            "unsupported_claim_phrases": [],
            "unsupported_number_contexts": [],
            "unsupported_claim_contexts": [],
            "missing_evidence_sections": [],
        }

    if not source_check["passed"]:
        return {
            "passed": False,
            "errors": source_check["errors"],
            "warnings": source_check["warnings"],
            "unsupported_numbers": [],
            "unsupported_claim_phrases": [],
            "unsupported_number_contexts": [],
            "unsupported_claim_contexts": [],
            "missing_evidence_sections": [],
        }

    source_content = research_record["source_content"]
    research_summary = research_record["research"]
    trusted_verification_dates = [research_record.get("checked_at")]
    source_records = research_record.get("sources", [])
    if isinstance(source_records, list):
        trusted_verification_dates.extend(
            item.get("checked_at")
            for item in source_records
            if isinstance(item, dict)
        )
    unsupported_numbers = find_unsupported_numeric_claims(
        article,
        source_content,
        trusted_verification_dates=trusted_verification_dates,
    )
    unsupported_claim_phrases = find_unsupported_claim_phrases(article, source_content)
    missing_evidence_sections = find_missing_evidence_sections(research_summary)
    unsupported_number_contexts = _claim_contexts(article, unsupported_numbers)
    unsupported_claim_contexts = _claim_contexts(
        article, unsupported_claim_phrases, case_insensitive=True
    )

    errors = []
    warnings = list(source_check["warnings"])
    if unsupported_numbers:
        errors.append("Unverified numbers require review: " + ", ".join(unsupported_numbers))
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
        "unsupported_number_contexts": unsupported_number_contexts,
        "unsupported_claim_contexts": unsupported_claim_contexts,
        "missing_evidence_sections": missing_evidence_sections,
    }
