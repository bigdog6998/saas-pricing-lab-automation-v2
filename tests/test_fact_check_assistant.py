import pytest

from src.fact_check_assistant import build_fact_check_report


def test_fact_checker_builds_actionable_sentence_level_rewriter_feedback():
    article = "The Pro plan costs $20 monthly. The vendor guarantees uptime."
    audit = {
        "passed": False,
        "coverage_missing_count": 0,
        "coverage_unexpected_count": 0,
        "sentences": [
            {
                "text": "The Pro plan costs $20 monthly.",
                "verdict": "supported",
                "source_url": "https://vendor.example/pricing",
                "quote": "The Pro plan costs $20 monthly.",
                "reason": "Exact official pricing evidence.",
            },
            {
                "text": "The vendor guarantees uptime.",
                "verdict": "unsupported",
                "source_url": "",
                "quote": "",
                "reason": "No uptime guarantee appears in the source.",
            },
        ],
    }
    research = {
        "source_url": "https://vendor.example/pricing",
        "sources": [{"source_url": "https://vendor.example/pricing"}],
    }

    report = build_fact_check_report(article, audit, research)

    assert report["status"] == "corrections_required"
    assert report["summary"]["supported"] == 1
    assert report["summary"]["unsupported"] == 1
    assert report["findings"][0]["instruction"].startswith("KEEP")
    assert report["findings"][1]["instruction"].startswith("FIX")
    assert "independently fact-checked again" in report["rewriter_instructions"][-1]


def test_fact_checker_does_not_upgrade_an_unsupported_claim():
    audit = {
        "passed": False,
        "sentences": [{
            "text": "The plan includes SSO.",
            "verdict": "uncertain",
            "source_url": "",
            "quote": "",
            "reason": "Source does not say.",
        }],
    }
    report = build_fact_check_report(
        "The plan includes SSO.",
        audit,
        {"source_url": "https://vendor.example/pricing"},
    )

    assert report["passed"] is False
    assert report["findings"][0]["verdict"] == "uncertain"
    assert report["findings"][0]["instruction"].startswith("FIX")


@pytest.mark.parametrize("bad_audit", [None, {}, {"passed": "yes"}])
def test_fact_checker_rejects_incomplete_audit(bad_audit):
    with pytest.raises(ValueError):
        build_fact_check_report(
            "A draft sentence.",
            bad_audit,
            {"source_url": "https://vendor.example/pricing"},
        )
