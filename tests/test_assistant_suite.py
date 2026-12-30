import pytest

from src import research_guardrails

@pytest.fixture(autouse=True)
def legacy_single_source_assistant_tests(monkeypatch):
    monkeypatch.setattr(research_guardrails, "MIN_RESEARCH_SOURCES", 1)

from src.assistant_suite import (
    editorial_assistant,
    seo_assistant,
    source_monitor_assistant,
    pricing_change_assistant,
    compliance_assistant,
    security_assistant,
    performance_assistant,
    run_assistant_suite,
)


URL = "https://vendor.example/pricing"
TEXT = "The Basic plan costs $10 per month and includes project management features."


def record(content=TEXT, checked="2026-12-10T12:00:00+00:00"):
    return {
        "source_url": URL,
        "checked_at": checked,
        "source_content": content,
        "research": (
            "## Claim-Level Evidence Map\n"
            "Claim: Source text verified for this audit fixture.\n"
            f"Source URL: {URL}\n"
            f"Exact quotation: {content}\n"
            "Qualification: Fixture source wording only.\n"
            "Evidence status: DIRECT\n"
        ),
        "claim_evidence_map": [{
            "claim": "Source text verified for this audit fixture.",
            "source_url": URL,
            "quote": content,
            "qualification": "Fixture source wording only.",
            "evidence_status": "DIRECT",
        }],
        "sources": [{"source_url": URL, "checked_at": checked, "content": content}],
    }


def audit(passed=True):
    return {
        "passed": passed,
        "supported_count": 1,
        "sentence_count": 1,
        "errors": [] if passed else ["unsupported claim"],
        "sentences": [{
            "text": "This service is SOC 2 certified.",
            "verdict": "supported" if passed else "unsupported",
        }],
    }


def test_editorial_assistant_reports_readability_without_inventing_facts():
    result = editorial_assistant("# Guide\n\n" + ("Useful software guidance. " * 80))
    assert result["word_count"] > 100
    assert result["sentence_count"] > 0
    assert "status" in result


def test_seo_assistant_does_not_invent_search_metrics():
    result = seo_assistant("Compare plans and features.\n## Pricing", "CRM pricing guide", "CRM pricing")
    assert result["search_volume"] is None
    assert result["keyword_difficulty"] is None
    assert result["heading_count"] == 1


def test_seo_assistant_flags_missing_keyword_and_headings():
    result = seo_assistant("Plain article text.", "Guide", "CRM pricing")
    assert result["status"] == "review"
    assert len(result["warnings"]) >= 2


def test_source_monitor_accepts_valid_https_and_timestamp():
    result = source_monitor_assistant(record())
    assert result["status"] == "pass"
    assert result["source_count"] == 1
    assert result["snapshots"][0]["content_sha256"]


def test_source_monitor_fails_closed_on_invalid_url():
    bad = record()
    bad["source_url"] = "http://vendor.example/pricing"
    bad["sources"][0]["source_url"] = bad["source_url"]
    with pytest.raises(ValueError):
        source_monitor_assistant(bad)


def test_source_monitor_flags_stale_evidence():
    result = source_monitor_assistant(record(checked="2020-01-01T00:00:00+00:00"))
    assert result["status"] == "review"
    assert result["warnings"]


def test_source_monitor_flags_changed_source_snapshot():
    old = record("The Basic plan costs $9 per month.")
    new = record("The Basic plan costs $10 per month.")
    result = source_monitor_assistant(new, old)
    assert result["status"] == "review"
    assert result["snapshots"][0]["changed_since_checkpoint"] is True
    assert pricing_change_assistant(result)["status"] == "review"


def test_compliance_assistant_flags_unsupported_certification_claim():
    result = compliance_assistant("The service is SOC 2 certified.", {"sentences": []})
    assert result["status"] == "review"
    assert result["unsupported_high_risk_phrases"]


