from src.quality_checks import check_article_for_publication


def valid_article():
    paragraph = (
        "Businesses should compare available features, pricing terms, "
        "support options, and integrations before choosing software "
        "for their teams. "
    ) * 20

    return f"""# CRM Software Pricing Guide

## Introduction

This guide explains how businesses can evaluate CRM software.

{paragraph}

## Pricing Details

The Basic plan costs $10 per month. The Pro plan costs $20 per month.

{paragraph}

## Features and Considerations

Businesses should compare the available features and support options.

{paragraph}

## Conclusion

Review official pricing information before choosing a plan.

{paragraph}
"""


def valid_research_record():
    return {
        "topic_id": "crm-pricing",
        "prompt": "Research official CRM pricing.",
        "source_url": "https://example.com/pricing",
        "checked_at": "2026-12-04T12:00:00Z",
        "research": (
            "## Source-Based Findings\nVerified pricing facts.\n"
            "## Pricing and Plans\nThe Basic plan costs $10 per month. "
            "The Pro plan costs $20 per month.\n"
            "## Features and Limitations\nThe plans include customer support.\n"
            "## Missing Information\nNo additional details stated.\n"
            "## Conflicting Information\nNo conflicts found.\n"
            "## General Observations\nCompare plans before choosing."
        ),
        "model": "test-model",
        "source_content": (
            "The Basic plan costs $10 per month. "
            "The Pro plan costs $20 per month. "
            "The plans include customer support."
        ),
        "source_content_length": len(
            "The Basic plan costs $10 per month. "
            "The Pro plan costs $20 per month. "
            "The plans include customer support."
        ),
    }


def test_supported_article_passes_publication_gate():
    result = check_article_for_publication(
        valid_article(),
        "CRM software",
        valid_research_record(),
    )

    assert result["passed"] is True
    assert result["errors"] == []
    assert result["unsupported_numbers"] == []


def test_unsupported_number_blocks_publication():
    article = valid_article().replace(
        "The Pro plan costs $20 per month.",
        "The Pro plan costs $20 per month and supports 500 users.",
    )

    result = check_article_for_publication(
        article,
        "CRM software",
        valid_research_record(),
    )

    assert result["passed"] is False
    assert "500" in result["unsupported_numbers"]


def test_missing_source_blocks_publication():
    record = valid_research_record()
    record["source_url"] = ""

    result = check_article_for_publication(
        valid_article(),
        "CRM software",
        record,
    )

    assert result["passed"] is False
    assert "Source URL is missing." in result["errors"]


def test_short_unstructured_article_blocks_publication():
    result = check_article_for_publication(
        "# CRM Software\n\nA short article.",
        "CRM software",
        valid_research_record(),
    )

    assert result["passed"] is False
    assert any(
        "section headings" in error.lower()
        for error in result["errors"]
    )

