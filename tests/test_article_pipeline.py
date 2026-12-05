
import pytest

from src import article_pipeline


def make_article():
    paragraph = (
        "Businesses should compare software features, pricing terms, "
        "support options, integrations, and practical requirements "
        "before choosing a product for their teams. "
    ) * 35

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


def make_research_record():
    return {
        "topic_id": "crm-pricing",
        "prompt": "Research official CRM pricing.",
        "source_url": "https://example.com/pricing",
        "checked_at": "2026-12-04T12:00:00Z",
        "research": (
            "The Basic plan costs $10 per month. "
            "The Pro plan costs $20 per month. "
            "Both plans include customer support."
        ),
        "model": "test-model",
        "source_content_length": 500,
    }


def configure_new_topic(monkeypatch):
    """Make the topic appear new and safely capture registration."""

    calls = {"registration": 0}

    monkeypatch.setattr(
        article_pipeline,
        "find_duplicate_topic",
        lambda title: False,
    )

    def fake_register(title):
        calls["registration"] += 1
        return {
            "topic_id": "crm-software-pricing-guide",
            "title": title,
            "status": "new",
        }

    monkeypatch.setattr(
        article_pipeline,
        "register_topic",
        fake_register,
    )

    return calls


def test_article_pipeline_runs_all_stages(monkeypatch):
    research_record = make_research_record()
    article_text = make_article()
    registration_calls = configure_new_topic(monkeypatch)

    calls = {"research": 0, "writing": 0}

    def fake_research(**kwargs):
        calls["research"] += 1
        return research_record

    def fake_writer(**kwargs):
        calls["writing"] += 1
        return {
            "title": kwargs["title"],
            "primary_keyword": kwargs["primary_keyword"],
            "article": article_text,
            "model": "test-model",
            "source_url": research_record["source_url"],
            "word_count": len(article_text.split()),
        }

    monkeypatch.setattr(
        article_pipeline,
        "research_official_source",
        fake_research,
    )
    monkeypatch.setattr(
        article_pipeline,
        "write_article",
        fake_writer,
    )

    result = article_pipeline.create_article(
        topic_id="crm-pricing",
        title="CRM Software Pricing Guide",
        research_prompt="Research official CRM pricing.",
        source_url="https://example.com/pricing",
        approved_domains=["example.com"],
        primary_keyword="CRM software",
    )

    assert calls["research"] == 1
    assert calls["writing"] == 1
    assert registration_calls["registration"] == 1
    assert result["registration"]["status"] == "new"
    assert result["published"] is False
    assert result["approved_for_review"] is True
    assert result["quality"]["passed"] is True


def test_unsupported_number_prevents_review_approval(monkeypatch):
    research_record = make_research_record()
    article_text = make_article().replace(
        "The Pro plan costs $20 per month.",
        "The Pro plan costs $20 per month and supports 500 users.",
    )
    registration_calls = configure_new_topic(monkeypatch)

    monkeypatch.setattr(
        article_pipeline,
        "research_official_source",
        lambda **kwargs: research_record,
    )

    monkeypatch.setattr(
        article_pipeline,
        "write_article",
        lambda **kwargs: {
            "title": kwargs["title"],
            "primary_keyword": kwargs["primary_keyword"],
            "article": article_text,
            "model": "test-model",
            "source_url": research_record["source_url"],
            "word_count": len(article_text.split()),
        },
    )

    result = article_pipeline.create_article(
        topic_id="crm-pricing",
        title="CRM Software Pricing Guide",
        research_prompt="Research official CRM pricing.",
        source_url="https://example.com/pricing",
        approved_domains=["example.com"],
        primary_keyword="CRM software",
    )

    assert result["approved_for_review"] is False
    assert result["published"] is False
    assert "500" in result["quality"]["unsupported_numbers"]
    assert registration_calls["registration"] == 0
    assert result["registration"] is None


def test_missing_approved_domains_fails_before_research(monkeypatch):
    def unexpected_research(**kwargs):
        raise AssertionError("Research should not run.")

    monkeypatch.setattr(
        article_pipeline,
        "research_official_source",
        unexpected_research,
    )

    with pytest.raises(
        ValueError,
        match="Approved source domains are required.",
    ):
        article_pipeline.create_article(
            topic_id="crm-pricing",
            title="CRM Software Pricing Guide",
            research_prompt="Research official CRM pricing.",
            source_url="https://example.com/pricing",
            approved_domains=[],
            primary_keyword="CRM software",
        )


def test_duplicate_topic_stops_before_research(monkeypatch):
    monkeypatch.setattr(
        article_pipeline,
        "find_duplicate_topic",
        lambda title: True,
    )

    def unexpected_research(**kwargs):
        raise AssertionError("Duplicate topics must not be researched.")

    monkeypatch.setattr(
        article_pipeline,
        "research_official_source",
        unexpected_research,
    )

    with pytest.raises(
        ValueError,
        match="This topic has already been registered.",
    ):
        article_pipeline.create_article(
            topic_id="crm-pricing",
            title="CRM Software Pricing Guide",
            research_prompt="Research official CRM pricing.",
            source_url="https://example.com/pricing",
            approved_domains=["example.com"],
            primary_keyword="CRM software",
        )

