import json

import json
from datetime import datetime, timedelta, timezone
import re

import pytest

from src import research_pipeline
from src.approved_sources import (
    distinct_independent_source_domain_count,
    distinct_source_domain_count,
)


def setup_research_mocks(tmp_path, monkeypatch):
    # Legacy focused unit cases exercise cache/fetch mechanics with one seed.
    # Dedicated minimum-source tests below restore the production threshold.
    monkeypatch.setattr(research_pipeline, "MIN_RESEARCH_SOURCES", 1)
    monkeypatch.setattr(research_pipeline, "MIN_DISTINCT_SOURCE_DOMAINS", 1)
    from src import research_guardrails
    monkeypatch.setattr(research_guardrails, "MIN_RESEARCH_SOURCES", 1)
    monkeypatch.setattr(research_guardrails, "MIN_DISTINCT_SOURCE_DOMAINS", 1)
    test_policy = {
        "version": 1, "topic_class": "test", "minimum_sources": 1,
        "minimum_domains": 1, "minimum_independent_domains": 0,
        "target_sources": 1, "target_domains": 1, "target_independent_domains": 0,
        "maximum_sources": 10, "rationale": "Test fixture policy.",
        "decision_rule": "Test-only policy.",
    }
    monkeypatch.setattr(
        research_pipeline, "build_research_policy",
        lambda title="", prompt="": test_policy,
    )
    monkeypatch.setattr(
        "src.source_discovery.discover_official_source_urls",
        lambda **kwargs: list(kwargs["seed_urls"]),
    )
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
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "publisher_date_signals": [{
                "signal_type": "page_modified_metadata",
                "value": "2026-11-20T10:00:00Z",
                "source": "html_meta:article:modified_time",
                "verification_status": "unverified",
            }],
            "publisher_date_signals_verified": False,
            "content": (
                "Official pricing information. The Starter plan costs $20 per month. "
                f"Distinct source page: {url}."
            ),
        }

    def fake_research(prompt, source_content=""):
        research_calls.append(prompt)
        source_match = re.search(r"VERIFIED SOURCE 1:\s*(\S+)", source_content)
        evidence_url = source_match.group(1) if source_match else "https://example.com/pricing"
        return {
            "research": (
                "## Claim-Level Evidence Map\n"
                "Claim: The Starter plan costs $20 per month.\n"
                f"Source URL: {evidence_url}\n"
                "Exact quotation: The Starter plan costs $20 per month.\n"
                "Qualification: Monthly price as stated.\n"
                "Evidence status: DIRECT\n"
                "## Source-Based Findings\nVerified official information.\n"
                "## Pricing and Plans\nVerified pricing details.\n"
                "## Features and Limitations\nVerified features and limits.\n"
                "## Missing Information\nNo material gaps.\n"
                "## Conflicting Information\nNo conflicts.\n"
                "## General Observations\nUseful comparison context.\n"
                "## Research Readiness\nDecision: READY\n"
                "Core questions covered: plans, pricing, and limitations.\n"
                "Critical gaps: none"
            ),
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
        "example-topic",
        "Summarize the official pricing.",
        "https://example.com/pricing",
        ["example.com"],
    )

    second = research_pipeline.research_official_source(
        "example-topic",
        "Summarize the official pricing.",
        "https://example.com/pricing",
        ["example.com"],
    )

    saved_file = cache_dir / "example-topic.json"

    assert saved_file.exists()
    assert json.loads(saved_file.read_text()) == first
    assert second == first
    assert len(fetch_calls) == 1
    assert len(research_calls) == 1
    assert "example.com" in first["approved_domains"]
    assert len(first["approved_domains"]) == 101
    assert "Official pricing information." in first["source_content"]
    assert "VERIFIED SOURCE 1: https://example.com/pricing" in first["source_content"]
    assert first["source_content_length"] == len(first["source_content"])
    assert first["sources"][0]["publisher_date_signals"][0]["value"] == "2026-11-20T10:00:00Z"
    assert first["sources"][0]["publisher_date_signals_verified"] is False


def test_changed_prompt_runs_research_again(tmp_path, monkeypatch):
    _, fetch_calls, research_calls = setup_research_mocks(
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
    assert "Decision: READY" in result["research"]


def test_changed_approved_domains_runs_research_again(
    tmp_path,
    monkeypatch,
):
    _, fetch_calls, research_calls = setup_research_mocks(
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


def test_discovery_runs_when_all_seed_pages_fail_to_fetch(tmp_path, monkeypatch):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    from src import source_discovery

    captured = {}

    def discover(**kwargs):
        captured["seed_urls"] = kwargs["seed_urls"]
        return ["https://publisher.example/research"]

    monkeypatch.setattr(source_discovery, "discover_official_source_urls", discover)
    original_fetch = research_pipeline.fetch_official_page

    def fail_seed_then_fetch_discovered(url, approved_domains):
        if url == "https://example.com/pricing":
            raise RuntimeError("Seed page unavailable")
        return original_fetch(url, approved_domains)

    monkeypatch.setattr(
        research_pipeline,
        "fetch_official_page",
        fail_seed_then_fetch_discovered,
    )
    result = research_pipeline.research_official_source(
        "example-topic",
        "Summarize official pricing evidence.",
        "https://example.com/pricing",
        ["example.com"],
    )
    assert captured["seed_urls"] == []
    assert [item["source_url"] for item in result["sources"]] == [
        "https://publisher.example/research"
    ]
    assert len(fetch_calls) == 1
    assert len(research_calls) == 1


def test_transient_source_timeout_is_retried_with_bounded_attempts(tmp_path, monkeypatch):
    _, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    original_fetch = research_pipeline.fetch_official_page
    attempts = {"count": 0}
    delays = []

    def timeout_twice(url, approved_domains):
        attempts["count"] += 1
        if attempts["count"] < 3:
            raise TimeoutError("temporary read timeout")
        return original_fetch(url, approved_domains)

    monkeypatch.setattr(research_pipeline, "fetch_official_page", timeout_twice)
    monkeypatch.setattr(research_pipeline.time, "sleep", delays.append)
    result = research_pipeline.research_official_source(
        "transient-timeout-topic",
        "Summarize official pricing.",
        "https://example.com/pricing",
        ["example.com"],
    )

    assert len(result["sources"]) == 1
    assert attempts["count"] == research_pipeline.MAX_SOURCE_FETCH_ATTEMPTS
    assert delays == [0.5, 1.0]
    assert len(fetch_calls) == 1
    assert len(research_calls) == 1


def test_source_retry_classifier_retries_transient_but_not_permanent_http_errors():
    from urllib.error import HTTPError, URLError
    import socket

    assert research_pipeline._is_retryable_source_error(TimeoutError())
    assert research_pipeline._is_retryable_source_error(
        HTTPError("https://example.com", 503, "unavailable", {}, None)
    )
    assert research_pipeline._is_retryable_source_error(
        URLError(socket.timeout("timed out"))
    )
    assert not research_pipeline._is_retryable_source_error(
        HTTPError("https://example.com", 403, "forbidden", {}, None)
    )
    assert not research_pipeline._is_retryable_source_error(
        HTTPError("https://example.com", 404, "not found", {}, None)
    )


def test_discovery_failure_does_not_discard_one_verified_source(tmp_path, monkeypatch):
    _, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    from src import source_discovery

    policy = {
        "version": 99, "topic_class": "test_market",
        "minimum_sources": 1, "minimum_domains": 1,
        "minimum_independent_domains": 0,
        "target_sources": 5, "target_domains": 3,
        "target_independent_domains": 2, "maximum_sources": 10,
        "rationale": "Broader discovery is preferred, not mandatory.",
        "decision_rule": "One verified source is the floor; claims must remain narrow.",
    }
    monkeypatch.setattr(
        research_pipeline, "build_research_policy",
        lambda title="", prompt="": policy,
    )

    def failed_discovery(**kwargs):
        raise TimeoutError("Grounded search timed out")

    monkeypatch.setattr(
        source_discovery, "discover_official_source_urls", failed_discovery
    )
    result = research_pipeline.research_official_source(
        "discovery-outage-topic",
        "Research official SaaS pricing facts.",
        "https://example.com/pricing",
        ["example.com"],
    )

    assert len(result["sources"]) == 1
    assert result["sources"][0]["source_url"] == "https://example.com/pricing"
    assert result["research_policy"]["minimum_sources"] == 1
    assert len(fetch_calls) == 1
    assert len(research_calls) == 1


def test_insufficient_research_evidence_exposes_structured_diagnostics(tmp_path, monkeypatch):
    _, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    strict_policy = {
        "version": 99,
        "topic_class": "test_market",
        "minimum_sources": 2,
        "minimum_domains": 2,
        "minimum_independent_domains": 1,
        "target_sources": 2,
        "target_domains": 2,
        "target_independent_domains": 1,
        "maximum_sources": 10,
        "rationale": "Test-only stricter evidence floor.",
        "decision_rule": "Do not draft until evidence floors pass.",
    }
    monkeypatch.setattr(
        research_pipeline,
        "build_research_policy",
        lambda title="", prompt="": strict_policy,
    )
    with pytest.raises(research_pipeline.InsufficientResearchEvidenceError) as caught:
        research_pipeline.research_official_source(
            "example-topic",
            "Research pricing",
            "https://example.com/pricing",
            ["example.com"],
            vendor_domains=["example.com"],
        )
    diagnostics = caught.value.diagnostics
    assert diagnostics["required_sources"] == 2
    assert diagnostics["actual_sources"] == 1
    assert diagnostics["required_independent_domains"] == 1
    assert diagnostics["actual_independent_domains"] == 0
    assert diagnostics["source_inventory"][0]["source_role"] == "vendor_primary"
    assert len(fetch_calls) == 1
    assert research_calls == []


def test_changed_vendor_domains_runs_research_again(tmp_path, monkeypatch):
    _, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    approved = ["example.com", "other.example"]

    first = research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        approved,
        vendor_domains=["example.com"],
    )
    assert first["sources"][0]["source_role"] == "vendor_primary"

    second = research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        approved,
        vendor_domains=["other.example"],
    )
    assert second["sources"][0]["source_role"] == "unclassified_publisher"
    assert len(fetch_calls) == 2
    assert len(research_calls) == 2


