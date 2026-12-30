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
    return dict(TOPIC), ["vendor.example"], "vendor.example", [TOPIC["source_url"]]


def _fake_writer_result(article, passed=True):
    return {
        "topic": dict(TOPIC),
        "article": article,
        "quality": {"passed": passed, "errors": [] if passed else ["pricing evidence failed"]},
        "source": {
            "source_url": TOPIC["source_url"],
            "checked_at": "2026-12-30T00:00:00Z",
            "source_content_length": 500,
        },
        "models": {"article": "gemini-3.5-flash-lite"},
    }


def test_generate_verified_article_uses_simple_research_and_writer(monkeypatch):
    from src import lean_article_pipeline

    captured = {}
    monkeypatch.setattr(generation, "generate_fresh_topic", _fake_topic)

    def fake_generate_one_article(**kwargs):
        captured.update(kwargs)
        return _fake_writer_result("# Verified article\\n\\nEvidence-backed content.")

    monkeypatch.setattr(lean_article_pipeline, "generate_one_article", fake_generate_one_article)
    result = generation.generate_verified_article(
        existing_titles=["Earlier title"],
        existing_articles=[],
    )

    assert captured["topic"] == TOPIC
    assert captured["approved_domains"] == ["vendor.example"]
    assert result["quality"]["passed"] is True
    assert result["source"]["source_count"] == 1
    assert result["pipeline"] == "simple_research_write_post"
    assert result["published"] is False
    assert result["wordpress_written"] is False


def test_generate_verified_article_rejects_writer_quality_failure(monkeypatch):
    from src import lean_article_pipeline

    monkeypatch.setattr(generation, "generate_fresh_topic", _fake_topic)
    monkeypatch.setattr(
        lean_article_pipeline,
        "generate_one_article",
        lambda **kwargs: _fake_writer_result("# Draft\\n\\nNot approved.", passed=False),
    )

    with pytest.raises(ValueError, match="did not pass the factual quality checks"):
        generation.generate_verified_article()


def test_generate_verified_article_passes_existing_articles_to_writer(monkeypatch):
    from src import lean_article_pipeline

    prior = [{"article_id": "prior-1", "content": "Earlier article."}]
    captured = {}
    monkeypatch.setattr(generation, "generate_fresh_topic", _fake_topic)

    def fake_generate_one_article(**kwargs):
        captured.update(kwargs)
        return _fake_writer_result("# Verified article\\n\\nNew evidence-backed content.")

    monkeypatch.setattr(lean_article_pipeline, "generate_one_article", fake_generate_one_article)
    generation.generate_verified_article(existing_articles=prior)

    assert captured["existing_articles"] == prior



def test_generate_fresh_topic_uses_model_url_as_untrusted_fetch_candidate(monkeypatch, tmp_path):
    class DummyClient:
        def close(self):
            pass

    monkeypatch.setattr(generation.genai, "Client", lambda **kwargs: DummyClient())
    monkeypatch.setattr(generation, "gemini_http_options", lambda: None)
    monkeypatch.setattr(
        generation,
        "_generate",
        lambda *args, **kwargs: (
            __import__("json").dumps(TOPIC),
            "gemini-3.5-flash-lite",
        ),
    )
    monkeypatch.setenv("QUEUE_FREE_DEBUG_PATH", str(tmp_path / "debug.jsonl"))
    monkeypatch.setattr(generation, "_catalog_source_candidates", lambda *args, **kwargs: [])
    discovery_call = {}
    monkeypatch.setattr(
        generation,
        "discover_official_source_urls",
        lambda **kwargs: discovery_call.update(kwargs) or kwargs["seed_urls"],
    )

    topic, approved_domains, vendor_domain, candidate_urls = generation.generate_fresh_topic(
        seed_context="The seed examples mention site:another-vendor.example only.",
        api_key="test-key",
    )

    assert topic["source_url"] == TOPIC["source_url"]
    assert discovery_call["seed_urls"] == [TOPIC["source_url"]]
    assert approved_domains == ["vendor.example"]
    assert candidate_urls == [TOPIC["source_url"]]
    assert vendor_domain == "vendor.example"



