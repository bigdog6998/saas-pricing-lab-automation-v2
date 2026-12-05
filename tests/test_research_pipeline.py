
import json

import pytest

from src import research_pipeline


def setup_research_mocks(tmp_path, monkeypatch):
    cache_dir = tmp_path / "research"

    monkeypatch.setattr(
        research_pipeline,
        "CACHE_DIR",
        cache_dir,
    )

    fetch_calls = []
    research_calls = []

    def fake_fetch(url, approved_domains):
        fetch_calls.append((url, approved_domains))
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

    return cache_dir, fetch_calls, research_calls


def test_research_is_saved_and_reused(tmp_path, monkeypatch):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(
        tmp_path,
        monkeypatch,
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
    assert first["approved_domains"] == ["example.com"]


def test_changed_prompt_runs_research_again(tmp_path, monkeypatch):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(
        tmp_path,
        monkeypatch,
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


def test_changed_approved_domains_runs_research_again(
    tmp_path,
    monkeypatch,
):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(
        tmp_path,
        monkeypatch,
    )

    research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    )

    research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com", "docs.example.com"],
    )

    assert len(fetch_calls) == 2
    assert len(research_calls) == 2


@pytest.mark.parametrize(
    "topic_id",
    [
        "../outside",
        "../../secrets",
        "Example-Topic",
        "topic/name",
        "",
        "topic with spaces",
    ],
)
def test_unsafe_topic_id_is_rejected(tmp_path, monkeypatch, topic_id):
    setup_research_mocks(tmp_path, monkeypatch)

    with pytest.raises(ValueError, match="Topic ID"):
        research_pipeline.research_official_source(
            topic_id=topic_id,
            prompt="Research pricing",
            source_url="https://example.com/pricing",
            approved_domains=["example.com"],
        )


def test_invalid_cache_json_stops_safely(tmp_path, monkeypatch):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(
        tmp_path,
        monkeypatch,
    )

    cache_dir.mkdir(parents=True)
    cache_file = cache_dir / "example-topic.json"
    cache_file.write_text("{invalid json", encoding="utf-8")

    with pytest.raises(ValueError, match="cache is invalid"):
        research_pipeline.research_official_source(
            topic_id="example-topic",
            prompt="Research pricing",
            source_url="https://example.com/pricing",
            approved_domains=["example.com"],
        )

    assert fetch_calls == []
    assert research_calls == []


def test_incomplete_cache_stops_safely(tmp_path, monkeypatch):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(
        tmp_path,
        monkeypatch,
    )

    cache_dir.mkdir(parents=True)
    cache_file = cache_dir / "example-topic.json"

    cache_file.write_text(
        json.dumps({"topic_id": "example-topic"}),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="missing required information"):
        research_pipeline.research_official_source(
            topic_id="example-topic",
            prompt="Research pricing",
            source_url="https://example.com/pricing",
            approved_domains=["example.com"],
        )

    assert fetch_calls == []
    assert research_calls == []

