import pytest

from src.article_repair_agent import (
    MAX_REPAIR_FACT_CHECK_REPORT_CHARS,
    _serialize_fact_check_report,
    _normalise_quote,
    _source_records,
    repair_article,
)


def test_repair_quote_matching_normalizes_newlines_and_repeated_spaces():
    source = "The Basic plan costs $10 monthly."
    quote = "The Basic plan costs\n   $10 monthly."
    assert _normalise_quote(quote) == _normalise_quote(source)


def test_repair_agent_requires_validated_official_source_evidence():
    with pytest.raises(ValueError):
        _source_records({"sources": []})


def test_repair_agent_uses_only_supplied_official_source_records():
    records = _source_records({
        "sources": [{
            "source_url": "https://vendor.example/pricing",
            "checked_at": "2026-12-10T00:00:00Z",
            "content": "The Basic plan costs $10 monthly.",
        }]
    })
    assert len(records) == 1
    assert records[0]["source_url"] == "https://vendor.example/pricing"
    assert "costs $10" in records[0]["content"]


def test_repair_agent_rejects_non_https_source():
    with pytest.raises(ValueError):
        _source_records({
            "sources": [{
                "source_url": "http://vendor.example/pricing",
                "checked_at": "2026-12-10T00:00:00Z",
                "content": "Pricing details.",
            }]
        })


def test_repair_agent_accepts_complete_large_fact_check_reports():
    report = {
        "passed": False,
        "findings": [
            {
                "sentence_number": index,
                "sentence": "A factual statement that needs checking. " * 2,
                "verdict": "unsupported",
                "source_url": "https://vendor.example/pricing",
                "evidence_quote": "Evidence excerpt. " * 10,
                "reason": "The official source does not establish the claim. " * 3,
                "instruction": "FIX this claim using supplied evidence or remove it.",
            }
            for index in range(1, 151)
        ],
    }

    serialized = _serialize_fact_check_report(report)

    assert len(serialized) > 24000
    assert len(serialized) <= MAX_REPAIR_FACT_CHECK_REPORT_CHARS
    assert serialized.count('"sentence_number"') == 150


def test_repair_agent_rejects_oversized_fact_check_report_without_truncating():
    with pytest.raises(ValueError, match="exceeds the repair limit"):
        _serialize_fact_check_report({
            "findings": [{"sentence": "x" * (MAX_REPAIR_FACT_CHECK_REPORT_CHARS + 1)}]
        })


def _repair_inputs():
    return {
        "sources": [{
            "source_url": "https://vendor.example/pricing",
            "checked_at": "2026-12-10T00:00:00Z",
            "content": "The Basic plan costs $10 monthly.",
        }],
        "claim_evidence_map": [{
            "claim": "The Basic plan costs $10 monthly.",
            "source_url": "https://vendor.example/pricing",
            "quote": "The Basic plan costs $10 monthly.",
            "qualification": "Monthly price as stated.",
            "evidence_status": "DIRECT",
        }],
    }


def test_repair_agent_requires_claim_level_evidence_map():
    record = _repair_inputs()
    record.pop("claim_evidence_map")
    with pytest.raises(ValueError, match="claim-level evidence map"):
        repair_article(
            article="# Draft\\n\\nA short draft.",
            research_record=record,
            diagnostics={},
            title="Pricing Guide",
            primary_keyword="pricing",
        )


def test_repair_agent_rejects_direct_claim_quote_missing_from_source():
    record = _repair_inputs()
    record["claim_evidence_map"][0]["quote"] = "The Enterprise plan is free."
    with pytest.raises(ValueError, match="without matching source evidence"):
        repair_article(
            article="# Draft\\n\\nA short draft.",
            research_record=record,
            diagnostics={},
            title="Pricing Guide",
            primary_keyword="pricing",
        )

def test_repair_agent_retains_more_than_five_source_records():
    record = {
        "sources": [
            {
                "source_url": f"https://vendor.example/pricing/section-{index}",
                "checked_at": "2026-12-10T00:00:00Z",
                "content": f"Official pricing evidence section {index}.",
            }
            for index in range(1, 7)
        ]
    }

    records = _source_records(record)

    assert len(records) == 6
    assert records[-1]["source_url"].endswith("section-6")
    assert records[-1]["content"] == "Official pricing evidence section 6."
