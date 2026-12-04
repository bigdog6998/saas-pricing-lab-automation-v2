import json

from src import research_pipeline


def test_research_is_saved_and_reused(tmp_path, monkeypatch):
    cache_dir = tmp_path / "research"

    monkeypatch.setattr(
        research_pipeline,
        "CACHE_DIR",
        cache_dir,
    )

    fetch_calls = []
    research_calls = []

    def fake_fetch(url, approved_domains):
        fetch_calls.append(url)
        return {
            "source_url": url,
            "checked_at": "2026-12-04T12:00:00+00:00",
            "content": "Official pricing information.",
        }

    def fake_research(prompt, source_content=""):
        research_calls.append(prompt)
        return {
            "research": "Research based on official pricing information.",
            "model": "test-model",
            "source_content_length": len(source_content),
        }

    monkeypatch.setattr(
        research_pipeline,
        "fetch_official_page",
        fake_fetch,
    )
    monkeypatch.setattr(
        research_pipeline,
        "research",
        fake_research,
    )

    first = research_pipeline.research_official_source(
        topic_id="example-topic",
        prompt="Summarize the official pricing.",
        source_url="https://example.com/pricing",
        approved_domains=["example.com"],
    )

    second = research_pipeline.research_official_source(
        topic_id="example-topic",
        prompt="Summarize the official pricing.",
        source_url="https://example.com/pricing",
        approved_domains=["example.com"],
    )

    saved_file = cache_dir / "example-topic.json"

    assert saved_file.exists()
    assert json.loads(saved_file.read_text()) == first
    assert second == first
    assert len(fetch_calls) == 1
    assert len(research_calls) == 1


def test_changed_prompt_runs_research_again(tmp_path, monkeypatch):
    cache_dir = tmp_path / "research"

    monkeypatch.setattr(
        research_pipeline,
        "CACHE_DIR",
        cache_dir,
    )

    fetch_calls = []
    research_calls = []

    def fake_fetch(url, approved_domains):
        fetch_calls.append(url)
        return {
            "source_url": url,
            "checked_at": "2026-12-04T12:00:00+00:00",
            "content": "Official pricing information.",
        }

    def fake_research(prompt, source_content=""):
        research_calls.append(prompt)
        return {
            "research": f"Research for: {prompt}",
            "model": "test-model",
            "source_content_length": len(source_content),
        }

    monkeypatch.setattr(
        research_pipeline,
        "fetch_official_page",
        fake_fetch,
    )
    monkeypatch.setattr(
        research_pipeline,
        "research",
        fake_research,
    )

    research_pipeline.research_official_source(
        "example-topic",
        "First prompt",
        "https://example.com/pricing",
        ["example.com"],
    )

    result = research_pipeline.research_official_source(
        "example-topic",
        "Updated prompt",
        "https://example.com/pricing",
        ["example.com"],
    )

    assert len(fetch_calls) == 2
    assert len(research_calls) == 2
    assert result["research"] == "Research for: Updated prompt"
