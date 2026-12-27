import pytest

from src.fact_check_assistant import (
    build_fact_check_report as _build_fact_check_report,
    attach_deterministic_number_findings,
)


DEFAULT_URL = "https://vendor.example/pricing"
DEFAULT_SOURCE = "Verified reference claim is supported by source."


def build_fact_check_report(article, audit, research):
    research = dict(research)
    reviewed = audit.get("sentences", []) if isinstance(audit, dict) else []
    default_quote = next((
        item.get("quote") for item in reviewed
        if isinstance(item, dict) and item.get("verdict") == "supported"
        and isinstance(item.get("quote"), str) and item.get("quote").strip()
    ), DEFAULT_SOURCE)
    sources = research.get("sources")
    if not isinstance(sources, list) or not sources:
        sources = [{"source_url": research.get("source_url") or DEFAULT_URL, "content": default_quote}]
    else:
        sources = [dict(item) for item in sources]
        for item in sources:
            item.setdefault("content", default_quote)
    research["sources"] = sources
    url = sources[0]["source_url"]
    quote = sources[0]["content"]
    research["research"] = (
        "## Claim-Level Evidence Map\n"
        "Claim: Verified reference claim\n"
        f"Source URL: {url}\n"
        f"Exact quotation: {quote}\n"
        "Qualification: Reference evidence only.\n"
        "Evidence status: DIRECT\n"
    )
    research["claim_evidence_map"] = [{
        "claim": "Verified reference claim", "source_url": url,
        "quote": quote, "qualification": "Reference evidence only.",
        "evidence_status": "DIRECT",
    }]
    return _build_fact_check_report(article, audit, research)


def test_fact_checker_builds_actionable_sentence_level_repair_feedback():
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
    assert report["findings"][1]["issue_type"] == "unsupported_fact"
    assert "relevant replacement fact" in report["findings"][1]["instruction"]
    assert report["findings"][1]["repair_action"] == "replace_with_verified_relevant_fact_or_remove"
    assert report["summary"]["unsupported_facts"] == 1
    assert "independently fact-checked again" in report["repair_instructions"][-1]
    assert "rewriter_instructions" not in report
    assert "return a rewritten article" in report["repair_instructions"][0]


def test_fact_checker_blocks_coverage_mismatch_even_if_audit_claims_passed():
    report = build_fact_check_report(
        "First sentence. Second sentence.",
        {
            "passed": True,
            "errors": [],
            "sentences": [{
                "text": "First sentence.",
                "verdict": "non_factual",
                "source_url": "",
                "quote": "",
                "reason": "Advice.",
            }],
        },
        {"sources": []},
    )

    assert report["passed"] is False
    assert report["status"] == "corrections_required"
    assert report["summary"]["coverage_missing"] == 1
    assert any(
        issue["type"] == "sentence_coverage_mismatch"
        for issue in report["audit_issues"]
    )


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
    assert report["findings"][0]["issue_type"] == "insufficient_or_ambiguous_evidence"
    assert report["summary"]["insufficient_evidence"] == 1


def test_fact_checker_explains_sentence_coverage_and_duplicate_issues():
    article = "First sentence. Second sentence. Second sentence."
    audit = {
        "passed": False,
        "errors": ["Evidence review sentence coverage does not match the article."],
        "sentences": [
            {"text": "First sentence.", "verdict": "non_factual"},
            {"text": "Unexpected sentence.", "verdict": "unsupported"},
            {"text": "Unexpected sentence.", "verdict": "unsupported"},
        ],
    }

    report = build_fact_check_report(article, audit, {"sources": []})

    assert report["summary"]["coverage_missing"] == 2
    assert report["summary"]["coverage_unexpected"] == 2
    assert report["summary"]["article_duplicate_sentences"] == 1
    assert report["summary"]["audit_duplicate_records"] == 1
    assert {item["type"] for item in report["audit_issues"]} == {
        "finding_integrity_failure",
        "sentence_coverage_mismatch",
        "duplicate_audit_records",
        "duplicate_article_sentences",
        "evidence_audit_errors",
    }
    assert report["audit_issues"][-1]["errors"] == [
        "Evidence review sentence coverage does not match the article."
    ]
    assert any("coverage" in item.lower() for item in report["repair_instructions"])


