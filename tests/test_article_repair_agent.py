import pytest
import json


@pytest.fixture(autouse=True)
def isolate_gemini_usage_ledger(monkeypatch, tmp_path):
    ledger = tmp_path / "gemini_usage.json"
    ledger.write_text(json.dumps({"version": 1, "days": {}, "months": {}}), encoding="utf-8")
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(ledger))

from src.pipeline_contract import build_pipeline_contract
from src.research_guardrails import evaluate_research_sources

from src.article_repair_agent import (
    MAX_REPAIR_FACT_CHECK_REPORT_CHARS,
    _serialize_fact_check_report,
    _actionable_repair_findings,
    _actionable_repair_targets,
    _compact_fact_check_report,
    _apply_repair_patches,
    _normalise_quote,
    _source_records,
    repair_article,
)


def test_repair_quote_matching_normalizes_newlines_and_repeated_spaces():
    source = "The Basic plan costs $10 monthly."
    quote = "The Basic plan costs\n   $10 monthly."
    assert _normalise_quote(quote) == _normalise_quote(source)


def test_repair_agent_accepts_article_over_the_old_30000_character_limit():
    from src.article_repair_agent import MAX_REPAIR_ARTICLE_CHARS

    article = "x" * 40000
    assert len(article) < MAX_REPAIR_ARTICLE_CHARS
    result = repair_article(
        article,
        research_record={},
        diagnostics={"fact_check_report": {"passed": True, "findings": []}},
        title="Long Article",
        primary_keyword="long article",
    )
    assert result["article"] == article
    assert result["repair_required"] is False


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
    from src.research_policy import build_research_policy
    from src.research_guardrails import evaluate_research_sources

    title = "Pricing Guide"
    prompt = "Research official vendor pricing."
    url = "https://vendor.example/pricing"
    checked_at = "2026-12-10T00:00:00Z"
    content = "The Basic plan costs $10 monthly."
    record = {
        "title": title,
        "prompt": prompt,
        "vendor_domains": [],
        "sources": [{
            "source_url": url,
            "requested_source_url": url,
            "checked_at": checked_at,
            "content": content,
        }],
        "research": (
            "## Claim-Level Evidence Map\n"
            "Claim: The Basic plan costs $10 monthly.\n"
            f"Source URL: {url}\n"
            "Exact quotation: The Basic plan costs $10 monthly.\n"
            "Qualification: Monthly price as stated.\n"
            "Evidence status: DIRECT"
        ),
        "research_policy": build_research_policy(title=title, prompt=prompt),
        "claim_evidence_map": [{
            "claim": "The Basic plan costs $10 monthly.",
            "source_url": url,
            "quote": content,
            "qualification": "Monthly price as stated.",
            "evidence_status": "DIRECT",
        }],
    }
    record["source_quality_audit"] = evaluate_research_sources(record)
    record["pipeline_contract"] = build_pipeline_contract(title, prompt)
    return record


def test_safeguard_guidance_accepts_only_narrow_pricing_review(monkeypatch):
    from src import research_guardrails
    from src.research_guardrails import build_safeguard_writing_guidance

    record = _repair_inputs()
    audit = dict(record["source_quality_audit"])
    audit["status"] = "review"
    audit["same_source_price_variants"] = [{
        "plan": "Pro",
        "currency": "USD",
        "billing_period": "monthly",
        "product_scope": "base_subscription",
        "amounts": [20, 25],
        "source_urls": ["https://vendor.example/pricing"],
    }]
    record["source_quality_audit"] = audit
    monkeypatch.setattr(
        research_guardrails,
        "evaluate_research_sources",
        lambda *args, **kwargs: audit,
    )

    guidance = build_safeguard_writing_guidance(record)

    assert guidance["source_quality"]["status"] == "review"
    assert guidance["pricing_adjudication"]["required"] is True
    assert "omit the disputed price" in guidance["pricing_adjudication"]["required_action"]
    assert any("omit the disputed claim" in rule for rule in guidance["writing_rules"])


def test_safeguard_guidance_rejects_pricing_review_with_stale_source(monkeypatch):
    from src import research_guardrails
    from src.research_guardrails import build_safeguard_writing_guidance

    record = _repair_inputs()
    audit = dict(record["source_quality_audit"])
    audit["status"] = "review"
    audit["same_source_price_variants"] = [{"plan": "Pro", "amounts": [20, 25]}]
    audit["pricing_verification"] = dict(audit["pricing_verification"])
    audit["pricing_verification"]["stale_retrieval_sources"] = [
        "https://vendor.example/pricing"
    ]
    record["source_quality_audit"] = audit
    monkeypatch.setattr(
        research_guardrails,
        "evaluate_research_sources",
        lambda *args, **kwargs: audit,
    )

    with pytest.raises(ValueError, match="passed audit or a narrowly eligible"):
        build_safeguard_writing_guidance(record)