def test_generate_fresh_topic_prefers_vendor_pricing_page_when_available(monkeypatch, tmp_path):
    class DummyClient:
        def close(self):
            pass

    monkeypatch.setattr(generation.genai, "Client", lambda **kwargs: DummyClient())
    monkeypatch.setattr(generation, "gemini_http_options", lambda: None)
    monkeypatch.setattr(
        generation,
        "_generate",
        lambda *args, **kwargs: (
            __import__("json").dumps(TOPIC),
            "gemini-3.5-flash-lite",
        ),
    )
    monkeypatch.setenv("QUEUE_FREE_DEBUG_PATH", str(tmp_path / "debug.jsonl"))
    monkeypatch.setattr(generation, "_catalog_source_candidates", lambda *args, **kwargs: [])
    monkeypatch.setattr(
        generation,
        "discover_official_source_urls",
        lambda **kwargs: [
            "https://independent-research.example/saas-pricing-study",
            "https://vendor.example/pricing/current",
        ],
    )

    topic, approved_domains, vendor_domain, candidate_urls = generation.generate_fresh_topic(
        seed_context="Compare current SaaS pricing with credible research.",
        api_key="test-key",
    )

    assert topic["source_url"] == "https://vendor.example/pricing/current"
    assert approved_domains == ["independent-research.example", "vendor.example"]
    assert vendor_domain == "vendor.example"
    assert candidate_urls == [
        "https://vendor.example/pricing/current",
        "https://independent-research.example/saas-pricing-study",
    ]

def test_generate_fresh_topic_accepts_safe_independent_source_domain(monkeypatch, tmp_path):
    class DummyClient:
        def close(self):
            pass

    independent_source = {
        **TOPIC,
        "source_url": "https://independent-research.example/saas-pricing-study",
    }
    monkeypatch.setattr(generation.genai, "Client", lambda **kwargs: DummyClient())
    monkeypatch.setattr(generation, "gemini_http_options", lambda: None)
    monkeypatch.setattr(
        generation,
        "_generate",
        lambda *args, **kwargs: (
            __import__("json").dumps(independent_source),
            "gemini-3.5-flash-lite",
        ),
    )
    monkeypatch.setenv("QUEUE_FREE_DEBUG_PATH", str(tmp_path / "debug.jsonl"))
    monkeypatch.setattr(generation, "_catalog_source_candidates", lambda *args, **kwargs: [])
    monkeypatch.setattr(
        generation,
        "discover_official_source_urls",
        lambda **kwargs: ["https://independent-research.example/reports/saas-pricing"],
    )

    topic, approved_domains, vendor_domain, candidate_urls = generation.generate_fresh_topic(
        seed_context="Find relevant primary or independent research sources.",
        api_key="test-key",
    )

    assert topic["source_url"] == "https://independent-research.example/reports/saas-pricing"
    assert approved_domains == ["independent-research.example"]
    assert vendor_domain is None
    assert candidate_urls == ["https://independent-research.example/reports/saas-pricing"]


def test_catalog_candidates_are_added_to_discovery_seeds(monkeypatch, tmp_path):
    class DummyClient:
        def close(self):
            pass

    monkeypatch.setattr(generation.genai, "Client", lambda **kwargs: DummyClient())
    monkeypatch.setattr(generation, "gemini_http_options", lambda: None)
    monkeypatch.setattr(
        generation,
        "_generate",
        lambda *args, **kwargs: (__import__("json").dumps(TOPIC), "gemini-3.5-flash-lite"),
    )
    monkeypatch.setattr(
        generation,
        "_catalog_source_candidates",
        lambda topic, limit=9: ["https://research.example/vendor-x-pricing"],
    )
    monkeypatch.setenv("QUEUE_FREE_DEBUG_PATH", str(tmp_path / "debug.jsonl"))
    captured = {}
    monkeypatch.setattr(
        generation,
        "discover_official_source_urls",
        lambda **kwargs: captured.update(kwargs) or kwargs["seed_urls"],
    )

    _topic, domains, _vendor, urls = generation.generate_fresh_topic(
        seed_context="Broad SaaS research.",
        api_key="test-key",
    )

    assert captured["seed_urls"] == [
        TOPIC["source_url"],
        "https://research.example/vendor-x-pricing",
    ]
    assert urls == captured["seed_urls"]
    assert domains == ["research.example", "vendor.example"]