def test_fact_checker_preserves_complete_long_sentence_for_exact_repair_matching():
    sentence = "The product claim is " + ("not supported by the official source " * 30) + "so it must be removed."
    report = build_fact_check_report(
        sentence,
        {
            "passed": False,
            "sentences": [{
                "text": sentence,
                "verdict": "unsupported",
                "source_url": "",
                "quote": "",
                "reason": "The source does not establish this claim.",
            }],
        },
        {"sources": []},
    )
    assert report["findings"][0]["sentence"] == sentence


def test_fact_checker_supports_more_than_300_evidence_audit_findings():
    sentences = [f"Sentence number {index}." for index in range(1, 351)]
    article = " ".join(sentences)
    audit = {
        "passed": True,
        "sentences": [
            {"text": sentence, "verdict": "non_factual"} for sentence in sentences
        ],
    }

    report = build_fact_check_report(article, audit, {"sources": []})

    assert report["summary"]["article_sentences"] == 350
    assert report["summary"]["reviewed_sentences"] == 350


@pytest.mark.parametrize("bad_audit", [None, {}, {"passed": "yes"}])
def test_fact_checker_rejects_incomplete_audit(bad_audit):
    with pytest.raises(ValueError):
        build_fact_check_report(
            "A draft sentence.",
            bad_audit,
            {"source_url": "https://vendor.example/pricing"},
        )


def test_fact_checker_always_passes_audit_errors_to_correction_stage():
    report = build_fact_check_report(
        "First sentence. Second sentence.",
        {
            "passed": False,
            "errors": ["A quotation did not match the fetched source."],
            "sentences": [
                {"text": "First sentence.", "verdict": "non_factual"},
                {"text": "Unexpected sentence.", "verdict": "unsupported"},
            ],
        },
        {"sources": []},
    )

    issue_types = {item["type"] for item in report["audit_issues"]}
    assert "sentence_coverage_mismatch" in issue_types
    assert "evidence_audit_errors" in issue_types
    assert report["audit_issues"][-1]["errors"] == [
        "A quotation did not match the fetched source."
    ]



@pytest.mark.parametrize(
    "counter_name,counter_value",
    [
        ("coverage_missing_count", 1),
        ("coverage_unexpected_count", 2),
        ("coverage_duplicate_count", 1),
        ("coverage_missing_count", True),
        ("coverage_unexpected_count", -1),
        ("coverage_duplicate_count", "0"),
    ],
)
def test_fact_checker_blocks_nonzero_or_malformed_reported_coverage_counters(
    counter_name, counter_value
):
    sentence = "A complete sentence."
    audit = {
        "passed": True,
        "errors": [],
        "sentences": [{"text": sentence, "verdict": "non_factual"}],
        counter_name: counter_value,
    }

    report = build_fact_check_report(sentence, audit, {"sources": []})

    assert report["passed"] is False
    assert report["status"] == "corrections_required"
    assert any(
        issue["type"] == "reported_coverage_integrity_failure"
        for issue in report["audit_issues"]
    )



def test_fact_checker_rejects_supported_finding_without_source_linked_exact_quote():
    sentence = "The Pro plan costs $20 monthly."
    report = build_fact_check_report(
        sentence,
        {
            "passed": True,
            "errors": [],
            "sentences": [{
                "text": sentence,
                "verdict": "supported",
                "source_url": "https://vendor.example/pricing",
                "quote": "",
            }],
        },
        {
            "sources": [{
                "source_url": "https://vendor.example/pricing",
                "content": "The Pro plan costs $20 monthly.",
            }],
        },
    )

    assert report["passed"] is False
    assert any(
        issue["type"] == "finding_integrity_failure"
        for issue in report["audit_issues"]
    )


@pytest.mark.parametrize("verdict", ["unsupported", "uncertain"])
def test_fact_checker_never_passes_unresolved_finding_even_if_audit_claims_passed(verdict):
    sentence = "The Pro plan includes SSO."
    report = build_fact_check_report(
        sentence,
        {
            "passed": True,
            "errors": [],
            "sentences": [{
                "text": sentence,
                "verdict": verdict,
                "source_url": "",
                "quote": "",
            }],
        },
        {"sources": []},
    )

    assert report["passed"] is False
    assert any(
        issue["type"] == "finding_integrity_failure"
        for issue in report["audit_issues"]
    )