def test_repair_agent_requires_claim_level_evidence_map():
    record = _repair_inputs()
    record.pop("claim_evidence_map")
    with pytest.raises(ValueError, match="claim-level evidence map"):
        repair_article(
            article="# Draft\n\nA short draft.",
            research_record=record,
            diagnostics={
                "fact_check_report": {
                    "passed": False,
                    "findings": [{"verdict": "unsupported", "sentence": "A short draft."}],
                }
            },
            title="Pricing Guide",
            primary_keyword="pricing",
        )


def test_repair_agent_rejects_direct_claim_quote_missing_from_source():
    record = _repair_inputs()
    record["claim_evidence_map"][0]["quote"] = "The Enterprise plan is free."
    with pytest.raises(ValueError, match="does not match|cannot be rebuilt"):
        repair_article(
            article="# Draft\n\nA short draft.",
            research_record=record,
            diagnostics={
                "fact_check_report": {
                    "passed": False,
                    "findings": [{"verdict": "unsupported", "sentence": "A short draft."}],
                }
            },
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



def test_repair_agent_includes_safeguards_as_repair_blueprint(monkeypatch):
    import src.article_repair_agent as repair_module

    prompts = []
    retry_settings = []

    class FakeResponse:
        text = '{"patches":[{"finding_number":1,"original_text":"A short draft.","replacement_text":"A short draft with the verified correction.","reason":"Finding 1 verified by supplied official evidence."}]}'

    class FakeModels:
        def generate_content(self, model, contents, config=None):
            prompts.append(contents)
            return FakeResponse()

    class FakeClient:
        def __init__(self, api_key):
            self.models = FakeModels()

        def close(self):
            pass

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(
        repair_module.genai, "Client", lambda **kwargs: FakeClient(kwargs["api_key"])
    )

    def fake_generate_with_retry(client, prompt, model, fallback, **kwargs):
        retry_settings.append(kwargs)
        response = client.models.generate_content(model=model, contents=prompt)
        return response, model

    monkeypatch.setattr(
        repair_module, "generate_content_with_fallback", fake_generate_with_retry
    )
    report = {
        "passed": False,
        "findings": [{
            "sentence_number": 1,
            "sentence": "A short draft.",
            "verdict": "unsupported",
            "source_url": "https://vendor.example/pricing",
            "evidence_quote": "",
            "reason": "Not directly supported.",
            "instruction": "Remove or correct.",
        }],
    }
    diagnostics = {
        "fact_check_report": report,
    }
    record = _repair_inputs()
    record["sources"][0]["content"] += " RAW_SOURCE_SENTINEL_NOT_FOR_MODEL"
    record["source_quality_audit"] = evaluate_research_sources(record)
    result = repair_article(
        article="# Draft\n\nA short draft.",
        research_record=record,
        diagnostics=diagnostics,
        title="Pricing Guide",
        primary_keyword="pricing",
    )
    assert result["article"].endswith("A short draft with the verified correction.")
    assert result["patch_count"] == 1
    assert len(retry_settings) == 1
    assert retry_settings[0]["config"].max_output_tokens == 16384
    assert retry_settings[0]["config"].response_mime_type == "application/json"
    schema = retry_settings[0]["config"].response_schema
    assert schema["required"] == ["patches"]
    assert schema["properties"]["patches"]["items"]["required"] == [
        "finding_number", "sentence_id", "original_text", "replacement_text", "reason"
    ]
    assert retry_settings[0]["config"].thinking_config.thinking_level.value == "MINIMAL"
    assert retry_settings[0]["max_attempts"] == 2
    assert retry_settings[0]["fallback_max_attempts"] == 1
    assert retry_settings[0]["allow_fallback"] is False
    assert "BOUNDED SECOND-PASS REPAIR WRITER — TARGETED REPAIR, NOT A FULL-ARTICLE REWRITE" in prompts[0]
    assert "Do not rewrite, rephrase, polish, summarize, expand, shorten" in prompts[0]
    assert "SAFE-REPLACEMENT RULE" in prompts[0]
    assert "relevant DIRECT factual" in prompts[0]
    assert "exact amount, currency, product and plan, billing period" in prompts[0]
    assert "remove the exact failed sentence" in prompts[0]
    assert "do not use generic advice, connective" in prompts[0].lower()
    assert "Replacement candidate:' hint" in prompts[0]
    assert "downstream independent evidence audit and fact-checker" in prompts[0]
    assert "empty patches array" in prompts[0]
    assert "actionable findings remain" in prompts[0]
    assert "repairing every actionable defect" in prompts[0]
    assert "MANDATORY FACT-CHECKER CORRECTION BRIEF" in prompts[0]
    assert "REPAIR-SPECIFIC ORIGINAL-QUOTATION REPAIR RULE" in prompts[0]
    assert "re-read the complete ORIGINAL ARTICLE" in prompts[0]
    assert "Published article prose must not retain direct quotations" in prompts[0]
    assert "original, unquoted paraphrase" in prompts[0]
    assert "matching source URL and matching" in prompts[0]
    assert "DIRECT ledger entry" in prompts[0]
    assert "Exact source passages in the ledger are internal evidence only" in prompts[0]
    assert "Every patch must include the exact finding_number" in prompts[0]
    assert "Treat audit-integrity problems" in prompts[0]
    assert "do not change article wording to hide it" in prompts[0]
    assert "Fix article sentence-coverage" not in prompts[0]
    assert "VALIDATED OFFICIAL SOURCE INVENTORY" in prompts[0]
    assert "The Basic plan costs $10 monthly." in prompts[0]
    assert "RAW_SOURCE_SENTINEL_NOT_FOR_MODEL" not in prompts[0]
    assert "A short draft." in prompts[0]
    assert "finding_number" in prompts[0]




def test_repair_is_not_required_when_fact_check_passes_with_supported_facts_only():
    report = {
        "passed": True,
        "findings": [
            {"verdict": "supported", "sentence": "A verified statement."},
        ],
    }
    assert _actionable_repair_findings(report) == []


def test_repair_targets_non_factual_guidance_when_report_requires_correction():
    report = {
        "passed": False,
        "findings": [
            {"verdict": "supported", "sentence": "A verified statement."},
            {
                "sentence_number": 2,
                "verdict": "non_factual",
                "sentence": "A general recommendation.",
                "repair_action": "replace_with_verified_relevant_fact_or_remove",
            },
        ],
        "audit_issues": [{"type": "metadata_only"}],
    }
    assert _actionable_repair_findings(report) == ["A general recommendation."]


def test_repair_targets_unsupported_uncertain_and_non_factual_sentences():
    report = {
        "passed": False,
        "findings": [
            {"verdict": "supported", "sentence": "Keep this supported sentence."},
            {"verdict": "unsupported", "sentence": "This claim is unsupported."},
            {"verdict": "uncertain", "sentence": "This claim is uncertain."},
            {
                "verdict": "non_factual",
                "sentence": "This is general advice.",
                "repair_action": "replace_with_verified_relevant_fact_or_remove",
            },
        ],
    }
    assert _actionable_repair_findings(report) == [
        "This claim is unsupported.",
        "This claim is uncertain.",
        "This is general advice.",
    ]

@pytest.mark.parametrize(
    ("verdict", "issue_type"),
    [
        ("supported", "quote_integrity_failure"),
        ("non_factual", "misclassified_factual_claim"),
    ],
)
def test_quote_and_misclassified_fact_diagnostics_override_keep_verdicts(verdict, issue_type):
    report = {
        "passed": False,
        "findings": [{
            "sentence_number": 1,
            "sentence": "A sentence flagged by an independent diagnostic.",
            "verdict": verdict,
            "issue_type": issue_type,
            "failure_issue_codes": [issue_type],
            "repair_action": "replace_with_verified_direct_fact_or_neutral_non_factual_prose_or_remove",
        }],
    }
    targets = _actionable_repair_targets(report)
    assert len(targets) == 1
    assert targets[0]["finding_number"] == 1
    assert targets[0]["verdict"] == "unsupported"
    assert targets[0]["reported_verdict"] == verdict
    assert targets[0]["issue_type"] == issue_type



def test_repair_returns_original_article_without_calling_model_when_not_needed(monkeypatch):
    import src.article_repair_agent as repair_module

    def fail_if_called(*args, **kwargs):
        raise AssertionError("Gemini must not run when no correction is necessary.")

    monkeypatch.setattr(repair_module, "generate_content_with_fallback", fail_if_called)
    article = "# Draft\n\nAll claims are supported."
    result = repair_article(
        article=article,
        research_record={},
        diagnostics={
            "fact_check_report": {
                "passed": True,
                "findings": [{"verdict": "supported", "sentence": "All claims are supported."}],
            }
        },
        title="Pricing Guide",
        primary_keyword="pricing",
    )
    assert result["article"] == article
    assert result["repair_required"] is False
    assert result["attempts"] == 0
    assert result["patch_count"] == 0
    assert result["model"] == "not-run"


def test_repair_patch_must_be_inside_an_actionable_fact_check_sentence():
    article = "# Draft\n\nSupported sentence. Unsupported claim."
    payload = {
        "patches": [{
            "finding_number": 2,
            "original_text": "Supported sentence.",
            "replacement_text": "Changed supported sentence.",
            "reason": "The model preferred this wording.",
        }]
    }
    with pytest.raises(ValueError, match="does not map uniquely"):
        _apply_repair_patches(
            article,
            payload,
            actionable_findings=[{
                "finding_number": 2,
                "verdict": "unsupported",
                "sentence": "Unsupported claim.",
            }],
        )


def test_repair_patch_can_only_change_a_reported_fix_sentence():
    article = "# Draft\n\nSupported sentence. Unsupported claim."
    payload = {
        "patches": [{
            "finding_number": 2,
            "original_text": "Unsupported claim.",
            "replacement_text": "The supplied evidence does not establish this claim.",
            "reason": "The official source does not support the original claim.",
        }]
    }
    revised, count = _apply_repair_patches(
        article,
        payload,
        actionable_findings=[{
            "finding_number": 2,
            "verdict": "unsupported",
            "sentence": "Unsupported claim.",
        }],
    )
    assert revised == "# Draft\n\nSupported sentence. The supplied evidence does not establish this claim."
    assert count == 1


def test_repair_patch_can_remove_an_unsupported_sentence_cleanly():
    article = "# Draft\n\nSupported opening. Unsupported claim. Supported ending."
    revised, count = _apply_repair_patches(
        article,
        {"patches": [{
            "finding_number": 1,
            "original_text": "Unsupported claim.",
            "replacement_text": "",
            "reason": "No supplied evidence establishes this claim.",
        }]},
        actionable_findings=[{
            "finding_number": 1,
            "verdict": "unsupported",
            "sentence": "Unsupported claim.",
        }],
    )
    assert revised == "# Draft\n\nSupported opening. Supported ending."
    assert count == 1


@pytest.mark.parametrize(
    ("article", "original", "expected"),
    [
        (
            "# Draft\n\nUnsupported claim. Supported ending.",
            "Unsupported claim.",
            "# Draft\n\nSupported ending.",
        ),
        (
            "# Draft\n\nSupported opening. Unsupported claim.",
            "Unsupported claim.",
            "# Draft\n\nSupported opening.",
        ),
    ],
)
def test_sentence_removal_keeps_first_and_last_sentence_spacing(article, original, expected):
    revised, count = _apply_repair_patches(
        article,
        {"patches": [{
            "finding_number": 1,
            "original_text": original,
            "replacement_text": "",
            "reason": "The sentence is not supported by the supplied evidence.",
        }]},
        actionable_findings=[{
            "finding_number": 1,
            "verdict": "unsupported",
            "sentence": original,
        }],
    )
    assert revised == expected
    assert count == 1


def test_repair_patch_can_replace_a_failed_sentence_with_a_different_supported_fact():
    article = "# Draft\n\nUnsupported claim. Unrelated supported sentence."
    replacement = "The vendor lists annual billing as an available option."
    revised, count = _apply_repair_patches(
        article,
        {"patches": [{
            "finding_number": 1,
            "original_text": "Unsupported claim.",
            "replacement_text": replacement,
            "reason": "This alternative fact is present in the supplied DIRECT evidence.",
        }]},
        actionable_findings=[{
            "finding_number": 1,
            "verdict": "unsupported",
            "sentence": "Unsupported claim.",
        }],
    )
    assert revised == f"# Draft\n\n{replacement} Unrelated supported sentence."
    assert count == 1


def test_repair_patch_batch_is_rejected_atomically_when_one_patch_is_invalid():
    article = "# Draft\n\nFirst unsupported claim. Second unsupported claim."
    payload = {
        "patches": [
            {
                "finding_number": 1,
                "original_text": "First unsupported claim.",
                "replacement_text": "The first claim is not established by the supplied evidence.",
                "reason": "The official source does not establish the first claim.",
            },
            {
                "finding_number": 2,
                "original_text": "First unsupported claim.",
                "replacement_text": "A different correction.",
                "reason": "This incorrectly targets the first finding.",
            },
        ]
    }
    with pytest.raises(ValueError, match="rejected atomically"):
        _apply_repair_patches(
            article,
            payload,
            actionable_findings=[
                {
                    "finding_number": 1,
                    "verdict": "unsupported",
                    "sentence": "First unsupported claim.",
                },
                {
                    "finding_number": 2,
                    "verdict": "unsupported",
                    "sentence": "Second unsupported claim.",
                },
            ],
        )


def test_repair_patch_batch_rejects_missing_actionable_finding():
    article = "# Draft\n\nFirst unsupported claim. Second unsupported claim."
    with pytest.raises(ValueError, match="incomplete"):
        _apply_repair_patches(
            article,
            {"patches": [{
                "finding_number": 1,
                "original_text": "First unsupported claim.",
                "replacement_text": "The source does not establish this statement.",
                "reason": "No matching direct evidence was supplied.",
            }]},
            actionable_findings=[
                {"finding_number": 1, "verdict": "unsupported", "sentence": "First unsupported claim."},
                {"finding_number": 2, "verdict": "unsupported", "sentence": "Second unsupported claim."},
            ],
        )


def test_repair_response_diagnostics_log_metadata_without_article_text(capsys):
    import src.article_repair_agent as repair_module

    class FakeResponse:
        candidates = [type("Candidate", (), {"finish_reason": "STOP"})()]
        prompt_feedback = type("Feedback", (), {"block_reason": None})()
        usage_metadata = type(
            "Usage",
            (),
            {
                "prompt_token_count": 1200,
                "candidates_token_count": 800,
                "total_token_count": 2000,
            },
        )()

    article = "# Draft\n\n## First\n\nSupported detail.\n\n## Second\n\nMore detail."
    repair_module._repair_response_diagnostics(FakeResponse(), article)

    output = capsys.readouterr().out
    assert "finish_reason=STOP" in output
    assert "words=" in output
    assert "headings=2" in output
    assert "prompt_tokens=1200" in output
    assert "output_tokens=800" in output
    assert "Supported detail" not in output



def test_repair_agent_applies_only_unique_exact_patches():
    from src.article_repair_agent import _apply_repair_patches

    original = "# Title\n\n## Section\n\nThe plan costs $10.\n\nAnother paragraph."
    revised, count = _apply_repair_patches(original, {"patches": [{
        "finding_number": 1,
        "original_text": "The plan costs $10.",
        "replacement_text": "The plan costs $12.",
        "reason": "The supplied official source verifies $12."
    }]}, actionable_findings=[{
        "finding_number": 1,
        "verdict": "unsupported",
        "sentence": "The plan costs $10.",
    }])
    assert revised == original.replace("The plan costs $10.", "The plan costs $12.")
    assert count == 1


def test_repair_agent_rejects_ambiguous_patch_text():
    from src.article_repair_agent import _apply_repair_patches

    original = "Repeated sentence.\n\nRepeated sentence."
    with pytest.raises(ValueError, match="one unique exact span"):
        _apply_repair_patches(original, {"patches": [{
                "finding_number": 1,
            "original_text": "Repeated sentence.",
            "replacement_text": "Corrected sentence.",
            "reason": "A verified correction."
        }]}, actionable_findings=[{
        "finding_number": 1,
        "verdict": "unsupported",
        "sentence": "Repeated sentence.",
    }])



def test_repair_agent_preserves_long_claim_qualification_in_prompt(monkeypatch):
    import src.article_repair_agent as repair_module

    quote_text = ("The Basic plan costs $10 monthly. " + ("Additional pricing detail. " * 40)).strip()
    qualification = ("This price is available only to eligible monthly subscribers. " * 25).strip()
    record = _repair_inputs()
    record["sources"][0]["content"] = quote_text
    record["source_quality_audit"] = evaluate_research_sources(record)
    record["claim_evidence_map"][0]["quote"] = quote_text
    record["claim_evidence_map"][0]["qualification"] = qualification
    record["research"] = f"""## Claim-Level Evidence Map
Claim: The Basic plan costs $10 monthly.
Source URL: https://vendor.example/pricing
Exact quotation: {quote_text}
Qualification: {qualification}
Evidence status: DIRECT
"""
    captured = {}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def close(self):
            pass

    class FakeResponse:
        text = '{"patches": []}'
        candidates = []
        prompt_feedback = None
        usage_metadata = None

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(repair_module.genai, "Client", FakeClient)

    def fake_generate(client, prompt, *args, **kwargs):
        captured["prompt"] = prompt
        return FakeResponse(), "test-repair-model"

    monkeypatch.setattr(
        repair_module, "generate_content_with_fallback", fake_generate
    )

    result = repair_module.repair_article(
        article="# Pricing Guide\n\nThe Basic plan costs $10 monthly.",
        research_record=record,
        diagnostics={
            "fact_check_report": {
                "passed": False,
                "findings": [{
                    "sentence_number": 1,
                    "verdict": "unsupported",
                    "sentence": "The Basic plan costs $10 monthly.",
                }],
            }
        },
        title="Pricing Guide",
        primary_keyword="pricing",
    )

    assert result["article"] == "# Pricing Guide\n\nThe Basic plan costs $10 monthly."
    assert quote_text in captured["prompt"]
    assert qualification in captured["prompt"]



def test_repair_quote_matching_preserves_case_exactly():
    source = "The Basic plan costs $10 monthly."
    altered_case = "the basic plan costs $10 monthly."
    assert _normalise_quote(altered_case) not in _normalise_quote(source)


def test_repair_quote_matching_still_allows_whitespace_formatting():
    source = "The Basic plan costs $10 monthly."
    wrapped = "The Basic plan costs\n   $10 monthly."
    assert _normalise_quote(wrapped) == _normalise_quote(source)



def test_safeguard_guidance_accepts_clock_relative_source_audit_age_drift():
    from src.research_guardrails import build_safeguard_writing_guidance

    record = _repair_inputs()
    record["source_quality_audit"]["pricing_verification"]["checks"][0]["retrieval_age_days"] += 1
    guidance = build_safeguard_writing_guidance(record)
    assert isinstance(guidance, dict)


def test_safeguard_guidance_rejects_changed_source_evidence():
    from src.research_guardrails import build_safeguard_writing_guidance

    record = _repair_inputs()
    record["sources"][0]["content"] += " Materially changed evidence."
    with pytest.raises(ValueError, match="current source audit matching"):
        build_safeguard_writing_guidance(record)



def test_repair_targets_preserve_fact_checker_sentence_numbers():
    report = {
        "passed": False,
        "findings": [
            {"sentence_number": 7, "verdict": "supported", "sentence": "Keep this."},
            {"sentence_number": 8, "verdict": "unsupported", "sentence": "Fix this claim."},
        ],
    }
    assert _actionable_repair_targets(report) == [{
        "finding_number": 8,
        "sentence_id": "",
        "verdict": "unsupported",
        "reported_verdict": "unsupported",
        "issue_type": "",
        "failure_issue_codes": [],
        "sentence": "Fix this claim.",
        "source_url": "",
        "evidence_quote": "",
        "reason": "",
        "issue_type": "",
        "repair_action": "",
    }]


def test_repair_targets_reject_duplicate_or_invalid_sentence_numbers():
    with pytest.raises(ValueError, match="invalid or duplicate"):
        _actionable_repair_targets({
            "passed": False,
            "findings": [
                {"sentence_number": 4, "verdict": "unsupported", "sentence": "First."},
                {"sentence_number": 4, "verdict": "uncertain", "sentence": "Second."},
            ],
        })


def test_compact_repair_brief_omits_immutable_findings_but_preserves_blocking_audit_issues():
    report = {
        "passed": False,
        "summary": {"supported": 8, "unsupported": 1},
        "findings": [
            {"sentence_number": 1, "verdict": "supported", "sentence": "A supported statement."},
            {"sentence_number": 2, "verdict": "unsupported", "sentence": "An unsupported statement."},
        ],
        "audit_issues": [{"type": "sentence_coverage_mismatch"}],
        "audit_errors": ["Coverage mismatch."],
    }
    targets = _actionable_repair_targets(report)
    compact = _compact_fact_check_report(report, targets)
    assert compact["actionable_findings"] == targets
    assert compact["audit_issues"] == report["audit_issues"]
    assert compact["audit_errors"] == report["audit_errors"]
    assert "findings" not in compact
    assert "A supported statement." not in json.dumps(compact)


def test_repair_patch_uses_finding_number_and_matches_url_placeholder_normalization():
    article = "- Pricing details are listed at https://vendor.example/pricing."
    payload = {
        "patches": [{
            "finding_number": 3,
            "original_text": "Pricing details are listed at https://vendor.example/pricing.",
            "replacement_text": "Pricing details should be confirmed on the vendor's pricing page.",
            "reason": "The supplied evidence does not establish the original assertion.",
        }]
    }
    revised, count = _apply_repair_patches(
        article,
        payload,
        actionable_findings=[{
            "finding_number": 3,
            "verdict": "unsupported",
            "sentence": "Pricing details are listed at [source link]",
        }],
    )
    assert revised.startswith("- Pricing details should be confirmed")
    assert count == 1


def test_repair_patch_cannot_claim_another_finding_number():
    article = "# Draft\n\nFirst unsupported claim. Second unsupported claim."
    with pytest.raises(ValueError, match="does not identify an actionable"):
        _apply_repair_patches(
            article,
            {"patches": [{
                "finding_number": 99,
                "original_text": "First unsupported claim.",
                "replacement_text": "A safe correction.",
                "reason": "Evidence does not support the claim.",
            }]},
            actionable_findings=[{
                "finding_number": 1,
                "verdict": "unsupported",
                "sentence": "First unsupported claim.",
            }],
        )


def test_repair_patch_remaps_to_the_unique_sentence_when_model_uses_wrong_number():
    article = "# Draft\n\nFirst unsupported claim. Second unsupported claim."
    revised, count = _apply_repair_patches(
        article,
        {"patches": [{
            "finding_number": 2,
            "original_text": "First unsupported claim.",
            "replacement_text": "A safe correction.",
            "reason": "Evidence does not support the claim.",
        }]},
        actionable_findings=[
            {"finding_number": 1, "verdict": "unsupported", "sentence": "First unsupported claim."},
            {"finding_number": 2, "verdict": "unsupported", "sentence": "Second unsupported claim."},
        ],
    )
    assert revised == "# Draft\n\nA safe correction. Second unsupported claim."
    assert count == 1



def test_repair_targets_include_deterministic_numeric_findings():
    sentence = "The survey covered 22 pricing pages."
    report = {
        "passed": False,
        "findings": [],
        "deterministic_findings": [{
            "sentence_number": 1,
            "sentence": sentence,
            "verdict": "unsupported",
            "source_url": "",
            "evidence_quote": "",
            "reason": "The number 22 is absent from the original fetched sources.",
            "issue_type": "unverified_numeric_claim",
            "repair_action": "verify_against_supplied_original_source_or_remove",
        }],
    }

    targets = _actionable_repair_targets(report)

    assert len(targets) == 1
    assert targets[0]["sentence"] == sentence
    assert targets[0]["verdict"] == "unsupported"
    assert targets[0]["issue_type"] == "unverified_numeric_claim"
    assert _actionable_repair_findings(report) == [sentence]



def test_repair_patch_applies_multiple_sentence_removals_from_original_offsets():
    article = (
        "# Draft\n\n"
        "First unsupported claim. Keep this supported sentence. "
        "Second unsupported claim. Final supported sentence."
    )
    payload = {
        "patches": [
            {
                "finding_number": 1,
                "original_text": "First unsupported claim.",
                "replacement_text": "",
                "reason": "The first claim is not established by supplied evidence.",
            },
            {
                "finding_number": 2,
                "original_text": "Second unsupported claim.",
                "replacement_text": "",
                "reason": "The second claim is not established by supplied evidence.",
            },
        ]
    }
    revised, count = _apply_repair_patches(
        article,
        payload,
        actionable_findings=[
            {
                "finding_number": 1,
                "verdict": "unsupported",
                "sentence": "First unsupported claim.",
            },
            {
                "finding_number": 2,
                "verdict": "unsupported",
                "sentence": "Second unsupported claim.",
            },
        ],
    )

    assert revised == "# Draft\n\nKeep this supported sentence. Final supported sentence."
    assert count == 2



def test_repair_patch_recovers_when_exact_sentence_is_attached_to_wrong_finding_number():
    article = "# Draft\n\nFirst unsupported claim. Second unsupported claim."
    revised, count = _apply_repair_patches(
        article,
        {"patches": [{
            "finding_number": 2,
            "original_text": "First unsupported claim.",
            "replacement_text": "",
            "reason": "The first claim is not established by supplied evidence.",
        }]},
        actionable_findings=[
            {"finding_number": 1, "verdict": "unsupported", "sentence": "First unsupported claim."},
            {"finding_number": 2, "verdict": "unsupported", "sentence": "Second unsupported claim."},
        ],
    )
    assert revised == "# Draft\n\nSecond unsupported claim."
    assert count == 1


def test_repair_patch_does_not_remap_ambiguous_or_non_actionable_text():
    article = "# Draft\n\nRepeated claim. Repeated claim."
    with pytest.raises(ValueError, match="does not map uniquely"):
        _apply_repair_patches(
            article,
            {"patches": [{
                "finding_number": 1,
                "original_text": "Repeated claim.",
                "replacement_text": "A safe correction.",
                "reason": "Evidence does not support the claim.",
            }]},
            actionable_findings=[
                {"finding_number": 1, "verdict": "unsupported", "sentence": "Repeated claim."},
                {"finding_number": 2, "verdict": "unsupported", "sentence": "Repeated claim."},
            ],
        )



def test_stable_sentence_id_targets_second_identical_sentence():
    from src.evidence_assistant import article_sentences, sentence_identity

    article = "# Draft\n\nRepeated sentence.\n\nRepeated sentence."
    items = article_sentences(article)
    first_id = sentence_identity(1, items[0])
    second_id = sentence_identity(2, items[1])

    revised, count = _apply_repair_patches(
        article,
        {"patches": [{
            "finding_number": 2,
            "sentence_id": second_id,
            "original_text": "Repeated sentence.",
            "replacement_text": "Corrected second occurrence.",
            "reason": "The second occurrence is replaced using its stable sentence ID.",
        }]},
        actionable_findings=[
            {
                "finding_number": 1,
                "sentence_id": first_id,
                "verdict": "unsupported",
                "sentence": "Repeated sentence.",
            },
            {
                "finding_number": 2,
                "sentence_id": second_id,
                "verdict": "unsupported",
                "sentence": "Repeated sentence.",
            },
        ],
    )

    assert revised == (
        "# Draft\n\nRepeated sentence.\n\nCorrected second occurrence."
    )
    assert count == 1


def test_repair_patch_resolves_article_span_from_canonical_sentence_when_model_formatting_differs():
    article = "# Draft\n\nThe Basic plan costs $10 monthly."
    revised, count = _apply_repair_patches(
        article,
        {"patches": [{
            "finding_number": 1,
            "original_text": "the   basic plan costs $10 monthly.",
            "replacement_text": "The Basic plan costs $12 monthly.",
            "reason": "The official pricing source verifies the corrected amount.",
        }]},
        actionable_findings=[{
            "finding_number": 1,
            "verdict": "unsupported",
            "sentence": "The Basic plan costs $10 monthly.",
        }],
    )
    assert revised == "# Draft\n\nThe Basic plan costs $12 monthly."
    assert count == 1


def test_stable_sentence_id_resolves_second_canonical_span_when_model_formatting_differs():
    from src.evidence_assistant import article_sentences, sentence_identity

    article = "# Draft\n\nRepeated sentence.\n\nRepeated sentence."
    items = article_sentences(article)
    second_id = sentence_identity(2, items[1])
    revised, count = _apply_repair_patches(
        article,
        {"patches": [{
            "finding_number": 2,
            "sentence_id": second_id,
            "original_text": "REPEATED   SENTENCE.",
            "replacement_text": "Corrected second occurrence.",
            "reason": "The second occurrence is specifically identified by its stable ID.",
        }]},
        actionable_findings=[
            {
                "finding_number": 1,
                "sentence_id": sentence_identity(1, items[0]),
                "verdict": "unsupported",
                "sentence": "Repeated sentence.",
            },
            {
                "finding_number": 2,
                "sentence_id": second_id,
                "verdict": "unsupported",
                "sentence": "Repeated sentence.",
            },
        ],
    )
    assert revised == "# Draft\n\nRepeated sentence.\n\nCorrected second occurrence."
    assert count == 1



def test_stable_sentence_id_uses_article_position_not_actionable_finding_number():
    from src.article_repair_agent import _apply_repair_patches
    from src.evidence_assistant import article_sentences, sentence_identity

    article = (
        "# Draft\n\n"
        "A supported introduction.\n\n"
        "Another supported detail.\n\n"
        "The unsupported price claim is $200 monthly."
    )
    items = article_sentences(article)
    target = items[2]
    sentence_id = sentence_identity(3, target)

    revised, count = _apply_repair_patches(
        article,
        {"patches": [{
            "finding_number": 1,
            "sentence_id": sentence_id,
            "original_text": target,
            "replacement_text": "The supplied evidence does not establish this price.",
            "reason": "The stable sentence ID identifies the third article sentence.",
        }]},
        actionable_findings=[{
            "finding_number": 1,
            "sentence_id": sentence_id,
            "verdict": "unsupported",
            "sentence": target,
        }],
    )

    assert revised.endswith("The supplied evidence does not establish this price.")
    assert "A supported introduction." in revised
    assert "Another supported detail." in revised
    assert count == 1


def test_stable_sentence_id_rejects_digest_mismatch():
    from src.article_repair_agent import _apply_repair_patches

    article = "# Draft\n\nThe unsupported claim."
    with pytest.raises(ValueError, match="does not match the original article"):
        _apply_repair_patches(
            article,
            {"patches": [{
                "finding_number": 1,
                "sentence_id": "sentence-00001-000000000000",
                "original_text": "The unsupported claim.",
                "replacement_text": "A safe correction.",
                "reason": "The source does not support this claim.",
            }]},
            actionable_findings=[{
                "finding_number": 1,
                "sentence_id": "sentence-00001-000000000000",
                "verdict": "unsupported",
                "sentence": "The unsupported claim.",
            }],
        )


def test_repair_patch_uses_stable_sentence_span_when_model_normalizes_whitespace():
    from src.evidence_assistant import article_sentences, sentence_identity

    article = "# Draft\n\nA supported sentence.\nThe unsupported   sentence.\nAnother supported sentence."
    items = article_sentences(article)
    target = items[1]
    sentence_id = sentence_identity(2, target)
    revised, count = _apply_repair_patches(
        article,
        {"patches": [{
            "finding_number": 1,
            "sentence_id": sentence_id,
            "original_text": "The unsupported sentence.",
            "replacement_text": "The supplied evidence does not establish this claim.",
            "reason": "The original sentence is not supported.",
        }]},
        actionable_findings=[{
            "finding_number": 1,
            "sentence_id": sentence_id,
            "verdict": "unsupported",
            "sentence": target,
        }],
    )
    assert "The supplied evidence does not establish this claim." in revised
    assert "The unsupported   sentence." not in revised
    assert count == 1


def test_repair_patch_treats_whitespace_only_difference_as_noop():
    article = "# Draft\n\nThe unsupported sentence."
    from src.evidence_assistant import article_sentences, sentence_identity
    target = article_sentences(article)[0]
    sentence_id = sentence_identity(1, target)
    with pytest.raises(ValueError, match="no-op"):
        _apply_repair_patches(
            article,
            {"patches": [{
                "finding_number": 1,
                "sentence_id": sentence_id,
                "original_text": target,
                "replacement_text": "  " + target + "  ",
                "reason": "Whitespace only.",
            }]},
            actionable_findings=[{
                "finding_number": 1,
                "sentence_id": sentence_id,
                "verdict": "unsupported",
                "sentence": target,
            }],
        )


def test_repair_patch_resolves_source_link_placeholder_to_original_url():
    from src.evidence_assistant import article_sentences, sentence_identity

    article = (
        "# Draft\n\n"
        "See the Stripe pricing page at "
        "https://stripe.com/billing/subscriptions/pricing for current details."
    )
    target = article_sentences(article)[0]
    sentence_id = sentence_identity(1, target)
    revised, count = _apply_repair_patches(
        article,
        {"patches": [{
            "finding_number": 1,
            "sentence_id": sentence_id,
            "original_text": target,
            "replacement_text": "Check the official Stripe pricing page for current details.",
            "reason": "Replace the unsupported URL-specific wording.",
        }]},
        actionable_findings=[{
            "finding_number": 1,
            "sentence_id": sentence_id,
            "verdict": "unsupported",
            "sentence": target,
        }],
    )
    assert count == 1
    assert "Check the official Stripe pricing page" in revised
    assert "https://stripe.com/billing/subscriptions/pricing" not in revised