def test_cache_with_old_source_role_version_is_refreshed(tmp_path, monkeypatch):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    first = research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    )
    first["source_role_version"] = 0
    (cache_dir / "example-topic.json").write_text(
        json.dumps(first), encoding="utf-8"
    )
    research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    )
    assert len(fetch_calls) == 2
    assert len(research_calls) == 2


def test_cache_without_vendor_role_metadata_is_refreshed(tmp_path, monkeypatch):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    first = research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    )
    first.pop("vendor_domains")
    (cache_dir / "example-topic.json").write_text(
        json.dumps(first), encoding="utf-8"
    )
    research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    )
    assert len(fetch_calls) == 2
    assert len(research_calls) == 2


def test_allowed_independent_seed_is_not_misclassified_as_vendor_primary(tmp_path, monkeypatch):
    setup_research_mocks(tmp_path, monkeypatch)
    result = research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com", "techcrunch.com"],
        additional_source_urls=["https://techcrunch.com/pricing-study"],
        vendor_domains=["example.com"],
    )
    assert result["sources"][0]["source_role"] == "vendor_primary"
    assert result["sources"][1]["source_role"] == "industry_reporting"
    assert result["vendor_domains"] == ["example.com"]


def test_expired_cache_runs_research_again(tmp_path, monkeypatch):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(
        tmp_path,
        monkeypatch,
    )

    first = research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    )

    first["checked_at"] = (
        datetime.now(timezone.utc) - timedelta(hours=25)
    ).isoformat()

    (cache_dir / "example-topic.json").write_text(
        json.dumps(first),
        encoding="utf-8",
    )

    research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    )

    assert len(fetch_calls) == 2
    assert len(research_calls) == 2


def test_redirected_source_cache_is_reused(tmp_path, monkeypatch):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(
        tmp_path,
        monkeypatch,
    )

    final_url = "https://docs.example.com/pricing"

    def fake_redirect_fetch(url, approved_domains):
        fetch_calls.append((url, approved_domains))
        return {
            "source_url": final_url,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "content": "Official redirected pricing information. The Starter plan costs $20 per month.",
        }

    monkeypatch.setattr(
        research_pipeline,
        "fetch_official_page",
        fake_redirect_fetch,
    )

    first = research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com", "docs.example.com"],
    )

    second = research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com", "docs.example.com"],
    )

    assert first["requested_source_url"] == "https://example.com/pricing"
    assert first["source_url"] == final_url
    assert second == first
    assert len(fetch_calls) == 1
    assert len(research_calls) == 1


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
            topic_id,
            "Research pricing",
            "https://example.com/pricing",
            ["example.com"],
        )


def test_invalid_cache_json_stops_safely(tmp_path, monkeypatch):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(
        tmp_path,
        monkeypatch,
    )

    cache_dir.mkdir(parents=True)
    (cache_dir / "example-topic.json").write_text(
        "{invalid json",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="cache is invalid"):
        research_pipeline.research_official_source(
            "example-topic",
            "Research pricing",
            "https://example.com/pricing",
            ["example.com"],
        )

    assert fetch_calls == []
    assert research_calls == []


def test_incomplete_cache_stops_safely(tmp_path, monkeypatch):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(
        tmp_path,
        monkeypatch,
    )

    cache_dir.mkdir(parents=True)
    (cache_dir / "example-topic.json").write_text(
        json.dumps({"topic_id": "example-topic"}),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="missing required information"):
        research_pipeline.research_official_source(
            "example-topic",
            "Research pricing",
            "https://example.com/pricing",
            ["example.com"],
        )

    assert fetch_calls == []
    assert research_calls == []


def test_invalid_cache_timestamp_is_refreshed_safely(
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

    cache_file = cache_dir / "example-topic.json"
    cached = json.loads(cache_file.read_text(encoding="utf-8"))
    cached["checked_at"] = "not-a-date"
    cache_file.write_text(json.dumps(cached), encoding="utf-8")

    result = research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    )

    assert result["checked_at"] != "not-a-date"
    assert len(fetch_calls) == 2
    assert len(research_calls) == 2


def test_cache_with_invalid_research_is_refreshed(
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

    cache_file = cache_dir / "example-topic.json"
    cached = json.loads(cache_file.read_text(encoding="utf-8"))
    cached["research"] = ""
    cache_file.write_text(json.dumps(cached), encoding="utf-8")

    result = research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    )

    assert "Decision: READY" in result["research"]
    assert len(fetch_calls) == 2
    assert len(research_calls) == 2


