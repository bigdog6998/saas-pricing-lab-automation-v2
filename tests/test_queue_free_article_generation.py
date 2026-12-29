import pytest

from src import queue_free_article_generation as generation


TOPIC = {
    "title": "Understanding Vendor X SaaS Pricing",
    "primary_keyword": "Vendor X pricing",
    "research_prompt": "Explain the current plans, billing terms, and material limits.",
    "vendor_name": "Vendor X",
    "source_url": "https://vendor.example/pricing",
}


def _fake_topic(**kwargs):
    return dict(TOPIC), ["vendor.example"], "vendor.example"


def _fake_pipeline_result(article, passed=True):
    return {
        "title": TOPIC["title"],
        "article": {"article": article, "model": "gemini-3.5-flash-lite"},
        "quality": {"passed": passed, "errors": [] if passed else ["evidence gate failed"]},
        "research": {
            "source_urls": ["https://vendor.example/pricing", "https://independent.example/review"],
            "sources": [{}, {}],
            "model_config": {"primary": "gemini-3.5-flash-lite"},
        },
    }


def test_generate_verified_article_routes_fresh_topic_to_full_pipeline(monkeypatch, tmp_path):
    from src import article_pipeline

    captured = {}
    monkeypatch.setattr(generation, "generate_fresh_topic", _fake_topic)

    def fake_create_article(**kwargs):
        captured.update(kwargs)
        return _fake_pipeline_result("# Verified article\n\nEvidence-backed content.")

    monkeypatch.setattr(article_pipeline, "create_article", fake_create_article)
    result = generation.generate_verified_article(
        existing_titles=["Earlier title"],
        existing_articles=[],
        progress_path=tmp_path / "progress.json",
        word_target=1800,
    )

    assert captured["title"] == TOPIC["title"]
    assert captured["approved_domains"] == ["vendor.example"]
    assert captured["vendor_domains"] == ["vendor.example"]
    assert captured["word_target"] == 1800
    assert captured["topic_id"].startswith("fresh-")
    assert result["quality"]["passed"] is True
    assert result["source"]["source_count"] == 2
    assert result["published"] is False
    assert result["wordpress_written"] is False


def test_generate_verified_article_rejects_pipeline_quality_failure(monkeypatch):
    from src import article_pipeline

    monkeypatch.setattr(generation, "generate_fresh_topic", _fake_topic)
    monkeypatch.setattr(
        article_pipeline,
        "create_article",
        lambda **kwargs: _fake_pipeline_result("# Draft\n\nNot approved.", passed=False),
    )

    with pytest.raises(ValueError, match="did not approve"):
        generation.generate_verified_article()


def test_generate_verified_article_rejects_duplicate_against_batch_corpus(monkeypatch):
    from src import article_pipeline

    article = "# Verified article\n\n" + "This is a stable sentence about the product and its pricing. " * 20
    monkeypatch.setattr(generation, "generate_fresh_topic", _fake_topic)
    monkeypatch.setattr(
        article_pipeline,
        "create_article",
        lambda **kwargs: _fake_pipeline_result(article),
    )

    with pytest.raises(ValueError, match="duplicates existing batch content"):
        generation.generate_verified_article(
            existing_articles=[
                {"article_id": "prior-1", "content": article}
            ]
        )


def test_stable_topic_id_is_safe_and_deterministic():
    first = generation._stable_topic_id("Example SaaS pricing")
    second = generation._stable_topic_id("example saas pricing")

    assert first == second
    assert first.startswith("fresh-")
    assert len(first) <= 100
    assert all(character.islower() or character.isdigit() or character == "-" for character in first)
