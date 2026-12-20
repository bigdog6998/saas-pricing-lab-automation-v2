
import re

import pytest

from src import quality_checks
from src.quality_checks import check_article


def make_valid_article():
    detailed_paragraph = (
        "Businesses should compare available features, pricing terms, "
        "support options, and integrations before choosing software "
        "for their teams. "
    ) * 10

    return f"""# Best CRM Software

## Introduction

This article explains how to evaluate CRM software and compare the
features that matter to a business.

{detailed_paragraph}

## Pricing Considerations

Compare the available plans, billing periods, and included features.
Check official pricing information before making a decision.

{detailed_paragraph}

## Important Features

Consider contact management, reporting, integrations, and automation.
Choose features that match the needs of your team.

{detailed_paragraph}

## Conclusion

Review the available information carefully before selecting a CRM.
The best choice depends on your requirements and budget.

{detailed_paragraph}
"""


def make_fact_result(
    passed=True,
    errors=None,
    warnings=None,
    unsupported_numbers=None,
    unsupported_claim_phrases=None,
    missing_evidence_sections=None,
):
    return {
        "passed": passed,
        "errors": errors or [],
        "warnings": warnings or [],
        "unsupported_numbers": unsupported_numbers or [],
        "unsupported_claim_phrases": unsupported_claim_phrases or [],
        "unsupported_number_contexts": [],
        "unsupported_claim_contexts": [],
        "missing_evidence_sections": missing_evidence_sections or [],
    }


def test_valid_article_passes():
    result = check_article(make_valid_article(), "CRM software")

    assert result["passed"] is True
    assert result["errors"] == []
    assert result["heading_count"] >= 3
    assert result["keyword_count"] > 0


def test_empty_article_fails():
    result = check_article("", "CRM software")

    assert result["passed"] is False
    assert "Article content is empty." in result["errors"]


def test_missing_keyword_fails():
    result = check_article(make_valid_article(), "accounting software")

    assert result["passed"] is False
    assert "The primary keyword is missing from the article." in result["errors"]


def test_missing_main_title_fails():
    article = make_valid_article().replace(
        "# Best CRM Software",
        "Best CRM Software",
    )

    result = check_article(article, "CRM software")

    assert result["passed"] is False
    assert "Article must have one main title." in result["errors"]


def test_multiple_main_titles_fail():
    article = make_valid_article() + "\n\n# Another Main Title\n"

    result = check_article(article, "CRM software")

    assert result["passed"] is False
    assert "Article must not contain multiple main titles." in result["errors"]


def test_too_few_headings_fails():
    article = """# CRM Software

This is a short article without enough section headings.
"""

    result = check_article(article, "CRM software")

    assert result["passed"] is False
    assert any("section headings" in error for error in result["errors"])


def test_duplicate_section_headings_fail():
    article = make_valid_article().replace(
        "## Pricing Considerations",
        "## Introduction",
    )

    result = check_article(article, "CRM software")

    assert result["passed"] is False
    assert "Duplicate section headings were detected." in result["errors"]


def test_duplicate_headings_are_case_insensitive():
    article = make_valid_article().replace(
        "## Pricing Considerations",
        "## introduction",
    )

    result = check_article(article, "CRM software")

    assert result["passed"] is False
    assert "Duplicate section headings were detected." in result["errors"]


def test_placeholder_text_fails():
    article = make_valid_article() + "\n\nTODO: Add more research."

    result = check_article(article, "CRM software")

    assert result["passed"] is False
    assert "Unfinished placeholder text was detected." in result["errors"]


def test_missing_keyword_argument_fails():
    result = check_article(make_valid_article(), "")

    assert result["passed"] is False
    assert "A primary keyword is required." in result["errors"]


def test_300_to_499_word_article_passes_with_one_section_heading():
    article = "# CRM Software\n\n## Introduction\n\n" + ("CRM software helps teams organize customer information and compare workflows. " * 30)

    result = check_article(article, "CRM software")

    assert result["passed"] is True
    assert 300 <= result["word_count"] < 500
    assert result["heading_count"] == 1
    assert result["errors"] == []


def test_article_above_1200_words_is_accepted_when_quality_rules_pass():
    article = (
        make_valid_article()
        + "\n\n## Additional Context\n\n"
        + ("Additional useful information about software. " * 500)
        + "\n\n## Buyer Considerations\n\nUseful details for buyers."
    )

    result = check_article(article, "CRM software")

    assert result["passed"] is True
    assert result["word_count"] > 1200
    assert result["errors"] == []


def test_excessive_keyword_repetition_creates_warning():
    article = make_valid_article() + (
        "\n\nCRM software " * 100
    )

    result = check_article(article, "CRM software")

    assert any(
        "repeated too often" in warning
        for warning in result["warnings"]
    )


def test_long_paragraph_creates_warning():
    article = make_valid_article() + (
        "\n\n" + ("Long paragraph content " * 200)
    )

    result = check_article(article, "CRM software")

    assert any(
        "very long" in warning
        for warning in result["warnings"]
    )


def test_keyword_must_match_complete_phrase():
    article = re.sub(
        r"CRM software",
        "CRM-software",
        make_valid_article(),
        flags=re.IGNORECASE,
    )

    result = check_article(article, "CRM software")

    assert result["passed"] is False
    assert "The primary keyword is missing from the article." in result["errors"]