def test_cache_with_wrong_topic_id_is_not_reused(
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

    cache_file = cache_dir / "example-topic.json"
    cached = json.loads(cache_file.read_text(encoding="utf-8"))
    cached["topic_id"] = "another-topic"
    cache_file.write_text(json.dumps(cached), encoding="utf-8")

    research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    )

    assert len(fetch_calls) == 2
    assert len(research_calls) == 2


def test_cache_with_invalid_source_url_is_not_reused(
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

    cache_file = cache_dir / "example-topic.json"
    cached = json.loads(cache_file.read_text(encoding="utf-8"))
    cached["source_url"] = "http://untrusted.example/pricing"
    cache_file.write_text(json.dumps(cached), encoding="utf-8")

    research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    )

    assert len(fetch_calls) == 2
    assert len(research_calls) == 2


@pytest.mark.parametrize(
    "checked_at",
    [
        "",
        "not-a-date",
        "2026-12-05T12:00:00",
    ],
)
def test_invalid_source_timestamp_stops_safely(
    tmp_path,
    monkeypatch,
    checked_at,
):
    setup_research_mocks(tmp_path, monkeypatch)

    def invalid_fetch(url, approved_domains):
        return {
            "source_url": url,
            "checked_at": checked_at,
            "content": "Official pricing information.",
        }

    monkeypatch.setattr(
        research_pipeline,
        "fetch_official_page",
        invalid_fetch,
    )

    with pytest.raises(ValueError, match="invalid content"):
        research_pipeline.research_official_source(
            "example-topic",
            "Research pricing",
            "https://example.com/pricing",
            ["example.com"],
        )


def test_invalid_source_url_stops_safely(tmp_path, monkeypatch):
    setup_research_mocks(tmp_path, monkeypatch)

    def invalid_fetch(url, approved_domains):
        return {
            "source_url": "http://untrusted.example/pricing",
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "content": "Official pricing information.",
        }

    monkeypatch.setattr(
        research_pipeline,
        "fetch_official_page",
        invalid_fetch,
    )

    with pytest.raises(ValueError, match="invalid content"):
        research_pipeline.research_official_source(
            "example-topic",
            "Research pricing",
            "https://example.com/pricing",
            ["example.com"],
        )


def test_oversized_research_is_rejected_and_not_cached(
    tmp_path,
    monkeypatch,
):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(
        tmp_path,
        monkeypatch,
    )

    def oversized_research(prompt, source_content=""):
        research_calls.append(prompt)
        return {
            "research": "x" * (
                research_pipeline.MAX_RESEARCH_CONTENT + 1
            ),
            "model": "test-model",
        }

    monkeypatch.setattr(
        research_pipeline,
        "research",
        oversized_research,
    )

    with pytest.raises(ValueError, match="invalid result"):
        research_pipeline.research_official_source(
            "example-topic",
            "Research pricing",
            "https://example.com/pricing",
            ["example.com"],
        )

    assert len(fetch_calls) == 1
    assert len(research_calls) == 1
    assert not (cache_dir / "example-topic.json").exists()


def test_oversized_cache_stops_safely(tmp_path, monkeypatch):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(
        tmp_path,
        monkeypatch,
    )

    cache_dir.mkdir(parents=True)
    cache_file = cache_dir / "example-topic.json"
    cache_file.write_text(
        " " * (research_pipeline.MAX_CACHE_BYTES + 1),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="cache exceeds the size limit"):
        research_pipeline.research_official_source(
            "example-topic",
            "Research pricing",
            "https://example.com/pricing",
            ["example.com"],
        )

    assert fetch_calls == []
    assert research_calls == []


@pytest.mark.parametrize(
    "source_url",
    [
        "http://example.com/pricing",
        "https://user:pass@example.com/pricing",
        "https://example.com:8443/pricing",
        "not-a-url",
    ],
)
def test_invalid_requested_source_url_is_rejected(
    tmp_path,
    monkeypatch,
    source_url,
):
    setup_research_mocks(tmp_path, monkeypatch)

    with pytest.raises(ValueError, match="HTTPS source URL"):
        research_pipeline.research_official_source(
            "example-topic",
            "Research pricing",
            source_url,
            ["example.com"],
        )




def test_oversized_official_source_is_rejected_without_truncation_or_research(
    tmp_path,
    monkeypatch,
):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(
        tmp_path,
        monkeypatch,
    )

    def oversized_fetch(url, approved_domains):
        fetch_calls.append((url, approved_domains))
        return {
            "source_url": url,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "content": "x" * (research_pipeline.MAX_SOURCE_CONTENT + 1),
        }

    monkeypatch.setattr(
        research_pipeline,
        "fetch_official_page",
        oversized_fetch,
    )

    with pytest.raises(ValueError, match="exceeds the allowed evidence limit"):
        research_pipeline.research_official_source(
            "example-topic",
            "Research pricing",
            "https://example.com/pricing",
            ["example.com"],
        )

    assert len(fetch_calls) == 1
    assert research_calls == []
    assert not (cache_dir / "example-topic.json").exists()


def test_cache_with_nonstandard_json_constant_stops_safely(
    tmp_path,
    monkeypatch,
):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(
        tmp_path,
        monkeypatch,
    )

    cache_dir.mkdir(parents=True)
    (cache_dir / "example-topic.json").write_text(
        '{"version": NaN}',
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="cache is invalid"):
        research_pipeline.research_official_source(
            "example-topic",
            "Research pricing",
            "https://example.com/pricing",
            ["example.com"],
        )

    assert fetch_calls == []
    assert research_calls == []


def test_cache_reader_enforces_limit_while_reading(
    tmp_path,
    monkeypatch,
):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(
        tmp_path,
        monkeypatch,
    )

    cache_dir.mkdir(parents=True)
    cache_file = cache_dir / "example-topic.json"
    cache_file.write_bytes(b" " * (research_pipeline.MAX_CACHE_BYTES + 1))

    with pytest.raises(ValueError, match="cache exceeds the size limit"):
        research_pipeline.research_official_source(
            "example-topic",
            "Research pricing",
            "https://example.com/pricing",
            ["example.com"],
        )

    assert fetch_calls == []
    assert research_calls == []



def test_multiple_official_sources_are_fetched_and_cached(tmp_path, monkeypatch):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(
        tmp_path, monkeypatch
    )

    result = research_pipeline.research_official_source(
        "example-topic",
        "Compare the official pricing and feature limitations.",
        "https://example.com/pricing",
        ["example.com"],
        additional_source_urls=["https://example.com/features"],
    )

    assert len(fetch_calls) == 2
    assert len(research_calls) == 1
    assert len(result["sources"]) == 2
    assert result["requested_source_urls"] == [
        "https://example.com/pricing",
        "https://example.com/features",
    ]
    assert "VERIFIED SOURCE 1:" in result["source_content"]
    assert "VERIFIED SOURCE 2:" in result["source_content"]
    assert result["source_content_length"] == len(result["source_content"])

    cached = research_pipeline.research_official_source(
        "example-topic",
        "Compare the official pricing and feature limitations.",
        "https://example.com/pricing",
        ["example.com"],
        additional_source_urls=["https://example.com/features"],
    )
    assert cached == result
    assert len(fetch_calls) == 2
    assert len(research_calls) == 1


