import hashlib
import json
import time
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


def test_emergency_stop_blocks_research_cache_reuse(tmp_path, monkeypatch):
    _, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    )
    monkeypatch.setenv("EMERGENCY_STOP", "true")

    with pytest.raises(research_pipeline.EmergencyStopError):
        research_pipeline.research_official_source(
            "example-topic",
            "Research pricing",
            "https://example.com/pricing",
            ["example.com"],
        )

    assert len(fetch_calls) == 1
    assert len(research_calls) == 1


def test_legacy_cache_without_model_config_is_refreshed(tmp_path, monkeypatch):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    first = research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    )
    first.pop("model_config")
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


def test_model_configuration_change_invalidates_research_cache(tmp_path, monkeypatch):
    _, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    monkeypatch.setenv("GEMINI_MODEL", "model-one")

    research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    )
    monkeypatch.setenv("GEMINI_MODEL", "model-two")
    research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    )

    assert len(fetch_calls) == 2
    assert len(research_calls) == 2


def test_cache_created_with_pipeline_contract_is_not_reused_without_it(
    tmp_path, monkeypatch
):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    from src import pipeline_contract

    monkeypatch.setattr(pipeline_contract, "validate_pipeline_contract", lambda value: None)
    monkeypatch.setattr(pipeline_contract, "render_stage_instructions", lambda value, stage: "")
    contract = {
        "contract_id": "test-contract-v1",
        "research_policy": research_pipeline.build_research_policy(
            title="", prompt="Research pricing"
        ),
    }

    research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
        pipeline_contract=contract,
    )
    research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    )

    assert len(fetch_calls) == 2
    assert len(research_calls) == 2


def test_removing_seed_approved_domain_invalidates_cache(tmp_path, monkeypatch):
    _, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)

    research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com", "docs.example.com"],
    )
    research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    )

    assert len(fetch_calls) == 2
    assert len(research_calls) == 2


def test_clearing_title_invalidates_cache(tmp_path, monkeypatch):
    _, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)

    research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
        title="SaaS pricing guide",
    )
    research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
        title="",
    )

    assert len(fetch_calls) == 2
    assert len(research_calls) == 2


def test_cache_with_malformed_source_url_is_refreshed(tmp_path, monkeypatch):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    first = research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    )
    first["sources"][0]["source_url"] = "https://"
    first["source_urls"][0] = "https://"
    first["source_url"] = "https://"
    (cache_dir / "example-topic.json").write_text(
        json.dumps(first), encoding="utf-8"
    )

    refreshed = research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    )

    assert refreshed["sources"][0]["source_url"] == "https://example.com/pricing"
    assert len(fetch_calls) == 2
    assert len(research_calls) == 2


def test_cache_with_unsafe_requested_source_url_is_refreshed(tmp_path, monkeypatch):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    first = research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    )
    first["requested_source_urls"][0] = "http://127.0.0.1/private"
    first["sources"][0]["requested_source_url"] = "http://127.0.0.1/private"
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


def test_discovery_runs_when_all_seed_pages_fail_to_fetch(tmp_path, monkeypatch):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    from src import source_discovery

    captured = {}

    def discover(**kwargs):
        captured["seed_urls"] = kwargs["seed_urls"]
        candidate_url = "https://publisher.example/research"
        return source_discovery.DiscoveryResult(
            [candidate_url],
            {
                "candidate_records": [{
                    "candidate_id": hashlib.sha256(
                        candidate_url.encode("utf-8")
                    ).hexdigest(),
                    "attempt": 1,
                    "model": "test-model",
                    "outcome": "selected",
                }]
            },
        )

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
    assert result["source_discovery"]["candidate_records"][0]["fetch_outcome"] == "accepted"



def test_zero_accepted_discovery_candidates_trigger_second_search_pass(tmp_path, monkeypatch):
    _, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    from src import source_discovery

    discovery_calls = []
    first_url = "https://first-publisher.example/pricing"
    fallback_url = "https://fallback-publisher.example/pricing"

    def discover(**kwargs):
        discovery_calls.append(kwargs)
        candidate = fallback_url if kwargs.get("force_fallback") else first_url
        return source_discovery.DiscoveryResult(
            [candidate],
            {
                "attempts": [{
                    "attempt": 2 if kwargs.get("force_fallback") else 1,
                    "model": "duckduckgo-html-search",
                    "diagnostic_code": "fallback_search_results_found" if kwargs.get("force_fallback") else "primary_search_results_found",
                    "grounded_candidates": 1,
                }],
                "candidate_count": 1,
                "candidate_records": [{
                    "candidate_id": hashlib.sha256(candidate.encode("utf-8")).hexdigest(),
                    "attempt": 2 if kwargs.get("force_fallback") else 1,
                    "model": "duckduckgo-html-search",
                    "url": candidate,
                    "publisher_domain": candidate.split("/")[2],
                    "outcome": "selected",
                    "reason": None,
                }],
            },
        )

    monkeypatch.setattr(source_discovery, "discover_official_source_urls", discover)
    original_fetch = research_pipeline.fetch_official_page

    def fetch_seed_and_candidates(url, approved_domains):
        if url in {"https://example.com/pricing", first_url}:
            raise RuntimeError("URL unavailable")
        result = original_fetch(url, approved_domains)
        fetch_calls.append((url, approved_domains))
        return result

    monkeypatch.setattr(research_pipeline, "fetch_official_page", fetch_seed_and_candidates)
    result = research_pipeline.research_official_source(
        "fallback-after-zero-topic",
        "Summarize official pricing evidence.",
        "https://example.com/pricing",
        ["example.com"],
    )

    assert len(discovery_calls) == 2
    assert discovery_calls[1]["force_fallback"] is True
    assert first_url in discovery_calls[1]["exclude_urls"]
    assert [item["source_url"] for item in result["sources"]] == [fallback_url]
    assert result["source_discovery"]["fallback_after_zero_accepted"] is True
    assert len(research_calls) == 1



def test_transient_source_timeout_moves_to_discovered_alternative(tmp_path, monkeypatch):
    _, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    attempts = {"count": 0}
    delays = []

    def timeout_twice(url, approved_domains):
        attempts["count"] += 1
        raise TimeoutError("temporary read timeout")

    monkeypatch.setattr(research_pipeline, "fetch_official_page", timeout_twice)
    monkeypatch.setattr(research_pipeline.time, "sleep", delays.append)
    monkeypatch.setattr(
        "src.source_discovery.discover_official_source_urls",
        lambda **kwargs: ["https://other.example/pricing"],
    )
    # The discovered alternative is served by the normal test fetcher.
    def fetch_alternative(url, approved_domains):
        if url == "https://example.com/pricing":
            return timeout_twice(url, approved_domains)
        fetch_calls.append((url, approved_domains))
        return {
            "source_url": url,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "publisher_date_signals": [],
            "publisher_date_signals_verified": False,
            "content": "Official pricing information. The Starter plan costs $20 per month.",
        }
    monkeypatch.setattr(research_pipeline, "fetch_official_page", fetch_alternative)
    result = research_pipeline.research_official_source(
        "transient-timeout-topic",
        "Summarize official pricing.",
        "https://example.com/pricing",
        ["example.com"],
    )

    assert len(result["sources"]) == 1
    assert attempts["count"] == 2
    assert delays == [0.5]
    assert fetch_calls[0][0] == "https://other.example/pricing"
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

    def failed_fetch(url, approved_domains):
        fetch_calls.append((url, approved_domains))
        raise TimeoutError("Official source timed out")

    monkeypatch.setattr(research_pipeline, "fetch_official_page", failed_fetch)
    with pytest.raises(research_pipeline.InsufficientResearchEvidenceError) as caught:
        research_pipeline.research_official_source(
            "example-topic",
            "Research official vendor pricing facts.",
            "https://example.com/pricing",
            ["example.com"],
            vendor_domains=["example.com"],
        )
    diagnostics = caught.value.diagnostics
    assert diagnostics["required_sources"] == research_pipeline.build_research_policy(prompt="Research official vendor pricing facts.")["minimum_sources"]
    assert diagnostics["actual_sources"] == 0
    assert diagnostics["required_independent_domains"] == 0
    assert diagnostics["actual_independent_domains"] == 0
    assert "publisher-domain minimums" in str(caught.value)
    assert "independent-publisher floors" not in str(caught.value)
    assert diagnostics["source_inventory"] == []
    assert len(fetch_calls) == 2  # One bounded transient-error retry.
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


