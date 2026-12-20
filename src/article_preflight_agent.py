"""Deterministic pre-review agent for article drafts.

This agent runs before the independent evidence auditor. It highlights likely
reader advice versus factual product claims, checks the configured editorial
length window, and supplies bounded context to the auditor. It never certifies
claims or overrides evidence requirements.
"""
import re

from .pipeline_contract import (MIN_ARTICLE_WORDS, MAX_ARTICLE_WORDS, count_article_words, required_section_headings)
MAX_CANDIDATES = 25
MAX_SENTENCE_CHARS = 240
MAX_ARTICLE_SENTENCE_CHARS = 1500

_ADVICE_START = re.compile(
    r"^(?:(?:before|prior to)\s+(?:signing|buying|choosing|selecting|committing),?\s*)?"
    r"(?:review|compare|consider|check|ask|verify|assess|evaluate|examine|read|"
    r"discuss|document|negotiate|prioritize|avoid|choose|select|look for|"
    r"pay attention to)\b|^you should\s+(?:review|compare|consider|check|ask|verify|assess|evaluate)\b",
    re.IGNORECASE,
)
_PRODUCT_SUBJECT = re.compile(
    r"\b(?:vendor|provider|company|plan|service|product|platform|software)\b",
    re.IGNORECASE,
)
_FACT_PREDICATE = re.compile(
    r"\b(?:costs?|charges?|includes?|offers?|provides?|supports?|allows?|requires?|"
    r"guarantees?|integrates?|is|are|has|have|starts at|is available)\b",
    re.IGNORECASE,
)


def _sentences(article):
    prose = []
    in_code = False
    for line in article.splitlines():
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code or re.match(r"^\s{0,3}#{1,6}\s+", line):
            continue
        line = re.sub(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)", "", line).strip()
        if not line:
            continue
        prose.extend(
            part.strip()
            for part in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9“\"'])", line)
            if part.strip() and re.search(r"[A-Za-z0-9]", part)
        )
    return prose


def analyze_article_draft(article, minimum_words=MIN_ARTICLE_WORDS,
                          maximum_words=MAX_ARTICLE_WORDS):
    """Return a bounded preflight report; never approves factual claims."""
    if not isinstance(article, str) or not article.strip():
        raise ValueError("Pre-review agent requires non-empty article text.")
    if maximum_words is None:
        maximum_words = MAX_ARTICLE_WORDS
    if (
        not isinstance(maximum_words, int)
        or isinstance(maximum_words, bool)
        or maximum_words < 1
        or maximum_words > MAX_ARTICLE_WORDS
        or not isinstance(minimum_words, int)
        or isinstance(minimum_words, bool)
        or minimum_words < 1
        or minimum_words > maximum_words
    ):
        raise ValueError("Pre-review word-count limits cannot exceed the hard 1,200-word maximum.")

    word_count = count_article_words(article)
    sentences = _sentences(article)
    advice, mixed, factual = [], [], []
    for sentence in sentences:
        is_advice = bool(_ADVICE_START.search(sentence))
        has_product_subject = bool(_PRODUCT_SUBJECT.search(sentence))
        has_fact_predicate = bool(_FACT_PREDICATE.search(sentence))
        candidate = sentence[:MAX_SENTENCE_CHARS]
        if is_advice and has_product_subject and has_fact_predicate:
            mixed.append(candidate)
        elif is_advice:
            advice.append(candidate)
        elif has_product_subject and has_fact_predicate:
            factual.append(candidate)

    heading_count = len(re.findall(r"(?m)^#{2,3}\s+.+$", article))
    required_headings = required_section_headings(word_count)
    errors = []
    if word_count < minimum_words:
        errors.append(f"Article has {word_count} words; the minimum is {minimum_words}.")
    if maximum_words is not None and word_count > maximum_words:
        errors.append(f"Article exceeds the hard maximum of {maximum_words} words.")
    if heading_count < required_headings:
        errors.append(
            f"Article has {heading_count} section headings; {required_headings} are required for {word_count} words."
        )
    warnings = []
    if mixed:
        warnings.append(
            "Some advice sentences also contain product/vendor claim language; the evidence auditor must verify the factual portion."
        )
    if not sentences:
        errors.append("No auditable article prose was found.")
    if any(len(re.sub(r"https?://\\S+", "", sentence, flags=re.IGNORECASE)) > MAX_ARTICLE_SENTENCE_CHARS for sentence in sentences):
        errors.append(
            f"An article sentence exceeds the {MAX_ARTICLE_SENTENCE_CHARS}-character readability and audit limit."
        )

    return {
        "agent": "article_preflight",
        "status": "pass" if not errors else "blocked",
        "word_count": word_count,
        "heading_count": heading_count,
        "required_headings": required_headings,
        "minimum_words": minimum_words,
        "maximum_words": maximum_words,
        "sentence_count": len(sentences),
        "reader_advice_candidates": advice[:MAX_CANDIDATES],
        "mixed_advice_and_fact_candidates": mixed[:MAX_CANDIDATES],
        "factual_claim_candidates": factual[:MAX_CANDIDATES],
        "candidate_counts": {
            "reader_advice": len(advice),
            "mixed_advice_and_fact": len(mixed),
            "factual_claims": len(factual),
        },
        "errors": errors,
        "warnings": warnings,
        "limitations": [
            "This deterministic pre-review is a triage aid, not proof of factual accuracy.",
            "Every factual or product-specific claim still requires independent source evidence.",
        ],
    }