def test_changing_additional_sources_invalidates_research_cache(
    tmp_path, monkeypatch
):
    _, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)

    research_pipeline.research_official_source(
        "example-topic",
        "Research pricing.",
        "https://example.com/pricing",
        ["example.com"],
        additional_source_urls=["https://example.com/features"],
    )
    research_pipeline.research_official_source(
        "example-topic",
        "Research pricing.",
        "https://example.com/pricing",
        ["example.com"],
        additional_source_urls=["https://example.com/limits"],
    )

    assert len(fetch_calls) == 4
    assert len(research_calls) == 2


def test_additional_source_from_new_publisher_is_allowed_after_https_safety_checks(
    tmp_path, monkeypatch
):
    _, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)

    research_pipeline.research_official_source(
        "example-topic",
        "Research pricing.",
        "https://example.com/pricing",
        ["example.com"],
        additional_source_urls=["https://new-publisher.example.net/pricing"],
    )

    assert len(fetch_calls) == 2
    assert len(research_calls) == 1


def test_duplicate_additional_source_urls_are_rejected(tmp_path, monkeypatch):
    _, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)

    with pytest.raises(ValueError, match="Additional official source URLs"):
        research_pipeline.research_official_source(
            "example-topic",
            "Research pricing.",
            "https://example.com/pricing",
            ["example.com"],
            additional_source_urls=["https://example.com/pricing"],
        )

    assert fetch_calls == []
    assert research_calls == []


def test_research_hold_decision_blocks_drafting_and_is_not_cached(tmp_path, monkeypatch):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)

    def hold_research(prompt, source_content=""):
        research_calls.append(prompt)
        return {
            "research": (
                "## Research Readiness\nDecision: HOLD\n"
                "Core questions covered: basic plan names.\n"
                "Critical gaps: billing terms and feature entitlements are missing."
            ),
            "model": "test-model",
        }

    monkeypatch.setattr(research_pipeline, "research", hold_research)
    with pytest.raises(ValueError, match="recommends HOLD"):
        research_pipeline.research_official_source(
            "hold-topic", "Research official pricing.",
            "https://example.com/pricing", ["example.com"],
        )

    assert len(fetch_calls) == 1
    assert len(research_calls) == 1
    assert not (cache_dir / "hold-topic.json").exists()


def test_research_readiness_requires_explicit_complete_decision():
    with pytest.raises(ValueError, match="missing its required"):
        research_pipeline.validate_research_readiness("Only a short summary.")

    with pytest.raises(ValueError, match="missing core coverage"):
        research_pipeline.validate_research_readiness(
            "## Research Readiness\nDecision: READY"
        )


def test_research_readiness_accepts_narrow_scope_with_noncritical_missing_topics():
    brief = (
        "## Missing Information\n"
        "Annual billing, discounts, and enterprise contract details are outside "
        "the supported scope and require additional sources.\n"
        "## Research Readiness\n"
        "Decision: READY\n"
        "Core questions covered: documented SaaS pricing model and packaging patterns.\n"
        "Critical gaps: none"
    )
    result = research_pipeline.validate_research_readiness(brief)
    assert result["decision"] == "READY"
    assert "documented SaaS pricing model" in result["core_questions_covered"]


def test_research_readiness_allows_ready_brief_with_out_of_scope_gaps():
    brief = (
        "## Research Readiness\nDecision: READY\n"
        "Core questions covered: pricing and plans.\n"
        "Critical gaps: annual billing conditions are not stated."
    )
    result = research_pipeline.validate_research_readiness(brief)
    assert result["decision"] == "READY"
    assert "annual billing conditions" in result["critical_gaps"]


def test_claim_evidence_map_checks_exact_quotes_and_source_urls():
    source = [{"source_url": "https://example.com/pricing", "content": "The Starter plan costs $20 per month."}]
    brief = (
        "## Claim-Level Evidence Map\nClaim: Starter costs $20 monthly.\n"
        "Source URL: https://example.com/pricing\n"
        "Exact quotation: The Starter plan costs $20 per month.\n"
        "Qualification: Monthly price.\nEvidence status: DIRECT\n"
    )
    assert research_pipeline.validate_claim_evidence_map(brief, source)[0]["evidence_status"] == "DIRECT"
    with pytest.raises(ValueError, match="does not match"):
        research_pipeline.validate_claim_evidence_map(brief.replace("$20", "$25"), source)
    with pytest.raises(ValueError, match="not fetched"):
        research_pipeline.validate_claim_evidence_map(brief.replace("https://example.com", "https://evil.example"), source)


def test_claim_evidence_map_rejects_html_and_typographic_quote_normalization():
    source = [{
        "source_url": "https://example.com/pricing",
        "content": "The Starter plan costs $20&nbsp;per month — billed annually.",
    }]
    brief = (
        "## Claim-Level Evidence Map\nClaim: Starter costs $20 monthly.\n"
        "Source URL: https://example.com/pricing\n"
        "Exact quotation: The Starter plan costs $20 per month - billed annually.\n"
        "Qualification: Annual billing.\nEvidence status: DIRECT\n"
    )
    with pytest.raises(ValueError, match="does not match"):
        research_pipeline.validate_claim_evidence_map(brief, source)


@pytest.mark.parametrize(
    "changed_quote",
    [
        "the Starter plan costs $20 per month.",
        "The Starter plan costs $20 per month",
        "The Starter plan costs $20  per month.",
        "The Starter plan costs $20 per month!",
    ],
)
def test_claim_evidence_map_rejects_any_character_difference(changed_quote):
    source = [{
        "source_url": "https://example.com/pricing",
        "content": "The Starter plan costs $20 per month.",
    }]
    brief = (
        "## Claim-Level Evidence Map\nClaim: Starter costs $20 monthly.\n"
        "Source URL: https://example.com/pricing\n"
        f"Exact quotation: {changed_quote}\n"
        "Qualification: Monthly price.\nEvidence status: DIRECT\n"
    )
    with pytest.raises(ValueError, match="does not match"):
        research_pipeline.validate_claim_evidence_map(brief, source)


def test_claim_evidence_map_still_rejects_substantively_inaccurate_quotes():
    source = [{
        "source_url": "https://example.com/pricing",
        "content": "The Starter plan costs $20 per month.",
    }]
    brief = (
        "## Claim-Level Evidence Map\nClaim: Starter costs $25 monthly.\n"
        "Source URL: https://example.com/pricing\n"
        "Exact quotation: The Starter plan costs $25 per month.\n"
        "Qualification: Monthly price.\nEvidence status: DIRECT\n"
    )
    with pytest.raises(ValueError, match="does not match"):
        research_pipeline.validate_claim_evidence_map(brief, source)


def test_research_retries_once_when_model_quote_is_not_verbatim(tmp_path, monkeypatch):
    _, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    valid_research = research_pipeline.research
    first_result = valid_research(
        "initial",
        source_content=(
            "VERIFIED SOURCE 1: https://example.com/pricing\n"
            "Official pricing information. The Starter plan costs $20 per month."
        ),
    )
    first_result["research"] = first_result["research"].replace(
        "Exact quotation: The Starter plan costs $20 per month.",
        "Exact quotation: The Starter plan costs $25 per month.",
    )
    responses = [first_result]
    attempt_prompts = []

    def research_with_one_repair(prompt, source_content=""):
        attempt_prompts.append(prompt)
        if responses:
            return responses.pop(0)
        return valid_research(prompt, source_content=source_content)

    monkeypatch.setattr(research_pipeline, "research", research_with_one_repair)
    result = research_pipeline.research_official_source(
        "quote-repair-topic",
        "Research official pricing.",
        "https://example.com/pricing",
        ["example.com"],
    )

    assert len(attempt_prompts) == 2
    assert "BOUNDED CLAIM-QUOTE REPAIR" in attempt_prompts[1]
    assert "https://example.com/pricing" in attempt_prompts[1]
    assert "The Starter plan costs $25 per month." in attempt_prompts[1]
    assert "do not keep it DIRECT" in attempt_prompts[1]
    assert result["claim_evidence_map"][0]["evidence_status"] == "DIRECT"
    assert result["claim_evidence_map"][0]["quote"] == "The Starter plan costs $20 per month."
    assert len(fetch_calls) == 1