def test_fact_checker_rejects_case_changed_source_excerpt():
    sentence = "The Pro plan costs $20 monthly."
    audit = {"passed": True, "sentences": [{
        "text": sentence,
        "verdict": "supported",
        "source_url": "https://vendor.example/pricing",
        "quote": "the Pro plan costs $20 monthly.",
    }]}
    research = {"sources": [{
        "source_url": "https://vendor.example/pricing",
        "content": "The Pro plan costs $20 monthly.",
    }]}
    report = build_fact_check_report(sentence, audit, research)
    assert report["passed"] is False
    assert report["summary"]["finding_integrity_errors"]


def test_fact_checker_rejects_ledger_changed_after_original_brief():
    url = "https://vendor.example/pricing"
    quote = "The Pro plan costs $20 monthly."
    research = {
        "research": (
            "## Claim-Level Evidence Map\\n"
            "Claim: The Pro plan costs $20 monthly.\\n"
            f"Source URL: {url}\\n"
            f"Exact quotation: {quote}\\n"
            "Qualification: Monthly billing.\\n"
            "Evidence status: DIRECT\\n"
        ),
        "sources": [{"source_url": url, "content": quote}],
        "claim_evidence_map": [{
            "claim": "The Pro plan costs $200 monthly.",
            "source_url": url,
            "quote": quote,
            "qualification": "Monthly billing.",
            "evidence_status": "DIRECT",
        }],
    }
    with pytest.raises(ValueError, match="does not match|cannot be rebuilt"):
        _build_fact_check_report(
            "Review the plan before choosing.",
            {
                "passed": True,
                "errors": [],
                "sentences": [{
                    "text": "Review the plan before choosing.",
                    "verdict": "non_factual",
                    "source_url": "",
                    "quote": "",
                }],
            },
            research,
        )


def test_fact_checker_validates_full_long_excerpt_before_display_truncation():
    url = "https://vendor.example/pricing"
    quote = ("The official source states: " + ("all eligible customers receive support. " * 12)).strip()
    research = {
        "research": f"""## Claim-Level Evidence Map
Claim: Eligible customers receive support.
Source URL: {url}
Exact quotation: {quote}
Qualification: Applies to eligible customers.
Evidence status: DIRECT
""",
        "sources": [{"source_url": url, "content": quote}],
        "claim_evidence_map": [{
            "claim": "Eligible customers receive support.",
            "source_url": url,
            "quote": quote,
            "qualification": "Applies to eligible customers.",
            "evidence_status": "DIRECT",
        }],
    }
    report = _build_fact_check_report(
        "Eligible customers receive support.",
        {
            "passed": True,
            "errors": [],
            "sentences": [{
                "text": "Eligible customers receive support.",
                "verdict": "supported",
                "source_url": url,
                "quote": quote,
            }],
        },
        research,
    )
    assert report["passed"] is True
    assert len(report["findings"][0]["evidence_quote"]) == 300



def test_deterministic_unsupported_numbers_become_exact_repair_targets():
    article = (
        "# Pricing overview\n\n"
        "The survey covered 22 pricing pages, and 11 included AI.\n"
        "Compare the contract terms before choosing."
    )
    report = {
        "passed": True,
        "status": "pass",
        "findings": [{
            "sentence_number": 1,
            "sentence": "The survey covered 22 pricing pages, and 11 included AI.",
            "verdict": "supported",
        }],
        "summary": {},
        "repair_instructions": [],
    }

    result = attach_deterministic_number_findings(
        report,
        article,
        {"unsupported_numbers": ["22", "11"]},
    )

    assert result["passed"] is False
    assert result["status"] == "corrections_required"
    assert len(result["deterministic_findings"]) == 1
    finding = result["deterministic_findings"][0]
    assert finding["sentence"] == "The survey covered 22 pricing pages, and 11 included AI."
    assert finding["verdict"] == "unsupported"
    assert finding["issue_type"] == "unverified_numeric_claim"
    assert "11, 22" in finding["reason"]
    assert result["summary"]["deterministic_numeric_findings"] == 1


def test_deterministic_numeric_handoff_does_not_duplicate_existing_actionable_sentence():
    sentence = "The plan costs $20 monthly."
    report = {
        "passed": False,
        "findings": [{
            "sentence_number": 1,
            "sentence": sentence,
            "verdict": "unsupported",
        }],
        "summary": {},
        "repair_instructions": [],
    }

    result = attach_deterministic_number_findings(
        report, sentence, {"unsupported_numbers": ["20"]}
    )

    assert result["deterministic_findings"] == []
    assert result["passed"] is False