@pytest.mark.parametrize(
    "placeholder",
    [
        "INSERT TEXT HERE",
        "PLACEHOLDER",
        "TODO: add source",
        "lorem ipsum",
    ],
)
def test_different_placeholders_fail(placeholder):
    article = make_valid_article() + f"\n\n{placeholder}"

    result = check_article(article, "CRM software")

    assert result["passed"] is False


@pytest.mark.parametrize(
    "article, keyword",
    [
        (None, "CRM software"),
        (123, "CRM software"),
        (make_valid_article(), None),
        (make_valid_article(), 123),
    ],
)
def test_invalid_input_types_fail(article, keyword):
    result = check_article(article, keyword)

    assert result["passed"] is False
    assert result["errors"]


def test_publication_check_returns_all_fact_check_fields(monkeypatch):
    fact_result = make_fact_result(
        passed=False,
        errors=["Research is missing required evidence sections."],
        missing_evidence_sections=["Pricing and Plans"],
    )

    monkeypatch.setattr(
        quality_checks,
        "check_article_against_research",
        lambda article, research_record: fact_result,
    )

    result = quality_checks.check_article_for_publication(
        make_valid_article(),
        "CRM software",
        {"research": "Verified research"},
    )

    assert result["passed"] is False
    assert result["unsupported_numbers"] == []
    assert result["unsupported_claim_phrases"] == []
    assert result["missing_evidence_sections"] == [
        "Pricing and Plans"
    ]
    assert any("required evidence sections" in error for error in result["errors"])


def test_unsupported_claim_phrases_block_publication(monkeypatch):
    fact_result = make_fact_result(
        passed=False,
        errors=["Potentially unsupported factual claims require review."],
        unsupported_claim_phrases=["unlimited"],
    )

    monkeypatch.setattr(
        quality_checks,
        "check_article_against_research",
        lambda article, research_record: fact_result,
    )

    result = quality_checks.check_article_for_publication(
        make_valid_article(),
        "CRM software",
        {"research": "Verified research"},
    )

    assert result["passed"] is False
    assert result["unsupported_claim_phrases"] == ["unlimited"]
    assert result["errors"]


def test_unsupported_numbers_block_publication(monkeypatch):
    fact_result = make_fact_result(
        passed=False,
        errors=["Unverified numbers require review: 99"],
        unsupported_numbers=["99"],
    )

    monkeypatch.setattr(
        quality_checks,
        "check_article_against_research",
        lambda article, research_record: fact_result,
    )

    result = quality_checks.check_article_for_publication(
        make_valid_article(),
        "CRM software",
        {"research": "Verified research"},
    )

    assert result["passed"] is False
    assert result["unsupported_numbers"] == ["99"]
    assert result["errors"]


def test_missing_evidence_sections_block_publication(
    monkeypatch,
):
    fact_result = make_fact_result(
        passed=False,
        errors=["Research is missing required evidence sections."],
        missing_evidence_sections=["Pricing and Plans"],
    )

    monkeypatch.setattr(
        quality_checks,
        "check_article_against_research",
        lambda article, research_record: fact_result,
    )

    result = quality_checks.check_article_for_publication(
        make_valid_article(),
        "CRM software",
        {"research": "Verified research"},
    )

    assert result["passed"] is False
    assert result["missing_evidence_sections"] == [
        "Pricing and Plans"
    ]
    assert result["errors"]


def test_editorial_failure_still_blocks_publication(monkeypatch):
    fact_result = make_fact_result()

    monkeypatch.setattr(
        quality_checks,
        "check_article_against_research",
        lambda article, research_record: fact_result,
    )

    result = quality_checks.check_article_for_publication(
        "A short article.",
        "CRM software",
        {"research": "Verified research"},
    )

    assert result["passed"] is False
    assert result["errors"]




def test_exact_duplicate_article_is_detected():
    article = make_valid_article()
    duplicates = quality_checks.find_duplicate_articles(
        article,
        [{"topic_id": "older-crm-guide", "article": article}],
    )
    assert duplicates == ["older-crm-guide"]


def test_substantially_different_article_is_not_flagged_as_duplicate():
    article = make_valid_article()
    other = (
        "# Accounting Software\n\n"
        + ("Accounting teams need workflows for invoices and reconciliations. " * 120)
    )
    duplicates = quality_checks.find_duplicate_articles(
        article,
        [{"topic_id": "accounting-guide", "article": other}],
    )
    assert duplicates == []


def test_duplicate_content_blocks_publication(monkeypatch):
    fact_result = make_fact_result()
    monkeypatch.setattr(
        quality_checks,
        "check_article_against_research",
        lambda article, research_record: fact_result,
    )
    article = make_valid_article()

    result = quality_checks.check_article_for_publication(
        article,
        "CRM software",
        {"research": "Verified research"},
        existing_articles=[
            {"topic_id": "older-crm-guide", "article": article}
        ],
    )

    assert result["passed"] is False
    assert result["duplicate_article_ids"] == ["older-crm-guide"]
    assert any("too similar to existing content" in error for error in result["errors"])



def test_placeholder_words_inside_code_examples_do_not_fail_article_quality():
    article = make_valid_article() + (
        "\\n\\n```python\\n"
        'TODO = "lorem ipsum PLACEHOLDER"\\n'
        "```\\n"
    )

    result = check_article(article, "CRM software")

    assert result["passed"] is True
    assert "Unfinished placeholder text was detected." not in result["errors"]
    assert "Placeholder text was detected." not in result["errors"]