def test_quote_repair_merges_only_claim_and_preserves_validated_readiness(
    tmp_path, monkeypatch
):
    _, fetch_calls, _ = setup_research_mocks(tmp_path, monkeypatch)
    valid_research = research_pipeline.research
    initial = valid_research(
        "initial",
        source_content=(
            "VERIFIED SOURCE 1: https://example.com/pricing\n"
            "Official pricing information. The Starter plan costs $20 per month."
        ),
    )
    invalid = dict(initial)
    invalid["research"] = initial["research"].replace(
        "Exact quotation: The Starter plan costs $20 per month.",
        "Exact quotation: The Starter plan costs $25 per month.",
    )
    # A focused repair may return only the corrected evidence entry. The
    # pipeline must merge it into the already validated brief, not require
    # Gemini to regenerate unrelated sections or the readiness decision.
    repair_only = {
        "research": (
            "## Claim-Level Evidence Map\n"
            "Claim: The Starter plan costs $20 per month.\n"
            "Source URL: https://example.com/pricing\n"
            "Exact quotation: The Starter plan costs $20 per month.\n"
            "Qualification: Monthly price as stated.\n"
            "Evidence status: DIRECT\n"
        ),
        "model": "repair-model",
    }
    responses = [invalid, repair_only]
    prompts = []

    def research_with_focused_repair(prompt, source_content=""):
        prompts.append(prompt)
        return responses.pop(0)

    monkeypatch.setattr(research_pipeline, "research", research_with_focused_repair)
    result = research_pipeline.research_official_source(
        "quote-repair-preserve-readiness",
        "Research official pricing.",
        "https://example.com/pricing",
        ["example.com"],
    )

    assert len(prompts) == 2
    assert result["research_readiness"]["decision"] == "READY"
    assert "## Research Readiness" in result["research"]
    assert result["model"] == "repair-model"
    assert result["claim_evidence_map"][0]["quote"] == (
        "The Starter plan costs $20 per month."
    )
    assert "## Source-Based Findings" in result["research"]
    assert len(fetch_calls) == 1


def test_research_allows_two_bounded_quote_repairs_for_separate_mismatches(
    tmp_path, monkeypatch
):
    _, fetch_calls, _ = setup_research_mocks(tmp_path, monkeypatch)
    valid_research = research_pipeline.research
    base = valid_research(
        "initial",
        source_content=(
            "VERIFIED SOURCE 1: https://example.com/pricing\n"
            "Official pricing information. The Starter plan costs $20 per month."
        ),
    )
    invalid_one = dict(base)
    invalid_one["research"] = base["research"].replace(
        "Exact quotation: The Starter plan costs $20 per month.",
        "Exact quotation: The Starter plan costs $25 per month.",
    )
    invalid_two = dict(base)
    invalid_two["research"] = base["research"].replace(
        "Exact quotation: The Starter plan costs $20 per month.",
        "Exact quotation: The Starter plan costs $30 per month.",
    )
    responses = [invalid_one, invalid_two, base]
    prompts = []

    def research_with_two_repairs(prompt, source_content=""):
        prompts.append(prompt)
        return responses.pop(0)

    monkeypatch.setattr(research_pipeline, "research", research_with_two_repairs)
    result = research_pipeline.research_official_source(
        "two-quote-repair-topic",
        "Research official pricing.",
        "https://example.com/pricing",
        ["example.com"],
    )

    assert len(prompts) == 3
    assert "BOUNDED CLAIM-QUOTE REPAIR (1/2)" in prompts[1]
    assert "BOUNDED CLAIM-QUOTE REPAIR (2/2)" in prompts[2]
    assert result["claim_evidence_map"][0]["quote"] == (
        "The Starter plan costs $20 per month."
    )
    assert len(fetch_calls) == 1


def test_claim_evidence_map_requires_direct_evidence():
    brief = (
        "## Claim-Level Evidence Map\nClaim: Billing is unclear.\n"
        "Source URL: https://example.com/pricing\nExact quotation: none\n"
        "Qualification: Not stated.\nEvidence status: ABSENT\n"
    )
    source = [{"source_url": "https://example.com/pricing", "content": "Official pricing information."}]
    with pytest.raises(ValueError, match="no directly verified"):
        research_pipeline.validate_claim_evidence_map(brief, source)


def test_research_record_uses_chronologically_latest_source_timestamp(
    tmp_path,
    monkeypatch,
):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(
        tmp_path,
        monkeypatch,
    )
    timestamps = {
        "https://example.com/pricing": "2026-12-11T23:30:00-06:00",
        "https://example.com/features": "2026-12-12T00:00:00+00:00",
    }

    def fetch_with_different_offsets(url, approved_domains):
        fetch_calls.append((url, approved_domains))
        return {
            "source_url": url,
            "checked_at": timestamps[url],
            "content": "Official pricing information. The Starter plan costs $20 per month.",
        }

    monkeypatch.setattr(
        research_pipeline,
        "fetch_official_page",
        fetch_with_different_offsets,
    )

    result = research_pipeline.research_official_source(
        "timezone-topic",
        "Research official pricing.",
        "https://example.com/pricing",
        ["example.com"],
        additional_source_urls=["https://example.com/features"],
    )

    expected_latest = datetime(
        2026, 12, 12, 5, 30, tzinfo=timezone.utc
    )
    actual_latest = datetime.fromisoformat(
        result["checked_at"].replace("Z", "+00:00")
    )

    assert actual_latest == expected_latest
    assert result["checked_at"].endswith("+00:00")
    assert len(fetch_calls) == 2
    assert len(research_calls) == 1



def test_cache_rejects_publisher_date_signal_marked_verified(tmp_path, monkeypatch):
    cache_dir, _, _ = setup_research_mocks(tmp_path, monkeypatch)
    first = research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    )
    first["sources"][0]["publisher_date_signals_verified"] = True

    assert research_pipeline.validate_cache_record(
        first,
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    ) is False


def test_cache_rejects_malformed_publisher_date_signal(tmp_path, monkeypatch):
    cache_dir, _, _ = setup_research_mocks(tmp_path, monkeypatch)
    first = research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    )
    first["sources"][0]["publisher_date_signals"][0]["verification_status"] = "verified"

    assert research_pipeline.validate_cache_record(
        first,
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    ) is False


def test_research_hold_error_reports_bounded_critical_gaps():
    brief = (
        "## Research Readiness\nDecision: HOLD\n"
        "Core questions covered: plan names.\n"
        "Critical gaps: Billing terms and plan entitlements are not established.\n"
    )
    with pytest.raises(ValueError, match="Critical gaps: Billing terms and plan entitlements"):
        research_pipeline.validate_research_readiness(brief)


