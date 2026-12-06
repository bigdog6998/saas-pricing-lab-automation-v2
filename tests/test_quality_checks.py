import re

import pytest

from src.quality_checks import check_article


def make_valid_article():
    detailed_paragraph = (
        "Businesses should compare available features, pricing terms, "
        "support options, and integrations before choosing software "
        "for their teams. "
    ) * 40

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


def test_article_below_minimum_word_count_fails():
    article = """# CRM Software

## Introduction

A short introduction.

## Pricing

Some pricing details.

## Conclusion

A short conclusion.
"""

    result = check_article(article, "CRM software")

    assert result["passed"] is False
    assert any("Article is too short" in error for error in result["errors"])


def test_article_above_maximum_word_count_fails():
    article = make_valid_article() + (
        "\n\nAdditional useful information about software. " * 500
    )

    result = check_article(article, "CRM software")

    assert result["passed"] is False
    assert any("Article is too long" in error for error in result["errors"])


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
        "TODO",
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