def test_deterministic_numeric_handoff_is_empty_when_no_numbers_fail():
    report = {"passed": True, "findings": [], "summary": {}, "repair_instructions": []}
    result = attach_deterministic_number_findings(
        report, "Compare the options carefully.", {"unsupported_numbers": []}
    )
    assert result["passed"] is True
    assert result["deterministic_findings"] == []



@pytest.mark.parametrize(
    ("issue_code", "expected_issue_type"),
    [
        ("quote_integrity_failure", "quote_integrity_failure"),
        ("quote_not_found_in_source", "quote_integrity_failure"),
        ("supported_missing_source_or_quote", "quote_integrity_failure"),
        ("factual_claim_mislabeled_non_factual", "misclassified_factual_claim"),
    ],
)
def test_fact_checker_routes_quote_and_misclassified_sentence_failures_to_repair(
    issue_code, expected_issue_type
):
    sentence = "The vendor guarantees uptime."
    report = build_fact_check_report(
        sentence,
        {
            "passed": False,
            "errors": ["A sentence-level evidence check failed."],
            "sentences": [{
                "text": sentence,
                "verdict": "unsupported",
                "source_url": "",
                "quote": "",
                "reason": "The claim is not established.",
            }],
            "failure_diagnostics": [{
                "sentence_index": 1,
                "audit_record_index": 1,
                "issue_code": issue_code,
            }],
        },
        {"sources": []},
    )

    finding = report["findings"][0]
    assert finding["failure_issue_codes"] == [issue_code]
    assert finding["issue_type"] == expected_issue_type
    assert finding["repair_action"] == (
        "replace_with_verified_relevant_fact_or_remove"
    )
    assert finding["instruction"].startswith("FIX THIS EXACT SENTENCE")
    if issue_code in {
        "quote_integrity_failure",
        "quote_not_found_in_source",
        "supported_missing_source_or_quote",
    }:
        assert "DIRECT ledger entry" in finding["instruction"]
        assert "another relevant verified DIRECT fact" in finding["instruction"]
        assert "direct quotation marks" in finding["instruction"]
        assert "original, unquoted paraphrase" in finding["instruction"]
    else:
        assert "DIRECT ledger entry" in finding["instruction"]
        assert "relevant supported fact" in finding["instruction"]
    assert any("every unsupported, uncertain, misclassified" in item for item in report["repair_instructions"])



def test_fact_checker_routes_non_factual_guidance_to_verified_fact_replacement():
    sentence = "Businesses should compare pricing carefully."
    report = build_fact_check_report(
        sentence,
        {
            "passed": True,
            "errors": [],
            "sentences": [{
                "text": sentence,
                "verdict": "non_factual",
                "source_url": "",
                "quote": "",
                "reason": "General reader guidance.",
            }],
        },
        {"sources": []},
    )
    finding = report["findings"][0]
    assert finding["repair_action"] == "replace_with_verified_relevant_fact_or_remove"
    assert finding["instruction"].startswith("REPLACE THIS EXACT NON-FACTUAL GUIDANCE")
    assert "matching DIRECT claim-ledger entry" in finding["instruction"]
    assert "remove this exact sentence" in finding["instruction"]



def test_fact_checker_maps_reordered_audit_rows_to_canonical_article_sentence_ids():
    from src.evidence_assistant import sentence_identity

    first = "First sentence."
    second = "Second sentence."
    article = first + " " + second
    report = build_fact_check_report(
        article,
        {
            "passed": False,
            "errors": ["Non-factual guidance requires factual replacement."],
            "sentences": [
                {
                    "text": second,
                    "verdict": "non_factual",
                    "source_url": "",
                    "quote": "",
                    "reason": "General reader guidance.",
                },
                {
                    "text": first,
                    "verdict": "supported",
                    "source_url": DEFAULT_URL,
                    "quote": DEFAULT_SOURCE,
                    "reason": "Direct source support.",
                },
            ],
        },
        {"sources": [{"source_url": DEFAULT_URL}]},
    )

    assert report["findings"][0]["sentence"] == second
    assert report["findings"][0]["sentence_number"] == 2
    assert report["findings"][0]["sentence_id"] == sentence_identity(2, second)
    assert report["findings"][1]["sentence"] == first
    assert report["findings"][1]["sentence_number"] == 1
    assert report["findings"][1]["sentence_id"] == sentence_identity(1, first)