def test_research_hold_error_bounds_and_sanitizes_critical_gaps():
    gaps = "Missing terms " + ("x" * 1000) + "\nunsafe"
    brief = (
        "## Research Readiness\nDecision: HOLD\n"
        "Core questions covered: plan names.\n"
        f"Critical gaps: {gaps}\n"
    )
    with pytest.raises(ValueError) as error:
        research_pipeline.validate_research_readiness(brief)
    message = str(error.value)
    assert len(message) < 600
    assert "\nunsafe" not in message



def test_one_seed_discovers_and_fetches_five_pages_before_research(
    tmp_path, monkeypatch
):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    from src.research_policy import build_research_policy
    monkeypatch.setattr(research_pipeline, "build_research_policy", build_research_policy)
    from src import research_guardrails
    monkeypatch.setattr(research_pipeline, "MIN_RESEARCH_SOURCES", 5)
    monkeypatch.setattr(research_guardrails, "MIN_RESEARCH_SOURCES", 5)
    urls = [
        "https://example.com/pricing",
        "https://techcrunch.com/2026/saas-pricing-models",
        "https://g2.com/categories/saas-pricing/reviews",
        "https://mckinsey.com/featured-insights/charts/ai-adjusts-the-software-bill",
        "https://sbigrowth.com/2025/saas-pricing-benchmarks",
    ]
    monkeypatch.setattr(
        "src.source_discovery.discover_official_source_urls",
        lambda **kwargs: urls,
    )

    def unique_fetch(url, approved_domains):
        fetch_calls.append((url, approved_domains))
        return {
            "source_url": url,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "publisher_date_signals": [],
            "publisher_date_signals_verified": False,
            "content": (
                "The Starter plan costs $20 per month. "
                f"Distinct supporting page identifier {url.rsplit('/', 1)[-1]}."
                if "example.com" in url
                else (
                    "Independent industry reporting examines subscription software firms "
                    "moving toward consumption billing as product usage and customer "
                    "acquisition economics change."
                    if "techcrunch.com" in url
                    else (
                        "Customer review analysis compares buyer feedback on tiered "
                        "packaging, annual contracts, seat minimums, and perceived value."
                        if "g2.com" in url
                        else (
                            "Management research examines enterprise software monetization, "
                            "AI-driven pricing changes, and outcome-based purchasing."
                            if "mckinsey.com" in url
                            else "Industry survey evidence compares pricing strategy choices, "
                                 "revenue models, and monetization practices across SaaS firms."
                        )
                    )
                )
            ),
        }

    monkeypatch.setattr(research_pipeline, "fetch_official_page", unique_fetch)
    result = research_pipeline.research_official_source(
        "five-source-topic",
        "Research official pricing.",
        urls[0],
        ["example.com"],
    )

    assert len(fetch_calls) == 5
    assert len(research_calls) == 1
    assert "SAFEGUARD-GUIDED RESEARCH BLUEPRINT" in research_calls[0]
    assert "BEGIN DETERMINISTIC SOURCE SAFEGUARD REPORT" in research_calls[0]
    assert "TOPIC-ADAPTIVE EVIDENCE POLICY" in research_calls[0]
    assert len(result["sources"]) == 5
    assert result["source_discovery"]["used_google_search"] is True
    assert result["source_discovery"]["additional_candidates_selected"] == 4
    assert result["source_discovery"]["target_met"] is True
    assert len(result["requested_source_urls"]) == 5
    assert (cache_dir / "five-source-topic.json").exists()

    second = research_pipeline.research_official_source(
        "five-source-topic",
        "Research official pricing.",
        urls[0],
        ["example.com"],
    )
    assert second == result
    assert len(fetch_calls) == 5
    assert len(research_calls) == 1


@pytest.mark.parametrize("successful_pages", [1, 2, 3, 4])
def test_partial_source_failures_do_not_block_research_when_one_good_page_remains(
    tmp_path, monkeypatch, successful_pages
):
    _, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    from src.research_policy import build_research_policy
    monkeypatch.setattr(research_pipeline, "build_research_policy", build_research_policy)
    urls = [f"https://example.com/page-{index}" for index in range(5)]
    urls[0] = "https://example.com/pricing"
    monkeypatch.setattr(
        "src.source_discovery.discover_official_source_urls",
        lambda **kwargs: urls,
    )

    def partial_fetch(url, approved_domains):
        fetch_calls.append((url, approved_domains))
        index = urls.index(url)
        if index >= successful_pages:
            raise OSError("source unavailable")
        return {
            "source_url": url,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "publisher_date_signals": [],
            "publisher_date_signals_verified": False,
            "content": (
                f"Unique official page evidence {index}. "
                "The Starter plan costs $20 per month."
            ),
        }

    monkeypatch.setattr(research_pipeline, "fetch_official_page", partial_fetch)
    result = research_pipeline.research_official_source(
        "partial-source-topic",
        "Research current CRM pricing and plans.",
        urls[0],
        ["example.com"],
        vendor_domains=[],
    )

    assert len(fetch_calls) == 5
    assert len(result["sources"]) == successful_pages
    assert len(research_calls) == 1
    assert result["research_policy"]["minimum_sources"] == 1



def test_five_seed_urls_still_search_for_cross_publisher_context(
    tmp_path, monkeypatch
):
    _, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    from src.research_policy import build_research_policy
    monkeypatch.setattr(research_pipeline, "build_research_policy", build_research_policy)
    from src import research_guardrails

    monkeypatch.setattr(research_pipeline, "MIN_RESEARCH_SOURCES", 5)
    monkeypatch.setattr(research_guardrails, "MIN_RESEARCH_SOURCES", 5)
    urls = [f"https://example.com/pricing/page-{index}" for index in range(5)]
    urls[0] = "https://example.com/pricing"

    monkeypatch.setattr(
        "src.source_discovery.discover_official_source_urls",
        lambda **kwargs: list(kwargs["seed_urls"]) + [
            "https://techcrunch.com/2026/saas-pricing-models",
            "https://g2.com/categories/saas-pricing/reviews",
            "https://mckinsey.com/featured-insights/charts/ai-adjusts-the-software-bill",
            "https://sbigrowth.com/2025/saas-pricing-benchmarks",
        ],
    )

    def unique_fetch(url, approved_domains):
        fetch_calls.append((url, approved_domains))
        return {
            "source_url": url,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "publisher_date_signals": [],
            "publisher_date_signals_verified": False,
            "content": (
                "The Starter plan costs $20 per month. "
                f"Distinct supporting page identifier {url.rsplit('/', 1)[-1]}."
                if "example.com" in url
                else (
                    "Independent industry reporting examines subscription software firms "
                    "moving toward consumption billing as product usage and customer "
                    "acquisition economics change."
                    if "techcrunch.com" in url
                    else (
                        "Customer review analysis compares buyer feedback on tiered "
                        "packaging, annual contracts, seat minimums, and perceived value."
                        if "g2.com" in url
                        else (
                            "Management research examines enterprise software monetization, "
                            "AI-driven pricing changes, and outcome-based purchasing."
                            if "mckinsey.com" in url
                            else "Industry survey evidence compares pricing strategy choices, "
                                 "revenue models, and monetization practices across SaaS firms."
                        )
                    )
                )
            ),
        }

    monkeypatch.setattr(research_pipeline, "fetch_official_page", unique_fetch)
    result = research_pipeline.research_official_source(
        "five-seed-success-topic",
        "Research official pricing.",
        urls[0],
        ["example.com"],
        additional_source_urls=urls[1:],
        vendor_domains=[],
    )

    assert len(result["sources"]) >= 7
    assert result["source_discovery"]["used_google_search"] is True
    assert result["source_discovery"]["target_met"] is True
    assert result["source_discovery"]["additional_candidates_attempted"] == 2
    assert result["source_discovery"]["additional_sources_accepted"] == 2
    assert distinct_source_domain_count(result["sources"]) >= 3
    assert distinct_independent_source_domain_count(result["sources"]) >= 2
    assert len(fetch_calls) == 7
    assert len(research_calls) == 1


