from src.quality_checks import check_article


def make_valid_article():
    return """# Best CRM Software

## Introduction

This article explains how to evaluate CRM software and compare the
features that matter to a business.

## Pricing Considerations

Compare the available plans, billing periods, and included features.
Check official pricing information before making a decision.

## Important Features

Consider contact management, reporting, integrations, and automation.
Choose features that match the needs of your team.

## Conclusion

Review the available information carefully before selecting a CRM.
The best choice depends on your requirements and budget.
"""


def test_valid_article_passes():
    article = make_valid_article()

    result = check_article(article, "CRM software")

    assert result["passed"] is True
    assert result["errors"] == []
    assert result["heading_count"] >= 3
    assert result["keyword_count"] > 0


def test_empty_article_fails():
    result = check_article("", "CRM software")

    assert result["passed"] is False
    assert "Article content is empty." in result["errors"]


def test_missing_keyword_fails():
    article = make_valid_article()

    result = check_article(article, "accounting software")

    assert result["passed"] is False
    assert "The primary keyword is missing from the article." in result["errors"]


def test_missing_main_title_fails():
    article = make_valid_article().replace("# Best CRM Software", "Best CRM Software")

    result = check_article(article, "CRM software")

    assert result["passed"] is False
    assert "Article must have one main title." in result["errors"]


def test_too_few_headings_fails():
    article = """# CRM Software

This is a short article without enough section headings.
"""

    result = check_article(article, "CRM software")

    assert result["passed"] is False
    assert any("section headings" in error for error in result["errors"])


def test_placeholder_text_fails():
    article = make_valid_article() + "\n\nTODO: Add more research."

    result = check_article(article, "CRM software")

    assert result["passed"] is False
    assert "Unfinished placeholder text was detected." in result["errors"]


def test_missing_keyword_argument_fails():
    result = check_article(make_valid_article(), "")

    assert result["passed"] is False
    assert "A primary keyword is required." in result["errors"]
