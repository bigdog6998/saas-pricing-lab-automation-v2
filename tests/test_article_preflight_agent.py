import pytest

from src.article_preflight_agent import analyze_article_draft


def test_preflight_flags_mixed_advice_with_vendor_claim_language():
    article = "# Software Plan Review\n\n## Buyer Considerations\n\n## Contract Review\n\n" + (
        "Review the vendor's plan and confirm whether the product includes SSO. "
        "Compare contract terms before choosing a service. "
    ) * 45
    report = analyze_article_draft(article)
    assert report["status"] == "pass"
    assert report["candidate_counts"]["mixed_advice_and_fact"] > 0
    assert report["candidate_counts"]["reader_advice"] > 0


def test_preflight_allows_custom_minimum_when_heading_tier_is_met():
    article = "# Short Guide\n\n## Overview\n\n" + ("Short article. " * 20)
    report = analyze_article_draft(article, minimum_words=1)
    assert report["status"] == "pass"
    assert report["word_count"] < 500
    assert report["heading_count"] == 1
    assert report["errors"] == []


def test_preflight_blocks_articles_above_1200_words():
    article = "# Long Guide\n\n## Overview\n\n## Details\n\n## Cost Implications\n\n" + ("Long article. " * 2500)
    report = analyze_article_draft(article)
    assert report["status"] == "blocked"
    assert report["word_count"] > 1200
    assert report["maximum_words"] == 1200
    assert any("hard maximum of 1200 words" in error for error in report["errors"])


def test_preflight_does_not_certify_factual_claims():
    article = "# Pro Plan Review\n\n## Published Features\n\n## Buyer Considerations\n\n" + ("The Pro plan includes SSO. " * 120)
    report = analyze_article_draft(article)
    assert report["status"] == "pass"
    assert report["candidate_counts"]["factual_claims"] > 0
    assert any("not proof" in item for item in report["limitations"])


def test_preflight_rejects_invalid_input():
    with pytest.raises(ValueError):
        analyze_article_draft("")



def test_preflight_blocks_skeletal_article_below_completeness_floor():
    article = (
        "# SaaS Pricing Guide\n\n"
        "## Overview\n\n"
        "A short summary.\n\n"
        "## Pricing\n\n"
        "A few more words.\n\n"
        "## Considerations\n\n"
        "A final short paragraph."
    )
    report = analyze_article_draft(article, minimum_words=500, maximum_words=1200)

    assert report["status"] == "blocked"
    assert report["minimum_words"] == 500
    assert any("minimum is 500" in error for error in report["errors"])


def test_preflight_accepts_article_that_meets_completeness_floor():
    paragraph = "Useful evidence-led explanation for software buyers. " * 100
    article = (
        "# SaaS Pricing Guide\n\n"
        "## Overview\n\n" + paragraph + "\n\n"
        "## Pricing\n\n" + paragraph + "\n\n"
        "## Considerations\n\n" + paragraph
    )
    report = analyze_article_draft(article, minimum_words=500, maximum_words=4000)

    assert report["status"] == "pass"
    assert report["word_count"] >= 500
    assert report["required_headings"] == 3