def test_five_seed_urls_discover_replacements_after_fetch_failures(
    tmp_path, monkeypatch
):
    _, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    from src.research_policy import build_research_policy
    monkeypatch.setattr(research_pipeline, "build_research_policy", build_research_policy)
    from src import research_guardrails

    monkeypatch.setattr(research_pipeline, "MIN_RESEARCH_SOURCES", 5)
    monkeypatch.setattr(research_guardrails, "MIN_RESEARCH_SOURCES", 5)
    seed_urls = [f"https://example.com/pricing/page-{index}" for index in range(5)]
    seed_urls[0] = "https://example.com/pricing"
    replacement_urls = [
        "https://techcrunch.com/2026/saas-pricing-models",
        "https://g2.com/categories/saas-pricing/reviews",
        "https://mckinsey.com/featured-insights/charts/ai-adjusts-the-software-bill",
    ]

    discovery_calls = []

    def discover(**kwargs):
        discovery_calls.append(kwargs)
        return list(kwargs["seed_urls"]) + replacement_urls

    monkeypatch.setattr(
        "src.source_discovery.discover_official_source_urls",
        discover,
    )

    def partial_fetch(url, approved_domains):
        fetch_calls.append((url, approved_domains))
        if url == seed_urls[2]:
            raise OSError("source temporarily unavailable")
        return {
            "source_url": url,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "publisher_date_signals": [],
            "publisher_date_signals_verified": False,
            "content": (
                "The Starter plan costs $20 per month. "
                f"Distinct supporting page identifier {url.rsplit('/', 1)[-1]}."
            ),
        }

    monkeypatch.setattr(research_pipeline, "fetch_official_page", partial_fetch)
    result = research_pipeline.research_official_source(
        "five-seed-replacement-topic",
        "Research official pricing.",
        seed_urls[0],
        ["example.com"],
        additional_source_urls=seed_urls[1:],
        vendor_domains=[],
    )

    assert len(discovery_calls) == 1
    assert len(result["sources"]) >= 5
    assert set(replacement_urls).intersection(set(result["source_urls"]))
    assert result["source_discovery"]["used_google_search"] is True
    assert result["source_discovery"]["additional_candidates_attempted"] == 2
    assert result["source_discovery"]["additional_sources_accepted"] >= 1
    assert len(fetch_calls) == 7
    assert len(research_calls) == 1


def test_cached_pricing_research_is_not_reused_for_customer_sentiment_policy(
    tmp_path, monkeypatch
):
    _, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    from src.research_policy import build_research_policy
    monkeypatch.setattr(research_pipeline, "build_research_policy", build_research_policy)

    research_pipeline.research_official_source(
        "adaptive-policy-topic",
        "Current Acme CRM pricing and plans.",
        "https://example.com/pricing",
        ["example.com"],
        additional_source_urls=["https://example.com/billing"],
    )
    assert len(fetch_calls) == 2

    discovered = [
        "https://g2.com/acme",
        "https://capterra.com/acme",
        "https://trustradius.com/acme",
    ]
    monkeypatch.setattr(
        "src.source_discovery.discover_official_source_urls",
        lambda **kwargs: list(kwargs["seed_urls"]) + discovered,
    )
    result = research_pipeline.research_official_source(
        "adaptive-policy-topic",
        "Customer reviews and satisfaction for Acme CRM.",
        "https://example.com/pricing",
        ["example.com"],
    )
    assert result["research_policy"]["topic_class"] == "customer_sentiment"
    assert len(result["sources"]) == 4
    assert len({item["source_url"].split("/")[2] for item in result["sources"]}) == 4
    assert len(fetch_calls) == 6
    assert len(research_calls) == 2



def test_cache_rejects_forged_independent_role_for_vendor_domain(tmp_path, monkeypatch):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
        vendor_domains=["example.com"],
    )
    cache_path = cache_dir / "example-topic.json"
    cached = json.loads(cache_path.read_text(encoding="utf-8"))
    cached["sources"][0]["source_role"] = "industry_reporting"
    cache_path.write_text(json.dumps(cached), encoding="utf-8")

    result = research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
        vendor_domains=["example.com"],
    )

    assert len(fetch_calls) == 2
    assert len(research_calls) == 2
    assert result["sources"][0]["source_role"] == "vendor_primary"



def test_approved_fetch_domains_do_not_automatically_become_vendor_identity(tmp_path, monkeypatch):
    setup_research_mocks(tmp_path, monkeypatch)
    result = research_pipeline.research_official_source(
        "separate-allowlist-and-vendor-identity",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com", "techcrunch.com"],
        additional_source_urls=["https://techcrunch.com/pricing-study"],
    )
    assert result["vendor_domains"] == []
    assert result["sources"][0]["source_role"] == "unclassified_publisher"
    assert result["sources"][1]["source_role"] == "industry_reporting"

def test_two_reputable_independent_sources_get_scoped_research_guidance(
    tmp_path, monkeypatch
):
    _, _, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    from src.research_policy import build_research_policy
    monkeypatch.setattr(research_pipeline, "build_research_policy", build_research_policy)
    result = research_pipeline.research_official_source(
        "two-source-topic",
        "Research SaaS pricing models.",
        "https://techcrunch.com/2026/saas-pricing-models",
        ["techcrunch.com", "venturebeat.com"],
        additional_source_urls=["https://venturebeat.com/2026/saas-pricing-models"],
        vendor_domains=[],
    )
    assert result["research_policy"]["minimum_sources"] == 1
    assert len(result["sources"]) == 2
    assert research_calls
    assert "Discovery targets are search goals, not minimum gates" in research_calls[0]
    assert "narrow the article to a useful supported scope" in research_calls[0]


def test_source_content_quality_rejects_browser_challenge_pages():
    challenge = (
        "Checking your browser before accessing this website. "
        "Please enable JavaScript and cookies to continue. "
    ) * 4
    assert research_pipeline.source_content_quality_problem(challenge)


def test_source_content_quality_accepts_short_substantive_official_text():
    content = (
        "The Starter plan costs $20 per month and includes project tracking, "
        "team collaboration, account administration, and customer support. "
        "Billing terms are displayed before checkout."
    )
    assert research_pipeline.source_content_quality_problem(content) is None


def test_source_content_quality_rejects_tiny_extractions():
    assert research_pipeline.source_content_quality_problem("Access denied") is not None


def test_source_content_quality_detects_challenge_split_across_lines():
    challenge = (
        "Checking\n your browser before accessing this website. "
        "Please enable\n JavaScript and cookies to continue."
    )
    assert research_pipeline.source_content_quality_problem(challenge) is not None

# Offline five-scenario reliability regression suite.
# These cases mock every network/model boundary; they never call Gemini or publish.

def _raise_discovery_error(**kwargs):
    raise RuntimeError("simulated search-provider outage")