@pytest.mark.parametrize("invalid_cache", ["[]", "null", "42", '"text"'])
def test_non_object_cache_json_stops_safely(
    tmp_path, monkeypatch, invalid_cache
):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(
        tmp_path, monkeypatch
    )
    cache_dir.mkdir(parents=True)
    (cache_dir / "example-topic.json").write_text(
        invalid_cache, encoding="utf-8"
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


def test_research_cache_write_fsyncs_file_and_directory(
    tmp_path, monkeypatch
):
    cache_dir, _, _ = setup_research_mocks(tmp_path, monkeypatch)
    fsync_calls = []
    real_fsync = research_pipeline.os.fsync

    def record_fsync(descriptor):
        fsync_calls.append(descriptor)
        return real_fsync(descriptor)

    monkeypatch.setattr(research_pipeline.os, "fsync", record_fsync)

    result = research_pipeline.research_official_source(
        "fsync-cache-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    )

    assert (cache_dir / "fsync-cache-topic.json").exists()
    assert len(fsync_calls) == 2
    assert json.loads(
        (cache_dir / "fsync-cache-topic.json").read_text(encoding="utf-8")
    ) == result


def test_research_cache_cleans_only_stale_topic_temp_files(
    tmp_path, monkeypatch
):
    cache_dir, _, _ = setup_research_mocks(tmp_path, monkeypatch)
    cache_dir.mkdir(parents=True)
    stale = cache_dir / ".example-topic-abandoned.tmp"
    recent = cache_dir / ".example-topic-recent.tmp"
    other_topic = cache_dir / ".another-topic-abandoned.tmp"
    stale.write_text("partial", encoding="utf-8")
    recent.write_text("active", encoding="utf-8")
    other_topic.write_text("unrelated", encoding="utf-8")
    old_time = time.time() - research_pipeline.CACHE_MAX_AGE.total_seconds() - 60
    import os
    os.utime(stale, (old_time, old_time))
    os.utime(other_topic, (old_time, old_time))

    research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    )

    assert not stale.exists()
    assert recent.read_text(encoding="utf-8") == "active"
    assert other_topic.read_text(encoding="utf-8") == "unrelated"


def test_fetch_rejects_future_source_timestamp_before_synthesis(
    tmp_path, monkeypatch
):
    _, fetch_calls, research_calls = setup_research_mocks(
        tmp_path, monkeypatch
    )

    def future_fetch(url, approved_domains):
        fetch_calls.append((url, approved_domains))
        return {
            "source_url": url,
            "checked_at": (
                datetime.now(timezone.utc) + timedelta(minutes=5)
            ).isoformat(),
            "publisher_date_signals": [],
            "publisher_date_signals_verified": False,
            "content": (
                "Official pricing information. The Starter plan costs $20 per month. "
                f"Distinct source page: {url}."
            ),
        }

    monkeypatch.setattr(
        research_pipeline, "fetch_official_page", future_fetch
    )

    with pytest.raises(research_pipeline.InsufficientResearchEvidenceError):
        research_pipeline.research_official_source(
            "future-timestamp-topic",
            "Research pricing",
            "https://example.com/pricing",
            ["example.com"],
        )

    assert len(fetch_calls) == 1
    assert research_calls == []


def test_research_context_labels_fetch_time_separately_from_publisher_dates(
    tmp_path, monkeypatch
):
    _, fetch_calls, research_calls = setup_research_mocks(
        tmp_path, monkeypatch
    )

    result = research_pipeline.research_official_source(
        "date-label-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    )

    assert "FETCHED AT (UTC; retrieval time only, not publisher publication date):" in result["source_content"]
    assert "VERIFIED AT:" not in result["source_content"]
    assert result["sources"][0]["publisher_date_signals_verified"] is False
    assert all(
        signal["verification_status"] == "unverified"
        for signal in result["sources"][0]["publisher_date_signals"]
    )
    assert len(fetch_calls) == 1
    assert len(research_calls) == 1


def test_cache_with_stale_individual_source_timestamp_is_refreshed(
    tmp_path, monkeypatch
):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(
        tmp_path, monkeypatch
    )

    research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    )

    cache_file = cache_dir / "example-topic.json"
    cached = json.loads(cache_file.read_text(encoding="utf-8"))
    original_timestamp = cached["sources"][0]["checked_at"]
    stale_timestamp = (
        datetime.now(timezone.utc) - timedelta(hours=25)
    ).isoformat()
    cached["sources"][0]["checked_at"] = stale_timestamp
    cached["source_content"] = cached["source_content"].replace(
        original_timestamp,
        stale_timestamp,
        1,
    )
    cache_file.write_text(json.dumps(cached), encoding="utf-8")

    refreshed = research_pipeline.research_official_source(
        "example-topic",
        "Research pricing",
        "https://example.com/pricing",
        ["example.com"],
    )

    assert refreshed["sources"][0]["checked_at"] != stale_timestamp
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

    with pytest.raises(research_pipeline.InsufficientResearchEvidenceError):
        research_pipeline.research_official_source(
            "example-topic",
            "Research pricing",
            "https://example.com/pricing",
            ["example.com"],        )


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

    with pytest.raises(research_pipeline.InsufficientResearchEvidenceError):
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
        "Research pricing.",        "https://example.com/pricing",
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





def test_research_claim_ledger_snapshot_rejects_tampered_structured_ledger():
    source = [{
        "source_url": "https://example.com/pricing",
        "content": "The Basic plan costs $10 per month.",
    }]
    brief = (
        "## Claim-Level Evidence Map\n"
        "Claim: The Basic plan costs $10 per month.\n"
        "Source URL: https://example.com/pricing\n"
        "Exact quotation: The Basic plan costs $10 per month.\n"
        "Qualification: Monthly price as stated.\n"
        "Evidence status: DIRECT"
    )
    record = {
        "research": brief,
        "sources": source,
        "claim_evidence_map": [{
            "claim": "The Basic plan costs $100 per month.",
            "source_url": "https://example.com/pricing",
            "quote": "The Basic plan costs $10 per month.",
            "qualification": "Monthly price as stated.",
            "evidence_status": "DIRECT",
        }],
    }
    with pytest.raises(ValueError, match="does not match the original research brief"):
        research_pipeline.validate_research_claim_ledger_snapshot(record)


def test_research_claim_ledger_snapshot_accepts_exact_original_ledger():
    source = [{
        "source_url": "https://example.com/pricing",
        "content": "The Basic plan costs $10 per month.",
    }]
    brief = (
        "## Claim-Level Evidence Map\n"
        "Claim: The Basic plan costs $10 per month.\n"
        "Source URL: https://example.com/pricing\n"
        "Exact quotation: The Basic plan costs $10 per month.\n"
        "Qualification: Monthly price as stated.\n"
        "Evidence status: DIRECT"
    )
    parsed = research_pipeline.validate_claim_evidence_map(brief, source)
    record = {"research": brief, "sources": source, "claim_evidence_map": parsed}
    assert research_pipeline.validate_research_claim_ledger_snapshot(record) == parsed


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


def test_claim_evidence_map_binds_each_quote_to_its_named_source():
    sources = [
        {
            "source_url": "https://vendor.example/pricing",
            "requested_source_url": "https://vendor.example/pricing",
            "content": "The Starter plan costs $20 per month.",
        },
        {
            "source_url": "https://publisher.example/review",
            "requested_source_url": "https://publisher.example/review",
            "content": "The review describes setup as straightforward.",
        },
    ]
    brief = (
        "## Claim-Level Evidence Map\n"
        "Claim: The Starter plan costs $20 per month.\n"
        "Source URL: https://vendor.example/pricing\n"
        "Exact quotation: The Starter plan costs $20 per month.\n"
        "Qualification: none stated\n"
        "Evidence status: DIRECT\n\n"
        "Claim: The review describes setup as straightforward.\n"
        "Source URL: https://publisher.example/review\n"
        "Exact quotation: The review describes setup as straightforward.\n"
        "Qualification: none stated\n"
        "Evidence status: DIRECT\n"
    )
    verified = research_pipeline.validate_claim_evidence_map(brief, sources)
    assert [item["source_url"] for item in verified] == [
        "https://vendor.example/pricing",
        "https://publisher.example/review",
    ]

    misattributed = brief.replace(
        "Source URL: https://publisher.example/review",
        "Source URL: https://vendor.example/pricing",
    )
    with pytest.raises(research_pipeline.ClaimEvidenceQuoteMismatchError):
        research_pipeline.validate_claim_evidence_map(misattributed, sources)


def test_claim_evidence_map_preserves_wrapped_claim_text():
    source = [{
        "source_url": "https://example.com/pricing",
        "content": "The Starter plan costs $20 per month.",
    }]
    brief = (
        "## Claim-Level Evidence Map\n"
        "Claim: The Starter plan costs $20\n"
        "per month for monthly billing.\n"
        "Source URL: https://example.com/pricing\n"
        "Exact quotation: The Starter plan costs $20 per month.\n"
        "Qualification: Monthly price.\nEvidence status: DIRECT\n"
    )

    result = research_pipeline.validate_claim_evidence_map(brief, source)

    assert result[0]["claim"] == (
        "The Starter plan costs $20 per month for monthly billing."
    )



def test_claim_evidence_map_preserves_multiline_exact_quotation():
    source = [{
        "source_url": "https://example.com/pricing",
        "content": "The Starter plan\ncosts $20 per month.",
    }]
    brief = (
        "## Claim-Level Evidence Map\n"
        "Claim: The Starter plan price is $20 monthly.\n"
        "Source URL: https://example.com/pricing\n"
        "Exact quotation: The Starter plan\n"
        "costs $20 per month.\n"
        "Qualification: Monthly billing.\n"
        "Evidence status: DIRECT\n"
    )

    result = research_pipeline.validate_claim_evidence_map(brief, source)

    assert result[0]["quote"] == "The Starter plan\ncosts $20 per month."



def test_claim_evidence_map_rejects_visible_punctuation_substitutions():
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
    with pytest.raises(research_pipeline.ClaimEvidenceQuoteMismatchError):
        research_pipeline.validate_claim_evidence_map(brief, source)


def test_claim_evidence_map_accepts_exact_contiguous_excerpt_without_sentence_final_period():
    source = [{
        "source_url": "https://example.com/pricing",
        "content": "The Starter plan costs $20 per month.",
    }]
    brief = (
        "## Claim-Level Evidence Map\nClaim: Starter costs $20 monthly.\n"
        "Source URL: https://example.com/pricing\n"
        "Exact quotation: The Starter plan costs $20 per month\n"
        "Qualification: Monthly price.\nEvidence status: DIRECT\n"
    )
    result = research_pipeline.validate_claim_evidence_map(brief, source)
    assert result[0]["evidence_status"] == "DIRECT"
    assert result[0]["quote"] == "The Starter plan costs $20 per month"


@pytest.mark.parametrize(
    "changed_quote",
    [
        "the Starter plan costs $20 per month.",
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
    assert "TARGETED CLAIM-QUOTE REPAIR" in attempt_prompts[1]
    assert "https://example.com/pricing" in attempt_prompts[1]
    assert "The Starter plan costs $25 per month." in attempt_prompts[1]
    assert "do not keep it DIRECT" in attempt_prompts[1]
    assert result["claim_evidence_map"][0]["evidence_status"] == "DIRECT"
    assert result["claim_evidence_map"][0]["quote"] == "The Starter plan costs $20 per month."
    assert len(fetch_calls) == 1


def test_unverifiable_quote_is_downgraded_without_losing_other_verified_claims(
    tmp_path, monkeypatch
):
    _, fetch_calls, _ = setup_research_mocks(tmp_path, monkeypatch)
    valid_research = research_pipeline.research
    source_text = (
        "Official pricing information. The Starter plan costs $20 per month."
    )
    initial = valid_research("initial", source_content=source_text)
    second_entry = (
        "\nClaim: The page provides official pricing information.\n"
        "Source URL: https://example.com/pricing\n"
        "Exact quotation: Official pricing information.\n"
        "Qualification: Page overview.\n"
        "Evidence status: DIRECT\n"
    )
    initial["research"] = initial["research"].replace(
        "## Source-Based Findings", second_entry + "## Source-Based Findings"
    )
    initial["research"] = initial["research"].replace(
        "Exact quotation: The Starter plan costs $20 per month.",
        "Exact quotation: The Starter plan costs $25 per month.",
    )
    invalid_repair = {
        "research": (
            "Claim: The Starter plan costs $20 per month.\n"
            "Source URL: https://example.com/pricing\n"
            "Exact quotation: The Starter plan costs $25 per month.\n"
            "Qualification: Monthly price as stated.\n"
            "Evidence status: DIRECT\n"
        ),
        "model": "repair-model",
    }
    responses = [initial, invalid_repair, invalid_repair]
    prompts = []

    def research_with_rejected_repairs(prompt, source_content=""):
        prompts.append(prompt)
        if responses:
            return responses.pop(0)
        raise AssertionError("The pipeline should stop retrying an identical unverifiable quotation.")

    monkeypatch.setattr(research_pipeline, "research", research_with_rejected_repairs)
    result = research_pipeline.research_official_source(
        "quote-repair-fail-closed",
        "Research official pricing.",
        "https://example.com/pricing",
        ["example.com"],
    )

    assert len(prompts) == 3
    assert [item["evidence_status"] for item in result["claim_evidence_map"]] == [
        "ABSENT", "DIRECT"
    ]
    assert result["claim_evidence_map"][0]["quote"] == ""
    assert result["claim_evidence_map"][1]["quote"] == "Official pricing information."
    assert "The Starter plan costs $20 per month." in result["research"]
    assert "Exact quotation: " in result["research"]
    assert result["claim_quote_repair_diagnostics"][-1]["status"] == "no_progress_downgraded_to_absent"
    assert len(fetch_calls) == 1


def test_quote_repair_rejects_downgrade_that_retains_a_quotation():
    source_url = "https://example.com/pricing"
    original = (
        "## Claim-Level Evidence Map\n"
        "Claim: The Starter plan costs $20 per month.\n"
        f"Source URL: {source_url}\n"
        "Exact quotation: The Starter plan costs $25 per month.\n"
        "Qualification: Monthly price.\n"
        "Evidence status: DIRECT\n"
    )
    repaired = (
        "Claim: The Starter plan costs $20 per month.\n"
        f"Source URL: {source_url}\n"
        "Exact quotation: The Starter plan costs $20 per month.\n"
        "Qualification: The fetched source does not establish the claim.\n"
        "Evidence status: AMBIGUOUS\n"
    )
    source_records = [{
        "source_url": source_url,
        "content": "Official pricing information. The Starter plan costs $20 per month.",
    }]
    error = research_pipeline.ClaimEvidenceQuoteMismatchError(
        "quote mismatch",
        claim="The Starter plan costs $20 per month.",
        source_url=source_url,
        quotation="The Starter plan costs $25 per month.",
    )

    with pytest.raises(ValueError, match="source-verified"):
        research_pipeline._replace_repaired_claim_entry(
            original, repaired, error, source_records=source_records
        )


def test_unverifiable_quote_downgrade_fails_when_no_direct_claims_remain():
    source_url = "https://example.com/pricing"
    research_text = (
        "## Claim-Level Evidence Map\n"
        "Claim: The Starter plan costs $20 per month.\n"
        f"Source URL: {source_url}\n"
        "Exact quotation: The Starter plan costs $25 per month.\n"
        "Qualification: Monthly price.\n"
        "Evidence status: DIRECT\n"
    )
    error = research_pipeline.ClaimEvidenceQuoteMismatchError(
        "quote mismatch",
        claim="The Starter plan costs $20 per month.",
        source_url=source_url,
        quotation="The Starter plan costs $25 per month.",
    )
    downgraded = research_pipeline._downgrade_unverified_direct_claim(
        research_text, error
    )
    assert "Evidence status: ABSENT" in downgraded
    assert "Exact quotation: \n" in downgraded
    with pytest.raises(ValueError, match="no directly verified claims"):
        research_pipeline.validate_claim_evidence_map(
            downgraded,
            [{"source_url": source_url, "content": "The Starter plan costs $20 per month."}],
        )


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
        ),        "model": "repair-model",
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


def test_research_allows_multiple_targeted_quote_repairs_for_separate_mismatches(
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
    assert "TARGETED CLAIM-QUOTE REPAIR" in prompts[1]
    assert "TARGETED CLAIM-QUOTE REPAIR" in prompts[2]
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
    now = datetime.now(timezone.utc)
    timestamps = {
        "https://example.com/pricing": (now - timedelta(hours=2)).astimezone(
            timezone(timedelta(hours=-6))
        ).isoformat(),
        "https://example.com/features": (now - timedelta(hours=1)).isoformat(),
    }

    def fetch_with_different_offsets(url, approved_domains):
        fetch_calls.append((url, approved_domains))
        return {
            "source_url": url,
            "checked_at": timestamps[url],
            "content": (
                "Official pricing information. The Starter plan costs $20 per month. "
                + (
                    "Pricing page details and billing conditions. "
                    if url.endswith("/pricing")
                    else "Feature page describes access controls and export capabilities. "
                )
                + url
            ),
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

    expected_latest = datetime.fromisoformat(
        timestamps["https://example.com/features"]
    ).astimezone(timezone.utc)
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



def test_quote_repair_accepts_standalone_entry_without_section_heading():
    original = (
        "## Claim-Level Evidence Map\n"
        "Claim: The Starter plan costs $20 per month.\n"
        "Source URL: https://example.com/pricing\n"
        "Exact quotation: The Starter plan costs $25 per month.\n"
        "Qualification: Monthly price.\nEvidence status: DIRECT\n"
    )
    # The repair prompt requests exactly one entry and nothing else, so a
    # compliant model response may omit the section heading.
    repaired = (
        "Claim: The Starter plan costs $20 per month.\n"
        "Source URL: https://example.com/pricing\n"
        "Exact quotation: The Starter plan costs $20 per month.\n"
        "Qualification: Monthly price.\nEvidence status: DIRECT\n"
    )
    source_records = [{
        "source_url": "https://example.com/pricing",
        "content": "Official pricing. The Starter plan costs $20 per month.",
    }]
    error = research_pipeline.ClaimEvidenceQuoteMismatchError(
        "quote mismatch",
        claim="The Starter plan costs $20 per month.",
        source_url="https://example.com/pricing",
        quotation="The Starter plan costs $25 per month.",
    )

    merged = research_pipeline._replace_repaired_claim_entry(
        original, repaired, error, source_records=source_records
    )
    verified = research_pipeline.validate_claim_evidence_map(
        merged, source_records
    )
    assert verified[0]["evidence_status"] == "DIRECT"
    assert verified[0]["quote"] == "The Starter plan costs $20 per month."


def test_quote_repair_preserves_complete_multiline_source_excerpt():
    source_url = "https://example.com/pricing"
    source_quote = (
        "The Starter plan costs $20 per month.\n"
        "The plan includes 5 seats for each user."
    )
    original = (
        "## Claim-Level Evidence Map\n"
        "Claim: The Starter plan costs $20 per month and includes 5 seats per user.\n"
        f"Source URL: {source_url}\n"
        "Exact quotation: The Starter plan costs $25 per month.\n"
        "Qualification: Original quote was inaccurate.\n"
        "Evidence status: DIRECT\n"
    )
    repaired = (
        "Claim: The Starter plan costs $20 per month and includes 5 seats per user.\n"
        f"Source URL: {source_url}\n"
        "Exact quotation: The Starter plan costs $20 per month.\n"
        "The plan includes 5 seats for each user.\n"
        "Qualification: The passage states both the monthly price and seat allowance.\n"
        "Evidence status: DIRECT\n"
    )
    error = research_pipeline.ClaimEvidenceQuoteMismatchError(
        "quote mismatch",
        claim="The Starter plan costs $20 per month and includes 5 seats per user.",
        source_url=source_url,
        quotation="The Starter plan costs $25 per month.",
    )
    sources = [{"source_url": source_url, "content": source_quote}]

    merged = research_pipeline._replace_repaired_claim_entry(
        original, repaired, error, source_records=sources
    )

    assert "Exact quotation: " + source_quote in merged
    assert "The passage states both the monthly price and seat allowance." in merged
    verified = research_pipeline.validate_claim_evidence_map(merged, sources)
    assert len(verified) == 1
    assert verified[0]["quote"] == source_quote


def test_quote_repair_matches_wrapped_claim_and_restores_original_source_url():
    original = (
        "## Claim-Level Evidence Map\n"
        "Claim: The Starter plan costs $20 per month.\n"
        "Source URL: https://example.com/pricing/\n"
        "Exact quotation: The Starter plan costs $25 per month.\n"
        "Qualification: Monthly price.\nEvidence status: DIRECT\n"
    )
    repaired = (
        "## Claim-Level Evidence Map\n"
        "Claim: The Starter plan costs $20\n"
        "per month.\n"
        "Source URL: https://example.com/pricing\n"
        "Exact quotation: The Starter plan costs $20 per month.\n"
        "Qualification: Monthly price.\nEvidence status: DIRECT\n"
    )
    error = research_pipeline.ClaimEvidenceQuoteMismatchError(
        "quote mismatch",
        claim="The Starter plan costs $20 per month.",
        source_url="https://example.com/pricing/",
        quotation="The Starter plan costs $25 per month.",
    )

    source_records = [{
        "source_url": "https://example.com/pricing/",
        "content": "Official pricing. The Starter plan costs $20 per month.",
    }]
    merged = research_pipeline._replace_repaired_claim_entry(
        original, repaired, error, source_records=source_records
    )
    assert "Claim: The Starter plan costs $20 per month.\n" in merged
    assert "Source URL: https://example.com/pricing/\n" in merged
    assert "Exact quotation: The Starter plan costs $20 per month.\n" in merged
    verified = research_pipeline.validate_claim_evidence_map(
        merged,
        [{
            "source_url": "https://example.com/pricing/",
            "content": "Official pricing. The Starter plan costs $20 per month.",
        }],
    )
    assert verified[0]["evidence_status"] == "DIRECT"

def test_claim_evidence_map_accepts_html_entity_equivalent_quote():
    brief = (
        "## Claim-Level Evidence Map\n"
        "Claim: The Pro plan has a monthly price range.\n"
        "Source URL: https://example.com/pricing\n"
        "Exact quotation: The &ldquo;Pro&rdquo; plan costs $20&#8211;$30 per month.\n"
        "Qualification: As stated.\nEvidence status: DIRECT\n"
    )
    sources = [{
        "source_url": "https://example.com/pricing",
        "content": "The “Pro” plan costs $20–$30 per month.",
    }]
    result = research_pipeline.validate_claim_evidence_map(brief, sources)
    assert result[0]["evidence_status"] == "DIRECT"


@pytest.mark.parametrize(
    "changed_quote",
    [
        'The "Pro" plan costs $20–$30 per month.',
        "The “Pro” plan costs $20-$30 per month.",
        "The “Pro” plan costs $20—$30 per month.",
    ],
)
def test_claim_evidence_map_rejects_visible_punctuation_changes(changed_quote):
    brief = (
        "## Claim-Level Evidence Map\n"
        "Claim: The Pro plan has a monthly price range.\n"
        "Source URL: https://example.com/pricing\n"
        f"Exact quotation: {changed_quote}\n"
        "Qualification: As stated.\nEvidence status: DIRECT\n"
    )
    sources = [{
        "source_url": "https://example.com/pricing",
        "content": "The “Pro” plan costs $20–$30 per month.",
    }]
    with pytest.raises(ValueError, match="does not match"):
        research_pipeline.validate_claim_evidence_map(brief, sources)


def test_source_fetch_does_not_retry_permanent_403(monkeypatch):
    from urllib.error import HTTPError

    calls = []
    def denied(url, domains):
        calls.append(url)
        raise HTTPError(url, 403, "Forbidden", {}, None)

    monkeypatch.setattr(research_pipeline, "fetch_official_page", denied)
    with pytest.raises(HTTPError):
        research_pipeline._fetch_source_with_retry(
            "https://publisher.example/article", ["publisher.example"]
        )
    assert len(calls) == 1


def test_source_fetch_retries_timeout_once_then_allows_fallback(monkeypatch):
    from urllib.error import URLError

    calls = []
    def timeout(url, domains):
        calls.append(url)
        raise URLError(TimeoutError("publisher timed out"))

    monkeypatch.setattr(research_pipeline, "fetch_official_page", timeout)
    monkeypatch.setattr(research_pipeline.time, "sleep", lambda delay: None)
    with pytest.raises(URLError):
        research_pipeline._fetch_source_with_retry(
            "https://publisher.example/article", ["publisher.example"]
        )
    assert len(calls) == 2


def test_quote_repair_recovers_rephrased_claim_only_when_quote_is_source_verified():
    original = (
        "## Claim-Level Evidence Map\n"
        "Claim: The Starter plan costs $20 per month.\n"
        "Source URL: https://example.com/pricing/\n"
        "Exact quotation: The Starter plan costs $25 per month.\n"
        "Qualification: Monthly price.\nEvidence status: DIRECT\n"
    )
    repaired = (
        "## Claim-Level Evidence Map\n"
        "Claim: Starter monthly pricing is twenty dollars.\n"
        "Source URL: https://example.com/pricing\n"
        "Exact quotation: The Starter plan costs $20 per month.\n"
        "Qualification: Monthly price.\nEvidence status: DIRECT\n"
    )
    source_records = [{
        "source_url": "https://example.com/pricing/",
        "content": "Official pricing. The Starter plan costs $20 per month.",
    }]
    error = research_pipeline.ClaimEvidenceQuoteMismatchError(
        "quote mismatch",
        claim="The Starter plan costs $20 per month.",
        source_url="https://example.com/pricing/",
        quotation="The Starter plan costs $25 per month.",
    )

    merged = research_pipeline._replace_repaired_claim_entry(
        original, repaired, error, source_records=source_records
    )
    assert "Claim: The Starter plan costs $20 per month.\n" in merged
    assert "Source URL: https://example.com/pricing/\n" in merged
    assert "Exact quotation: The Starter plan costs $20 per month.\n" in merged
    verified = research_pipeline.validate_claim_evidence_map(merged, source_records)
    assert verified[0]["evidence_status"] == "DIRECT"


def test_quote_repair_rephrased_claim_fails_when_no_exact_source_quote_exists():
    original = (
        "## Claim-Level Evidence Map\n"
        "Claim: The Starter plan costs $20 per month.\n"
        "Source URL: https://example.com/pricing\n"
        "Exact quotation: The Starter plan costs $25 per month.\n"
        "Qualification: Monthly price.\nEvidence status: DIRECT\n"
    )
    repaired = (
        "## Claim-Level Evidence Map\n"
        "Claim: Starter monthly pricing is twenty dollars.\n"
        "Source URL: https://example.com/pricing\n"
        "Exact quotation: The Starter plan costs $20 each month.\n"
        "Qualification: Monthly price.\nEvidence status: DIRECT\n"
    )
    source_records = [{
        "source_url": "https://example.com/pricing",
        "content": "Official pricing. The Starter plan costs $20 per month.",
    }]
    error = research_pipeline.ClaimEvidenceQuoteMismatchError(
        "quote mismatch",
        claim="The Starter plan costs $20 per month.",
        source_url="https://example.com/pricing",
        quotation="The Starter plan costs $25 per month.",
    )

    with pytest.raises(ValueError, match="source-verified"):
        research_pipeline._replace_repaired_claim_entry(
            original, repaired, error, source_records=source_records
        )



def test_missing_research_readiness_is_recovered_without_rewriting_evidence(
    tmp_path, monkeypatch
):
    setup_research_mocks(tmp_path, monkeypatch)
    base = (
        "## Claim-Level Evidence Map\n"
        "Claim: The Starter plan costs $20 per month.\n"
        "Source URL: https://example.com/pricing\n"
        "Exact quotation: The Starter plan costs $20 per month.\n"
        "Qualification: Monthly price as stated.\n"
        "Evidence status: DIRECT\n"
        "## Source-Based Findings\nVerified official information.\n"
        "## Pricing and Plans\nVerified pricing details.\n"
    )
    monkeypatch.setattr(
        research_pipeline, "research",
        lambda prompt, source_content="": {
            "research": base, "model": "test-model",
            "source_content_length": len(source_content),
        },
    )
    recovered = (
        "## Research Readiness\n"
        "Decision: READY\n"
        "Core questions covered: plan price and billing period.\n"
        "Critical gaps: features and usage limits."
    )
    calls = []
    monkeypatch.setattr(
        research_pipeline, "complete_research_readiness",
        lambda brief, sources: calls.append((brief, sources)) or recovered,
    )

    result = research_pipeline.research_official_source(
        "readiness-recovery-topic",
        "Research official pricing.",
        "https://example.com/pricing",
        ["example.com"],
    )

    assert len(calls) == 1
    assert calls[0][0] == base
    assert "The Starter plan costs $20 per month." in result["research"]
    assert "Decision: READY" in result["research"]
    assert result["research"].count("## Claim-Level Evidence Map") == 1


def test_valid_hold_readiness_is_not_retried_as_ready(tmp_path, monkeypatch):
    setup_research_mocks(tmp_path, monkeypatch)
    held = (
        "## Claim-Level Evidence Map\n"
        "Claim: The Starter plan costs $20 per month.\n"
        "Source URL: https://example.com/pricing\n"
        "Exact quotation: The Starter plan costs $20 per month.\n"
        "Qualification: Monthly price as stated.\n"
        "Evidence status: DIRECT\n"
        "## Research Readiness\n"
        "Decision: HOLD\n"
        "Core questions covered: price only.\n"
        "Critical gaps: insufficient detail for a useful article."
    )
    monkeypatch.setattr(
        research_pipeline, "research",
        lambda prompt, source_content="": {
            "research": held, "model": "test-model",
            "source_content_length": len(source_content),
        },
    )
    recovery_calls = []
    monkeypatch.setattr(
        research_pipeline, "complete_research_readiness",
        lambda *args: recovery_calls.append(args),
    )

    with pytest.raises(ValueError, match="Research recommends HOLD"):
        research_pipeline.research_official_source(
            "readiness-hold-topic",
            "Research official pricing.",
            "https://example.com/pricing",
            ["example.com"],
        )
    assert recovery_calls == []


def test_failed_seed_fetches_still_consume_the_total_source_attempt_budget(
    tmp_path, monkeypatch
):
    setup_research_mocks(tmp_path, monkeypatch)
    from src import source_discovery

    seed_urls = [
        f"https://seed{i}.example/pricing" for i in range(10)
    ]
    discovered_urls = [
        f"https://discovered{i}.example/research" for i in range(5)
    ]
    attempted = []

    monkeypatch.setattr(
        source_discovery,
        "discover_official_source_urls",
        lambda **kwargs: discovered_urls,
    )

    def always_fail(url, approved_domains):
        attempted.append(url)
        raise RuntimeError("source unavailable")

    monkeypatch.setattr(research_pipeline, "fetch_official_page", always_fail)

    with pytest.raises(research_pipeline.InsufficientResearchEvidenceError):
        research_pipeline.research_official_source(
            "source-attempt-budget",
            "Research official pricing facts.",
            seed_urls[0],
            ["seed0.example"] + [f"seed{i}.example" for i in range(1, 10)],
            additional_source_urls=seed_urls[1:],
        )

    assert len(set(attempted)) == research_pipeline.MAX_RESEARCH_SOURCES
    assert set(attempted).issubset(set(seed_urls))
    assert not set(attempted).intersection(discovered_urls)


def test_research_rejects_symlinked_cache_directory_before_fetch(
    tmp_path, monkeypatch
):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(
        tmp_path, monkeypatch
    )
    outside = tmp_path / "outside-research"
    outside.mkdir()
    cache_dir.symlink_to(outside, target_is_directory=True)

    with pytest.raises(ValueError, match="cache path must not be a symbolic link"):
        research_pipeline.research_official_source(
            "example-topic",
            "Research pricing",
            "https://example.com/pricing",
            ["example.com"],
        )

    assert fetch_calls == []
    assert research_calls == []


def test_research_rejects_symlinked_cache_parent_before_fetch(
    tmp_path, monkeypatch
):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(
        tmp_path, monkeypatch
    )
    outside = tmp_path / "outside-parent"
    outside.mkdir()
    linked_parent = tmp_path / "linked-data"
    linked_parent.symlink_to(outside, target_is_directory=True)
    monkeypatch.setattr(
        research_pipeline, "CACHE_DIR", linked_parent / "research"
    )

    with pytest.raises(ValueError, match="cache path must not be a symbolic link"):
        research_pipeline.research_official_source(
            "example-topic",
            "Research pricing",
            "https://example.com/pricing",
            ["example.com"],
        )

    assert fetch_calls == []
    assert research_calls == []


def test_research_rejects_symlinked_topic_cache_before_reading(
    tmp_path, monkeypatch
):
    cache_dir, fetch_calls, research_calls = setup_research_mocks(
        tmp_path, monkeypatch
    )
    cache_dir.mkdir(parents=True)
    outside = tmp_path / "outside-cache.json"
    outside.write_text("{}", encoding="utf-8")
    (cache_dir / "example-topic.json").symlink_to(outside)

    with pytest.raises(ValueError, match="cache path must not be a symbolic link"):
        research_pipeline.research_official_source(
            "example-topic",
            "Research pricing",
            "https://example.com/pricing",
            ["example.com"],
        )

    assert fetch_calls == []
    assert research_calls == []



def test_claim_evidence_map_rejects_duplicate_claims_even_with_different_formatting():
    source = [{
        "source_url": "https://example.com/pricing",
        "requested_source_url": "https://example.com/pricing",
        "content": "The Starter plan costs $20 per month.",
    }]
    entry = (
        "Claim: Starter costs $20 monthly.\n"
        "Source URL: https://example.com/pricing\n"
        "Exact quotation: The Starter plan costs $20 per month.\n"
        "Qualification: Monthly billing.\n"
        "Evidence status: DIRECT\n"
    )
    duplicate = (
        "Claim:   STARTER costs $20 monthly.  \n"
        "Source URL: https://example.com/pricing\n"
        "Exact quotation: The Starter plan costs $20 per month.\n"
        "Qualification: Monthly billing.\n"
        "Evidence status: DIRECT\n"
    )
    brief = "## Claim-Level Evidence Map\n" + entry + "\n" + duplicate

    with pytest.raises(ValueError, match="duplicate factual claim"):
        research_pipeline.validate_claim_evidence_map(brief, source)



def test_claim_evidence_map_preserves_long_exact_quotes_and_qualifications():
    quote_text = "The Pro plan costs $20 per user per month. " * 30
    qualification_text = "Eligibility and billing qualification. " * 35
    source = [{
        "source_url": "https://example.com/pricing",
        "requested_source_url": "https://example.com/pricing",
        "content": quote_text,
    }]
    brief = (
        "## Claim-Level Evidence Map\n"
        "Claim: Pro pricing is $20 per user monthly.\n"
        "Source URL: https://example.com/pricing\n"
        f"Exact quotation: {quote_text}\n"
        f"Qualification: {qualification_text}\n"
        "Evidence status: DIRECT\n"
    )

    result = research_pipeline.validate_claim_evidence_map(brief, source)

    assert len(result[0]["quote"]) > 1000
    assert result[0]["quote"] == quote_text.strip()
    assert result[0]["qualification"] == qualification_text.strip()



def test_claim_evidence_map_preserves_multiline_qualifications():
    source = [{
        "source_url": "https://example.com/pricing",
        "requested_source_url": "https://example.com/pricing",
        "content": "The Pro plan costs $20 per user per month.",
    }]
    brief = (
        "## Claim-Level Evidence Map\n"
        "Claim: Pro costs $20 per user monthly.\n"
        "Source URL: https://example.com/pricing\n"
        "Exact quotation: The Pro plan costs $20 per user per month.\n"
        "Qualification: Price is per user, not per organization.\n"
        "The listed amount applies to monthly billing only.\n"
        "Regional taxes may apply.\n"
        "Evidence status: DIRECT\n"
    )

    result = research_pipeline.validate_claim_evidence_map(brief, source)

    assert result[0]["qualification"] == (
        "Price is per user, not per organization. "
        "The listed amount applies to monthly billing only. "
        "Regional taxes may apply."
    )


def test_quote_mismatch_error_preserves_complete_bounded_claim_and_quote():
    claim = "claim-" + ("c" * 10_100)
    quotation = "quote-" + ("q" * 30_100)
    error = research_pipeline.ClaimEvidenceQuoteMismatchError(
        "quote mismatch",
        claim=claim,
        source_url="https://vendor.example/pricing",
        quotation=quotation,
    )
    assert error.claim == claim[:10_000]
    assert error.quotation == quotation[:30_000]
    assert error.source_url == "https://vendor.example/pricing"


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1/pricing",
        "https://10.0.0.1/pricing",
        "https://169.254.169.254/latest/meta-data",
        "https://[::1]/pricing",
        "https://localhost/pricing",
        "https://service.internal/pricing",
    ],
)
def test_basic_research_url_validation_rejects_local_and_private_hosts(url):
    assert research_pipeline.valid_https_url(url) is False

def test_quote_repair_recheck_diagnostic_distinguishes_same_and_next_claim():
    previous = {
        "claim": "Original claim one.",
        "source_url": "https://example.com/one",
    }

    same_claim = research_pipeline.ClaimEvidenceQuoteMismatchError(
        "quote mismatch",
        claim="Original claim one.",
        source_url="https://example.com/one",
    )
    next_claim = research_pipeline.ClaimEvidenceQuoteMismatchError(
        "quote mismatch",
        claim="Original claim two.",
        source_url="https://example.com/two",
    )

    same_result = research_pipeline._quote_repair_recheck_diagnostic(
        previous, same_claim
    )
    next_result = research_pipeline._quote_repair_recheck_diagnostic(
        previous, next_claim
    )

    assert same_result["status"] == "replacement_failed_exact_source_check"
    assert next_result["status"] == "replacement_verified_next_claim_mismatch"


def test_quote_mismatch_error_preserves_all_repair_diagnostics():
    error = research_pipeline.ClaimEvidenceQuoteMismatchError(
        "quote mismatch",
        claim="A supported claim.",
        source_url="https://example.com/pricing",
        quotation="A rejected quotation.",
        diagnostics=[
            {
                "attempt": 1,
                "status": "replacement_rejected",
                "detail": "The replacement did not match the fetched source.",
            },
            {
                "attempt": 2,
                "status": "replacement_failed_exact_source_check",
                "detail": "The merged replacement still failed deterministic source verification.",
            },
            {
                "attempt": 3,
                "status": "no_progress_downgraded_to_absent",
                "detail": "Repeated quote mismatch was downgraded.",
            },
        ],
    )

    assert len(error.diagnostics) == 3
    assert [item["status"] for item in error.diagnostics] == [
        "replacement_rejected",
        "replacement_failed_exact_source_check",
        "no_progress_downgraded_to_absent",
    ]
    assert "repair 1: replacement_rejected" in str(error)
    assert "repair 2: replacement_failed_exact_source_check" in str(error)
    assert "repair 3: no_progress_downgraded_to_absent" in str(error)



def test_source_quality_gate_exposes_reason_without_leaking_source_body(tmp_path, monkeypatch):
    _, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    audit = {
        "status": "review",
        "distinct_domain_count": 1,
        "minimum_domain_count": 2,
        "independent_domain_count": 0,
        "minimum_independent_domain_count": 1,
        "contradictions": [],
        "pricing_verification": {
            "stale_retrieval_sources": [],
            "stale_publisher_date_signal_sources": [],
            "future_publisher_date_signal_sources": [],
        },
        "prompt_injection": {"detected": False, "findings": []},
        "product_version_verification": {
            "conflict_detected": False, "versions_found": [],
        },
    }
    monkeypatch.setattr(
        research_pipeline, "evaluate_research_sources", lambda record: audit
    )

    with pytest.raises(research_pipeline.ResearchSourceQualityError) as caught:
        research_pipeline.research_official_source(
            "source-quality-diagnostic-topic",
            "Research official SaaS pricing facts.",
            "https://example.com/pricing",
            ["example.com"],
        )

    message = str(caught.value)
    assert "status=review" in message
    assert "distinct_domains=1/2" in message
    assert "independent_domains=0/1" in message
    assert "Official pricing information." not in message
    assert research_calls == []
    assert len(fetch_calls) == 1


def test_source_quality_summary_reports_blocked_injection_source_without_body():
    summary = research_pipeline._summarize_source_quality_audit({
        "status": "blocked",
        "prompt_injection": {
            "detected": True,
            "findings": [{
                "source_url": "https://publisher.example/article",
                "matched_pattern": "ignore previous instructions",
                "excerpt": "SECRET PAGE BODY MUST NOT APPEAR",
            }],
        },
    })

    assert "status=blocked" in summary
    assert "prompt_injection_findings=1" in summary
    assert "https://publisher.example/article" in summary
    assert "SECRET PAGE BODY MUST NOT APPEAR" not in summary

def test_stale_publisher_date_excludes_only_that_source_and_preserves_others():
    records = [
        {"source_url": "https://fresh.example/pricing", "content": "Fresh evidence."},
        {"source_url": "https://stale.example/pricing", "content": "Old evidence."},
        {"source_url": "https://other.example/report", "content": "Other evidence."},
    ]
    audit = {"pricing_verification": {
        "stale_publisher_date_signal_sources": ["https://stale.example/pricing"]
    }}
    retained, excluded = research_pipeline._exclude_stale_publisher_date_sources(
        records, audit
    )
    assert [item["source_url"] for item in retained] == [
        "https://fresh.example/pricing", "https://other.example/report"
    ]
    assert excluded == ["https://stale.example/pricing"]


def test_stale_publisher_date_with_no_flagged_sources_keeps_all_sources():
    records = [{"source_url": "https://fresh.example/pricing"}]
    retained, excluded = research_pipeline._exclude_stale_publisher_date_sources(
        records, {"pricing_verification": {
            "stale_publisher_date_signal_sources": []
        }}
    )
    assert retained == records
    assert excluded == []


def test_consensus_outlier_page_is_excluded_but_matching_sources_are_kept():
    records = [
        {"source_url": "https://review-a.example/pricing", "content": "Price $50."},
        {"source_url": "https://review-b.example/pricing", "content": "Price $50."},
        {"source_url": "https://review-c.example/pricing", "content": "Price $75."},
    ]
    audit = {"pricing_consensus_resolutions": [{
        "agreed_amount": 50,
        "excluded_outlier_source_urls": ["https://review-c.example/pricing"],
    }]}
    retained, excluded = research_pipeline._exclude_ambiguous_same_source_price_pages(
        records, audit
    )
    assert [item["source_url"] for item in retained] == [
        "https://review-a.example/pricing", "https://review-b.example/pricing"
    ]
    assert excluded == ["https://review-c.example/pricing"]


def test_ambiguous_same_source_price_page_is_excluded_without_dropping_other_evidence():
    records = [
        {"source_url": "https://syncgtm.com/blog/hubspot-review", "content": "Ambiguous prices."},
        {"source_url": "https://vendor.example/pricing", "content": "Vendor evidence."},
        {"source_url": "https://reviewer.example/hubspot", "content": "Independent evidence."},
    ]
    audit = {"same_source_price_variants": [{
        "source_urls": ["https://syncgtm.com/blog/hubspot-review"],
        "source_role": ["unclassified_publisher"],
    }]}
    retained, excluded = research_pipeline._exclude_ambiguous_same_source_price_pages(
        records, audit
    )
    assert [item["source_url"] for item in retained] == [
        "https://vendor.example/pricing", "https://reviewer.example/hubspot"
    ]
    assert excluded == ["https://syncgtm.com/blog/hubspot-review"]


def test_no_ambiguous_same_source_price_variants_keeps_all_sources():
    records = [{"source_url": "https://fresh.example/pricing"}]
    retained, excluded = research_pipeline._exclude_ambiguous_same_source_price_pages(
        records, {"same_source_price_variants": []}
    )
    assert retained == records
    assert excluded == []



def test_excluding_the_only_ambiguous_source_returns_structured_evidence_failure(
    tmp_path, monkeypatch
):
    _, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    only_url = "https://syncgtm.com/blog/hubspot-review"
    audit = {
        "status": "review",
        "same_source_price_variants": [{
            "source_urls": [only_url],
            "source_role": ["unclassified_publisher"],
        }],
        "pricing_verification": {"stale_publisher_date_signal_sources": []},
    }
    monkeypatch.setattr(
        research_pipeline, "evaluate_research_sources", lambda record: audit
    )

    with pytest.raises(
        research_pipeline.InsufficientResearchEvidenceError,
        match="Evidence exclusions left 0/1 required fetched source",
    ) as caught:
        research_pipeline.research_official_source(
            "ambiguous-only-pricing-source",
            "Research verified HubSpot pricing facts.",
            only_url,
            ["syncgtm.com", "hubspot.com"],
        )

    assert caught.value.diagnostics["actual_sources"] == 0
    assert caught.value.diagnostics["excluded_ambiguous_price_sources"] == [only_url]
    assert len(fetch_calls) == 1
    assert research_calls == []


def test_ambiguous_price_source_is_removed_before_research_and_survivors_are_reaudited(
    tmp_path, monkeypatch
):
    _, fetch_calls, research_calls = setup_research_mocks(tmp_path, monkeypatch)
    original_audit = research_pipeline.evaluate_research_sources
    audit_inputs = []

    def audit_with_ambiguous_first_page(record):
        urls = [item["source_url"] for item in record["sources"]]
        audit_inputs.append(urls)
        if "https://syncgtm.com/blog/hubspot-review" in urls:
            return {
                "status": "review",
                "same_source_price_variants": [{
                    "source_urls": ["https://syncgtm.com/blog/hubspot-review"],
                }],
                "pricing_verification": {"stale_publisher_date_signal_sources": []},
            }
        return original_audit(record)

    monkeypatch.setattr(
        research_pipeline, "evaluate_research_sources", audit_with_ambiguous_first_page
    )
    result = research_pipeline.research_official_source(
        "ambiguous-third-party-pricing-page",
        "Research verified pricing facts.",
        "https://syncgtm.com/blog/hubspot-review",
        ["syncgtm.com", "vendor.example"],
        ["https://vendor.example/pricing"],
    )

    assert len(audit_inputs) == 2
    assert audit_inputs[0] == [
        "https://syncgtm.com/blog/hubspot-review", "https://vendor.example/pricing"
    ]
    assert audit_inputs[1] == ["https://vendor.example/pricing"]
    assert len(fetch_calls) == 2
    assert len(research_calls) == 1
    assert "syncgtm.com/blog/hubspot-review" not in result["source_content"]
    assert "vendor.example/pricing" in result["source_content"]




def test_pricing_only_source_review_is_allowed_to_reach_writer_but_other_reviews_are_not():
    from src.research_pipeline import _pricing_only_review_can_continue

    pricing_review = {
        "status": "review",
        "source_count": 2,
        "minimum_source_count": 1,
        "prompt_injection": {"detected": False},
        "distinct_domain_count": 2,
        "minimum_domain_count": 2,
        "independent_domain_count": 1,
        "minimum_independent_domain_count": 1,
        "pricing_verification": {
            "stale_retrieval_sources": [],
            "stale_publisher_date_signal_sources": [],
            "future_publisher_date_signal_sources": [],
        },
        "product_version_verification": {"conflict_detected": False},
        "contradictions": [{
            "plan": "pro",
            "billing_period": "monthly",
            "product_scope": "product",
            "amounts": [20, 200],
        }],
        "same_source_price_variants": [],
    }
    assert _pricing_only_review_can_continue(pricing_review) is True

    stale_review = {
        **pricing_review,
        "pricing_verification": {
            **pricing_review["pricing_verification"],
            "stale_retrieval_sources": ["https://vendor.example/pricing"],
        },
    }
    assert _pricing_only_review_can_continue(stale_review) is False

    under_sourced_review = {
        **pricing_review,
        "distinct_domain_count": 1,
    }
    assert _pricing_only_review_can_continue(under_sourced_review) is False

    injection_review = {
        **pricing_review,
        "prompt_injection": {"detected": True},
    }
    assert _pricing_only_review_can_continue(injection_review) is False


def test_research_readiness_accepts_outer_markdown_code_fence():
    brief = """```markdown
## Research Readiness
Decision: READY
Core questions covered: Current plan pricing and billing basis.
Critical gaps: Independent corroboration is not available.
```"""
    result = research_pipeline.validate_research_readiness(brief)
    assert result["decision"] == "READY"
    assert "Current plan pricing" in result["core_questions_covered"]


def test_research_readiness_holds_when_requested_pricing_details_remain_critical_gaps():
    brief = """## Research Readiness
Decision: READY
Core questions covered: Subscription purchasing options and usage-based billing.
Critical gaps: Exact transaction fees and specific pricing tiers are not stated.
"""
    with pytest.raises(ValueError, match="requested pricing details remain critical gaps"):
        research_pipeline.validate_research_readiness(
            brief,
            title="Stripe Billing exact pricing tiers and transaction fees",
            prompt="Verify exact transaction fees, pricing tiers, and monthly costs.",
        )


def test_research_readiness_allows_gaps_outside_a_narrowed_topic_scope():
    brief = """## Research Readiness
Decision: READY
Core questions covered: Subscription pricing options and billing basis.
Critical gaps: Geographic tax exclusions and independent corroboration are not available.
"""
    result = research_pipeline.validate_research_readiness(
        brief,
        title="Subscription pricing options",
        prompt="Explain the available subscription pricing options.",
    )
    assert result["decision"] == "READY"


def test_source_quality_rejects_unrelated_vendor_pricing_page_contamination():
    content = """Stripe Billing | Recurring Payments & Subscription Solutions
    Monetize faster with Stripe Billing.
    queried.com/pricing
    Queried Products Pricing Contact
    Starter Professional Enterprise
    Queried billing plans and Queried pricing details.
    """
    problem = research_pipeline.source_content_quality_problem(
        content,
        "https://stripe.com/billing",
        ["stripe.com"],
    )
    assert problem is not None
    assert "unrelated vendor pricing page" in problem


def test_source_quality_allows_normal_external_pricing_links():
    content = """Stripe Billing
    Manage subscription billing and pricing with Stripe.
    See partner documentation at https://example.com/pricing for details.
    """
    assert research_pipeline.source_content_quality_problem(
        content,
        "https://stripe.com/billing",
        ["stripe.com"],
    ) is None