def test_compliance_assistant_does_not_flag_when_supported_sentence_is_audited():
    sentence = "The service is SOC 2 certified."
    result = compliance_assistant(sentence, {"sentences": [
        {"text": sentence, "verdict": "supported"}
    ]})
    assert result["status"] == "pass"


def test_security_assistant_detects_api_key_pattern():
    result = security_assistant("Example leaked key: AIza" + "A" * 35, record())
    assert result["status"] == "blocked"


def test_security_assistant_accepts_normal_article():
    result = security_assistant("Compare documented plan features.", record())
    assert result["status"] == "pass"


def test_performance_assistant_is_honest_when_not_connected():
    result = performance_assistant()
    assert result["status"] == "not_configured"
    assert result["impressions"] is None


def test_performance_assistant_validates_search_console_export():
    result = performance_assistant({"impressions": 100, "clicks": 5, "position": 8.2})
    assert result["status"] == "pass"
    assert result["ctr"] == 0.05


def test_performance_assistant_rejects_negative_metrics():
    assert performance_assistant({"impressions": -1, "clicks": 0})["status"] == "blocked"


def test_coordinator_requires_evidence_audit():
    with pytest.raises(ValueError):
        run_assistant_suite("Article.", "Title", "keyword", record(), {})


def test_coordinator_aggregates_all_assistants_and_blocks_unsupported_claims():
    result = run_assistant_suite(
        "The service is SOC 2 certified.\n\n## Overview\nUseful guidance.",
        "CRM pricing guide",
        "CRM pricing",
        record(),
        {"passed": False, "supported_count": 0, "sentence_count": 2, "errors": ["unsupported"]},
    )
    assert result["passed"] is False
    assert result["disposition"] == "blocked"
    assert "fact_checker" in result["blocking_assistants"]
    assert set(result["assistants"]) == {
        "fact_checker", "source_monitor", "pricing_monitor", "editorial",
        "seo", "compliance", "security", "performance"
    }



def test_coordinator_rejects_stale_or_tampered_source_quality_audit():
    sentence = "The Basic plan costs $10 per month."
    research = record()
    research["source_quality_audit"] = {
        "status": "pass",
        "source_count": 999,
        "average_authority_score": 1.0,
    }
    with pytest.raises(ValueError, match="does not match the current fetched evidence"):
        run_assistant_suite(
            sentence + "\n\n## Pricing\nCompare documented plans.",
            "CRM pricing guide",
            "CRM pricing",
            research,
            {
                "passed": True,
                "supported_count": 1,
                "sentence_count": 1,
                "errors": [],
                "sentences": [{
                    "text": sentence,
                    "verdict": "supported",
                    "source_url": URL,
                    "quote": "The Basic plan costs $10 per month",
                }],
            },
        )


def test_coordinator_accepts_elapsed_time_in_source_quality_age_counters():
    from src.research_guardrails import evaluate_research_sources

    research = record(checked="2026-12-22T12:00:00+00:00")
    saved = evaluate_research_sources(research)
    # These are presentation-age counters, not changes to the source or policy.
    saved["pricing_verification"]["checks"][0]["retrieval_age_days"] = 1
    research["source_quality_audit"] = saved

    sentence = "The Basic plan costs $10 per month."
    result = run_assistant_suite(
        sentence + "\\n\\n## Pricing\\nCompare documented plans.",
        "CRM pricing guide",
        "CRM pricing",
        research,
        {
            "passed": True,
            "supported_count": 1,
            "sentence_count": 1,
            "errors": [],
            "sentences": [{
                "text": sentence,
                "verdict": "supported",
                "source_url": URL,
                "quote": "The Basic plan costs $10 per month",
            }],
        },
    )
    assert result["source_quality_audit"]["source_count"] == 1


