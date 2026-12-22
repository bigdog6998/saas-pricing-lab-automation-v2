import pytest

from src.seo_metadata import build_seo_metadata, validate_seo_metadata


def test_builds_extractive_bounded_metadata_from_reviewed_intro():
    article = """# CRM Pricing Guide

    Compare CRM pricing plans by seat costs, included features, and billing terms.
    Buyers should verify current prices and limits on each vendor's official page.

    ## Plan details

    More content follows here.
    """
    result = build_seo_metadata(
        "CRM Pricing Guide", article, "CRM pricing"
    )
    assert result["title"] == "CRM Pricing Guide | SaaS Pricing Lab"
    assert "Compare CRM pricing plans" in result["description"]
    assert len(result["title"]) <= 60
    assert 70 <= len(result["description"]) <= 160
    assert result["focus_keyword"] == "CRM pricing"


def test_metadata_description_removes_markdown_links_and_html():
    article = (
        "<h1>Guide</h1>\n\n"
        "<p>Compare plans and pricing details with clear information "
        "for buyers. <a href='https://example.com'>Official source</a>.</p>"
    )
    result = build_seo_metadata("Guide", article, "pricing")
    assert "https://example.com" not in result["description"]
    assert "Official source" in result["description"]


def test_long_title_is_bounded_and_keeps_brand_suffix():
    result = build_seo_metadata(
        "A Very Long CRM Pricing Guide Covering Every Plan and Feature Difference",
        "A practical guide explains CRM plan prices and limits for buyers. " * 2,
        "CRM pricing",
    )
    assert len(result["title"]) <= 60
    assert result["title"].endswith("SaaS Pricing Lab")


@pytest.mark.parametrize("bad", [None, {}, {"title": "x"}, {
    "title": "x", "description": "too short", "focus_keyword": "x"
}])
def test_validate_rejects_incomplete_or_short_metadata(bad):
    with pytest.raises(ValueError):
        validate_seo_metadata(bad)


def test_validate_accepts_valid_metadata():
    value = {
        "title": "CRM Pricing Guide | SaaS Pricing Lab",
        "description": "Compare CRM pricing plans, seat costs, included features, and billing terms before choosing software.",
        "focus_keyword": "CRM pricing",
    }
    assert validate_seo_metadata(value) == value