def _set_higher_discovery_targets(monkeypatch, *, sources=2, domains=2):
    policy = dict(research_pipeline.build_research_policy())
    policy.update({
        "target_sources": sources,
        "target_domains": domains,
        "target_independent_domains": 0,
        "minimum_sources": 1,
        "minimum_domains": 1,
        "minimum_independent_domains": 0,
    })
    monkeypatch.setattr(
        research_pipeline,
        "build_research_policy",
        lambda title="", prompt="": policy,
    )
    return policy


def test_reliability_scenario_1_transient_timeout_recovers_offline(
    tmp_path, monkeypatch
):
    _, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    real_mock_fetch = research_pipeline.fetch_official_page
    attempts = []

    def timeout_then_recover(url, domains):
        attempts.append(url)
        if len(attempts) == 1:
            raise TimeoutError("simulated temporary timeout")
        return real_mock_fetch(url, domains)

    monkeypatch.setattr(research_pipeline, "fetch_official_page", timeout_then_recover)
    monkeypatch.setattr(research_pipeline.time, "sleep", lambda delay: None)

    result = research_pipeline.research_official_source(
        "reliability-timeout",
        "Research official software pricing.",
        "https://example.com/pricing",
        ["example.com"],
    )

    assert len(attempts) == 2
    assert len(fetch_calls) == 1  # recovered fetch reaches the original offline fixture
    assert result["research_readiness"]["decision"] == "READY"
    assert len(research_calls) == 1


def test_reliability_scenario_2_rejects_challenge_and_uses_replacement(
    tmp_path, monkeypatch
):
    setup_research_mocks(tmp_path, monkeypatch)
    original_fetch = research_pipeline.fetch_official_page
    seed_url = "https://example.com/pricing"
    replacement_url = "https://publisher.example/pricing-study"

    def challenge_seed_then_valid_replacement(url, domains):
        if url == seed_url:
            return {
                "source_url": url,
                "checked_at": datetime.now(timezone.utc).isoformat(),
                "publisher_date_signals": [],
                "publisher_date_signals_verified": False,
                "content": (
                    "Checking your browser. Please enable JavaScript and cookies "
                    "to continue. Access denied by automated security check."
                ),
            }
        return original_fetch(url, domains)

    monkeypatch.setattr(
        research_pipeline, "fetch_official_page", challenge_seed_then_valid_replacement
    )
    monkeypatch.setattr(
        "src.source_discovery.discover_official_source_urls",
        lambda **kwargs: [replacement_url],
    )

    result = research_pipeline.research_official_source(
        "reliability-replacement",
        "Research official software pricing.",
        seed_url,
        ["example.com"],
    )

    assert [item["source_url"] for item in result["sources"]] == [replacement_url]
    assert result["research_readiness"]["decision"] == "READY"


def test_reliability_scenario_3_discovery_outage_keeps_verified_seed(
    tmp_path, monkeypatch
):
    setup_research_mocks(tmp_path, monkeypatch)
    policy = _set_higher_discovery_targets(monkeypatch, sources=2, domains=2)
    monkeypatch.setattr(
        "src.source_discovery.discover_official_source_urls",
        _raise_discovery_error,
    )

    result = research_pipeline.research_official_source(
        "reliability-discovery-outage",
        "Research official software pricing.",
        "https://example.com/pricing",
        ["example.com"],
    )

    assert len(result["sources"]) == policy["minimum_sources"] == 1
    assert result["source_discovery"]["fallback_used"] is True
    assert result["research_readiness"]["decision"] == "READY"


def test_reliability_scenario_4_one_strong_source_supports_narrow_scope(
    tmp_path, monkeypatch
):
    setup_research_mocks(tmp_path, monkeypatch)
    policy = _set_higher_discovery_targets(monkeypatch, sources=4, domains=3)
    monkeypatch.setattr(
        "src.source_discovery.discover_official_source_urls",
        lambda **kwargs: [],
    )
    captured_prompts = []
    original_research = research_pipeline.research

    def capture_scoped_prompt(prompt, source_content=""):
        captured_prompts.append(prompt)
        return original_research(prompt, source_content=source_content)

    monkeypatch.setattr(research_pipeline, "research", capture_scoped_prompt)

    result = research_pipeline.research_official_source(
        "reliability-narrow-scope",
        "Research official software pricing and explain all market trends.",
        "https://example.com/pricing",
        ["example.com"],
    )

    assert len(result["sources"]) == policy["minimum_sources"] == 1
    assert "ONE-STRONG-SOURCE FOCUSED-SCOPE GUIDANCE" in captured_prompts[0]
    assert result["research_readiness"]["decision"] == "READY"


def test_reliability_scenario_5_insufficient_evidence_stops_before_synthesis(
    tmp_path, monkeypatch
):
    setup_research_mocks(tmp_path, monkeypatch)
    research_calls = []
    monkeypatch.setattr(
        research_pipeline,
        "fetch_official_page",
        lambda url, domains: (_ for _ in ()).throw(
            ValueError("simulated permanent source failure")
        ),
    )
    monkeypatch.setattr(
        research_pipeline,
        "research",
        lambda *args, **kwargs: research_calls.append(args),
    )
    monkeypatch.setattr(
        "src.source_discovery.discover_official_source_urls",
        lambda **kwargs: [],
    )

    with pytest.raises(research_pipeline.InsufficientResearchEvidenceError) as caught:
        research_pipeline.research_official_source(
            "reliability-insufficient-evidence",
            "Research official software pricing.",
            "https://example.com/pricing",
            ["example.com"],
        )

    assert caught.value.diagnostics["actual_sources"] == 0
    assert caught.value.diagnostics["required_sources"] == 1
    assert research_calls == []



def test_reliability_scenario_6_skips_bad_discovery_candidate_and_uses_next(
    tmp_path, monkeypatch
):
    setup_research_mocks(tmp_path, monkeypatch)
    seed_url = "https://example.com/pricing"
    bad_replacement_url = "https://blocked-publisher.example/pricing"
    good_replacement_url = "https://research-publisher.example/pricing-study"
    fetched_urls = []

    def fetch_seed_and_candidates(url, domains):
        fetched_urls.append(url)
        if url in {seed_url, bad_replacement_url}:
            return {
                "source_url": url,
                "checked_at": datetime.now(timezone.utc).isoformat(),
                "publisher_date_signals": [],
                "publisher_date_signals_verified": False,
                "content": (
                    "Checking your browser. Please enable JavaScript and cookies "
                    "to continue. Access denied by automated security check."
                ),
            }
        return {
            "source_url": url,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "publisher_date_signals": [],
            "publisher_date_signals_verified": False,
            "content": (
                "Independent research reports that software pricing varies by "
                "plan, billing frequency, included features, and account limits. "
                "The Starter plan costs $20 per month. Published methodology "
                "explains how the prices were compared."
            ),
        }

    monkeypatch.setattr(
        research_pipeline, "fetch_official_page", fetch_seed_and_candidates
    )
    monkeypatch.setattr(
        "src.source_discovery.discover_official_source_urls",
        lambda **kwargs: [bad_replacement_url, good_replacement_url],
    )

    result = research_pipeline.research_official_source(
        "reliability-multiple-replacements",
        "Research software pricing comparisons.",
        seed_url,
        ["example.com"],
    )

    assert fetched_urls == [seed_url, bad_replacement_url, good_replacement_url]
    assert [item["source_url"] for item in result["sources"]] == [
        good_replacement_url
    ]
    assert "Checking your browser" not in result["source_content"]
    assert result["research_readiness"]["decision"] == "READY"