def test_coordinator_still_rejects_changed_source_hash_in_saved_audit():
    from src.research_guardrails import evaluate_research_sources

    research = record(checked="2026-12-22T12:00:00+00:00")
    research["source_quality_audit"] = evaluate_research_sources(research)
    research["source_quality_audit"]["source_hashes"][0]["sha256"] = "0" * 64

    sentence = "The Basic plan costs $10 per month."
    with pytest.raises(ValueError, match="does not match the current fetched evidence"):
        run_assistant_suite(
            sentence + "\\n\\n## Pricing\\nCompare documented plans.",
            "CRM pricing guide",
            "CRM pricing",
            research,
            {
                "passed": True,
                "supported_count": 1,
                "sentence_count": 1,
                "errors": [],
                "sentences": [{
                    "text": sentence,
                    "verdict": "supported",
                    "source_url": URL,
                    "quote": "The Basic plan costs $10 per month",
                }],
            },
        )


def test_coordinator_recomputes_source_quality_when_no_snapshot_is_saved():
    sentence = "The Basic plan costs $10 per month."
    research = record()
    result = run_assistant_suite(
        sentence + "\n\n## Pricing\nCompare documented plans.",
        "CRM pricing guide",
        "CRM pricing",
        research,
        {
            "passed": True,
            "supported_count": 1,
            "sentence_count": 1,
            "errors": [],
            "sentences": [{
                "text": sentence,
                "verdict": "supported",
                "source_url": URL,
                "quote": "The Basic plan costs $10 per month",
            }],
        },
    )
    assert result["source_quality_audit"]["source_count"] == 1


def test_changed_pricing_source_requires_review_even_when_claim_audit_passes():
    old = record("The Basic plan costs $9 per month.")
    result = run_assistant_suite(
        "The Basic plan costs $10 per month.\n\n## Pricing\nCompare plans.",
        "Pricing guide",
        "pricing",
        record("The Basic plan costs $10 per month."),
        {"passed": True, "supported_count": 1, "sentence_count": 1, "errors": [], "sentences": [
            {"text": "The Basic plan costs $10 per month.", "verdict": "supported", "source_url": URL, "quote": "The Basic plan costs $10 per month"}
        ]},
        previous_research=old,
    )
    assert result["passed"] is False
    assert result["disposition"] == "review"
    assert "pricing_monitor" in result["review_assistants"]



def test_editorial_warnings_are_advisory_not_a_factual_rejection():
    result = run_assistant_suite(
        "## Overview\n\n" + ("A long but factual paragraph about documented plans and features. " * 40),
        "CRM pricing guide",
        "CRM pricing",
        record(),
        {"passed": True, "supported_count": 1, "sentence_count": 1, "errors": [], "sentences": [
            {"text": "A long but factual paragraph about documented plans and features.", "verdict": "supported", "source_url": URL, "quote": TEXT}
        ]},
    )
    assert result["assistants"]["editorial"]["warnings"]
    assert result["passed"] is True
    assert "editorial" in result["advisory_assistants"]




def test_compliance_normalizes_whitespace_when_matching_audited_claim():
    sentence = "The service is SOC 2 certified."
    result = compliance_assistant(
        sentence,
        {"sentences": [{
            "text": "The service is SOC 2   certified.",
            "verdict": "supported",
        }]},
    )
    assert result["status"] == "pass"
    assert result["unsupported_high_risk_phrases"] == []



def test_compliance_does_not_borrow_support_from_another_sentence():
    result = compliance_assistant(
        "The service is SOC 2 certified. The company provides a certification overview.",
        {"sentences": [
            {"text": "The company provides a certification overview.", "verdict": "supported"}
        ]},
    )
    assert result["status"] == "review"
    assert result["unsupported_high_risk_phrases"]


def test_fact_checker_exposes_bounded_evidence_failure_counts():
    result = run_assistant_suite(
        "A vendor offers a feature.\n\n## Overview\nUseful guidance.",
        "CRM pricing guide",
        "CRM pricing",
        record(),
        {
            "passed": False,
            "supported_count": 0,
            "sentence_count": 2,
            "errors": ["unsupported claim"],
            "failure_issue_counts": {
                "unsupported_claim": 1,
                "factual_claim_mislabeled_non_factual": 1,
                "unsafe_unrecognized_code": 99,
            },
        },
    )
    fact_checker = result["assistants"]["fact_checker"]
    assert fact_checker["failure_issue_counts"] == {
        "unsupported_claim": 1,
        "factual_claim_mislabeled_non_factual": 1,
    }


def test_source_monitor_flags_new_official_source_for_review():
    old = record()
    new = record()
    new["sources"] = [
        *new["sources"],
        {
            "source_url": "https://vendor.example/billing",
            "checked_at": "2026-12-10T12:00:00+00:00",
            "content": "Official billing and renewal terms.",
        },
    ]
    result = source_monitor_assistant(new, old)
    assert result["status"] == "review"
    assert result["added_source_urls"] == ["https://vendor.example/billing"]
    assert result["automatic_update_allowed"] is False
    pricing = pricing_change_assistant(result)
    assert pricing["status"] == "review"
    assert pricing["added_source_urls"] == ["https://vendor.example/billing"]
    assert pricing["automatic_update_allowed"] is False


def test_source_monitor_flags_removed_official_source_for_review():
    current = record()
    previous = record()
    previous["sources"] = [
        *previous["sources"],
        {
            "source_url": "https://vendor.example/limits",
            "checked_at": "2026-12-10T12:00:00+00:00",
            "content": "Official plan limits.",
        },
    ]
    result = source_monitor_assistant(current, previous)
    assert result["status"] == "review"
    assert result["removed_source_urls"] == ["https://vendor.example/limits"]
    pricing = pricing_change_assistant(result)
    assert pricing["status"] == "review"
    assert pricing["removed_source_urls"] == ["https://vendor.example/limits"]


def test_source_monitor_does_not_call_initial_sources_new():
    result = source_monitor_assistant(record())
    assert result["status"] == "pass"
    assert result["added_source_urls"] == []
    assert result["removed_source_urls"] == []
    assert result["snapshots"][0]["added_since_checkpoint"] is False


def test_pricing_change_assistant_rejects_malformed_snapshot_report():
    with pytest.raises(ValueError, match="invalid source snapshots"):
        pricing_change_assistant({"snapshots": "not-a-list"})


def test_source_monitor_accepts_full_ten_source_research_inventory():
    research = record()
    research["sources"] = [
        {
            "source_url": (
                URL if index == 0
                else f"https://vendor.example/source-{index}"
            ),
            "checked_at": "2026-12-10T12:00:00+00:00",
            "content": TEXT if index == 0 else f"Official evidence page {index}.",
        }
        for index in range(10)
    ]
    result = source_monitor_assistant(research)
    assert result["status"] == "pass"
    assert result["source_count"] == 10

def test_low_weighted_confidence_score_is_diagnostic_not_a_gate(monkeypatch):
    from src import assistant_suite

    monkeypatch.setattr(
        assistant_suite,
        "confidence_score",
        lambda *args: {
            "score": 0.20,
            "passed_threshold": False,
            "issue_codes": ["weighted_confidence_below_0_70"],
        },
    )
    sentence = "The Basic plan costs $10 per month."
    result = run_assistant_suite(
        sentence + "\\n\\n## Pricing\\nCompare documented plans.",
        "CRM pricing guide",
        "CRM pricing",
        record(),
        {
            "passed": True,
            "supported_count": 1,
            "sentence_count": 1,
            "non_factual_count": 0,
            "errors": [],
            "sentences": [{
                "text": sentence,
                "verdict": "supported",
                "source_url": URL,
                "quote": "The Basic plan costs $10 per month",
            }],
        },
    )
    assert result["passed"] is True
    assert result["confidence"]["score"] == 0.20
    assert result["confidence"]["role"] == "diagnostic_only"
    assert "confidence_score" not in result["blocking_assistants"]

