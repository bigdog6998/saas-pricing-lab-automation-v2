import pytest
import json


@pytest.fixture(autouse=True)
def isolate_gemini_usage_ledger(monkeypatch, tmp_path):
    ledger = tmp_path / "gemini_usage.json"
    ledger.write_text(json.dumps({"version": 1, "days": {}, "months": {}}), encoding="utf-8")
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(ledger))

from src.pipeline_contract import build_pipeline_contract

from src.article_repair_agent import (
    _actionable_repair_findings,
    _build_compact_repair_brief,
    _apply_repair_patches,
    _normalise_quote,
    _original_quote_reference,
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


def _repair_inputs():
    record = {
        "sources": [{
            "source_url": "https://vendor.example/pricing",
            "checked_at": "2026-12-10T00:00:00Z",
            "content": "The Basic plan costs $10 monthly.",
        }],
        "research_policy": {
            "topic_class": "first_party_product_facts",
            "minimum_sources": 1,
            "minimum_domains": 1,
            "target_sources": 5,
            "target_domains": 3,
            "rationale": "First-party source can establish a narrow vendor fact.",
        },
        "source_quality_audit": {
            "status": "pass",
            "source_count": 1,
            "independent_domain_count": 1,
            "authority": [],
            "corroboration": {"status": "single_domain_only", "independent_domain_count": 1, "score": 0.55},
            "prompt_injection": {"detected": False, "findings": []},
            "pricing_verification": {"pricing_freshness_verified": False, "freshness_basis": "retrieval_age_only"},
            "contradictions": [],
            "product_version_verification": {"versions_found": [], "conflict_detected": False},
            "provisional_confidence": 0.7,
            "limitations": ["Role scores are heuristic."],
        },
        "claim_evidence_map": [{
            "claim": "The Basic plan costs $10 monthly.",
            "source_url": "https://vendor.example/pricing",
            "quote": "The Basic plan costs $10 monthly.",
            "qualification": "Monthly price as stated.",
            "evidence_status": "DIRECT",
        }],
    }
    record["pipeline_contract"] = build_pipeline_contract(
        "Pricing Guide", "Research official vendor pricing."
    )
    return record


def test_repair_agent_requires_claim_level_evidence_map():
    record = _repair_inputs()
    record.pop("claim_evidence_map")
    with pytest.raises(ValueError, match="claim-level evidence map"):
        repair_article(
            article="# Draft\\n\\nA short draft.",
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
    with pytest.raises(ValueError, match="without matching source evidence"):
        repair_article(
            article="# Draft\\n\\nA short draft.",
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



def test_repair_agent_sends_only_compact_sentence_context_and_evidence(monkeypatch):
    import src.article_repair_agent as repair_module

    prompts = []
    retry_settings = []
    selected_models = []

    class FakeResponse:
        text = '{"patches":[{"original_text":"A short draft.","replacement_text":"A short draft with the verified correction.","reason":"Finding 1 verified by supplied official evidence."}]}'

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
        selected_models.append((model, fallback))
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
    result = repair_article(
        article="# Draft\\n\\nA short draft.",
        research_record=record,
        diagnostics=diagnostics,
        title="Pricing Guide",
        primary_keyword="pricing",
    )
    assert result["article"].endswith("A short draft with the verified correction.")
    assert result["patch_count"] == 1
    assert len(retry_settings) == 1
    assert selected_models == [("gemini-3.8-flash", "gemini-3.8-flash")]
    assert retry_settings[0]["config"].max_output_tokens == 16384
    assert retry_settings[0]["config"].response_mime_type == "application/json"
    schema = retry_settings[0]["config"].response_schema
    assert schema["required"] == ["patches"]
    assert schema["properties"]["patches"]["items"]["required"] == [
        "original_text", "replacement_text", "reason"
    ]
    assert retry_settings[0]["config"].thinking_config.thinking_level.value == "LOW"
    assert retry_settings[0]["max_attempts"] == 2
    assert retry_settings[0]["fallback_max_attempts"] == 1
    assert retry_settings[0]["allow_fallback"] is False
    assert "precision correction agent, not a writer" in prompts[0]
    assert "Do not rewrite, polish, summarize, expand, shorten" in prompts[0]
    assert "Return an empty patches array" in prompts[0]
    assert "COMPACT FACT-CHECK FINDINGS AND MATCHED EVIDENCE" in prompts[0]
    assert "ORIGINAL-QUOTATION CORRECTION RULE" in prompts[0]
    assert "complete original article is retained by the application" in prompts[0]
    assert "match BOTH the" in prompts[0]
    assert "matching DIRECT ledger excerpt" in prompts[0]
    assert "exact_direct_excerpt" not in prompts[0] or "directly matched DIRECT evidence" in prompts[0]
    assert "wholly contained in one flagged sentence" in prompts[0]




def test_repair_is_not_required_when_fact_check_passes():
    report = {
        "passed": True,
        "findings": [
            {"verdict": "supported", "sentence": "A verified statement."},
            {"verdict": "non_factual", "sentence": "A general recommendation."},
        ],
    }
    assert _actionable_repair_findings(report) == []


def test_repair_is_not_required_when_failed_report_has_no_fix_sentence():
    report = {
        "passed": False,
        "findings": [
            {"verdict": "supported", "sentence": "A verified statement."},
            {"verdict": "non_factual", "sentence": "A general recommendation."},
        ],
        "audit_issues": [{"type": "metadata_only"}],
    }
    assert _actionable_repair_findings(report) == []


def test_repair_only_targets_explicit_unsupported_or_uncertain_sentences():
    report = {
        "passed": False,
        "findings": [
            {"verdict": "supported", "sentence": "Keep this supported sentence."},
            {"verdict": "unsupported", "sentence": "This claim is unsupported."},
            {"verdict": "uncertain", "sentence": "This claim is uncertain."},
        ],
    }
    assert _actionable_repair_findings(report) == [
        "This claim is unsupported.",
        "This claim is uncertain.",
    ]


def test_repair_returns_original_article_without_calling_model_when_not_needed(monkeypatch):
    import src.article_repair_agent as repair_module

    def fail_if_called(*args, **kwargs):
        raise AssertionError("Gemini must not run when no correction is necessary.")

    monkeypatch.setattr(repair_module, "generate_content_with_fallback", fail_if_called)
    article = "# Draft\\n\\nAll claims are supported."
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
    article = "# Draft\\n\\nSupported sentence. Unsupported claim."
    payload = {
        "patches": [{
            "original_text": "Supported sentence.",
            "replacement_text": "Changed supported sentence.",
            "reason": "The model preferred this wording.",
        }]
    }
    with pytest.raises(ValueError, match="not contained in an explicitly actionable"):
        _apply_repair_patches(
            article,
            payload,
            actionable_sentences=["Unsupported claim."],
        )


def test_repair_patch_can_only_change_a_reported_fix_sentence():
    article = "# Draft\\n\\nSupported sentence. Unsupported claim."
    payload = {
        "patches": [{
            "original_text": "Unsupported claim.",
            "replacement_text": "The supplied evidence does not establish this claim.",
            "reason": "The official source does not support the original claim.",
        }]
    }
    revised, count = _apply_repair_patches(
        article,
        payload,
        actionable_sentences=["Unsupported claim."],
    )
    assert revised == "# Draft\\n\\nSupported sentence. The supplied evidence does not establish this claim."
    assert count == 1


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
    repair_module._repair_response_diagnostics(FakeResponse(), "{}", 1200)

    output = capsys.readouterr().out
    assert "finish_reason=STOP" in output
    assert "response_chars=2" in output
    assert "prompt_chars=1200" in output
    assert "prompt_tokens=1200" in output
    assert "output_tokens=800" in output
    assert "Supported detail" not in output



def test_repair_agent_applies_only_unique_exact_patches():
    from src.article_repair_agent import _apply_repair_patches

    original = "# Title\\n\\n## Section\\n\\nThe plan costs $10.\\n\\nAnother paragraph."
    revised, count = _apply_repair_patches(original, {"patches": [{
        "original_text": "The plan costs $10.",
        "replacement_text": "The plan costs $12.",
        "reason": "The supplied official source verifies $12."
    }]}, actionable_sentences=["The plan costs $10."])
    assert revised == original.replace("The plan costs $10.", "The plan costs $12.")
    assert count == 1


def test_repair_agent_rejects_ambiguous_patch_text():
    from src.article_repair_agent import _apply_repair_patches

    original = "Repeated sentence.\\n\\nRepeated sentence."
    with pytest.raises(ValueError, match="one unique exact span"):
        _apply_repair_patches(original, {"patches": [{
            "original_text": "Repeated sentence.",
            "replacement_text": "Corrected sentence.",
            "reason": "A verified correction."
        }]}, actionable_sentences=["Repeated sentence."])


@pytest.mark.parametrize(
    "replacement, message",
    [
        ("A corrected sentence.\nA new paragraph.", "incomplete or oversized patch"),
        ("A corrected sentence. [New](https://evil.example/source)", "cannot introduce new source URLs"),
        ("## A new heading", "cannot introduce or restructure Markdown headings"),
    ],
)
def test_repair_patch_rejects_structure_or_citation_changes(replacement, message):
    article = "# Draft\n\nA short draft."
    payload = {
        "patches": [{
            "original_text": "A short draft.",
            "replacement_text": replacement,
            "reason": "Attempted change.",
        }]
    }

    with pytest.raises(ValueError, match=message):
        _apply_repair_patches(
            article,
            payload,
            actionable_sentences=["A short draft."],
        )


def test_repair_fails_closed_when_passed_report_contains_unsupported_findings():
    with pytest.raises(ValueError, match="passed=true includes unsupported"):
        _actionable_repair_findings({
            "passed": True,
            "findings": [{
                "sentence": "This claim is unsupported.",
                "verdict": "unsupported",
            }],
        })



def test_repair_processes_all_findings_in_separate_bounded_batches(monkeypatch):
    import src.article_repair_agent as repair_module

    sentences = [
        f"The Basic plan costs $20 monthly for scenario {index}."
        for index in range(1, 8)
    ]
    article = "# Pricing Guide\\n\\n## Pricing\\n\\n" + "\\n\\n".join(sentences)
    prompts = []
    batches = [sentences[:6], sentences[6:]]

    class FakeResponse:
        def __init__(self, text):
            self.text = text

    class FakeModels:
        def generate_content(self, model, contents, config=None):
            batch = batches[len(prompts)]
            prompts.append(contents)
            return FakeResponse(json.dumps({
                "patches": [{
                    "original_text": sentence,
                    "replacement_text": "The Basic plan costs $10 monthly.",
                    "reason": "The matching official source confirms the $10 monthly price.",
                } for sentence in batch]
            }))

    class FakeClient:
        def __init__(self, **kwargs):
            self.models = FakeModels()
            self.closed = False

        def close(self):
            self.closed = True

    clients = []
    def make_client(**kwargs):
        client = FakeClient(**kwargs)
        clients.append(client)
        return client

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(repair_module.genai, "Client", make_client)

    def fake_generate(client, prompt, model, fallback, **kwargs):
        return client.models.generate_content(model=model, contents=prompt), model

    monkeypatch.setattr(repair_module, "generate_content_with_fallback", fake_generate)

    record = _repair_inputs()
    findings = [{
        "sentence_number": index,
        "sentence": sentence,
        "verdict": "unsupported",
        "source_url": "https://vendor.example/pricing",
        "evidence_quote": "The Basic plan costs $10 monthly.",
        "reason": "The sentence states an unsupported $20 amount.",
    } for index, sentence in enumerate(sentences, start=1)]
    result = repair_article(
        article=article,
        research_record=record,
        diagnostics={"fact_check_report": {"passed": False, "findings": findings}},
        title="Pricing Guide",
        primary_keyword="pricing",
    )

    assert len(prompts) == 2
    assert result["attempts"] == 2
    assert result["patch_count"] == 7
    assert result["article"].count("The Basic plan costs $10 monthly.") == 7
    assert clients[0].closed is True



def test_repair_brief_rejects_word_prefix_as_direct_source_quote():
    url = "https://vendor.example/pricing"
    source_text = "The Basic plans cost $10 monthly."
    records = [{"source_url": url, "content": source_text}]
    ledger = [{
        "claim": "The Basic plan costs $10 monthly.",
        "source_url": url,
        "quote": "The Basic plan",
        "qualification": "Plan name only.",
        "evidence_status": "DIRECT",
    }]
    sentence = "The Basic plan costs $10 monthly."
    report = {
        "passed": False,
        "findings": [{
            "verdict": "unsupported",
            "sentence": sentence,
            "source_url": url,
            "evidence_quote": "",
            "reason": "The price is not supported by this excerpt.",
        }],
    }

    with pytest.raises(ValueError, match="without matching source evidence"):
        _build_compact_repair_brief(sentence, report, records, ledger)


def test_compact_repair_brief_carries_every_quote_issue_and_matching_source():
    url_a = "https://vendor.example/basic"
    url_b = "https://vendor.example/pro"
    quote_a = "The Basic plan costs $10 monthly."
    quote_b = "The Pro plan includes unlimited seats."
    article = f'The vendor states "{quote_a}" and "{quote_b}".'
    source_records = [
        {"source_url": url_a, "content": quote_a},
        {"source_url": url_b, "content": quote_b},
    ]
    ledger = [
        {
            "claim": quote_a,
            "source_url": url_a,
            "quote": quote_a,
            "qualification": "Basic plan price.",
            "evidence_status": "DIRECT",
        },
        {
            "claim": quote_b,
            "source_url": url_b,
            "quote": quote_b,
            "qualification": "Pro plan seats.",
            "evidence_status": "DIRECT",
        },
    ]
    quote_issues = [
        {
            "quotation": quote_a,
            "source_url": url_a,
            "evidence_quote": quote_a,
            "reason": "First quote requires correction.",
        },
        {
            "quotation": quote_b,
            "source_url": url_b,
            "evidence_quote": quote_b,
            "reason": "Second quote requires correction.",
        },
    ]
    report = {
        "findings": [{
            "sentence": article,
            "verdict": "unsupported",
            "source_url": url_a,
            "evidence_quote": "",
            "reason": "Two quotations need correction.",
            "quotation_integrity_issues": quote_issues,
        }]
    }

    brief = _build_compact_repair_brief(article, report, source_records, ledger)

    assert brief[0]["quotation_integrity_issues"] == quote_issues
    assert {item["source_url"] for item in brief[0]["evidence"]} == {url_a, url_b}



def test_repair_engine_receives_exact_first_draft_quotes_and_direct_status():
    source_url = "https://vendor.example/pricing"
    verified_quote = "The Basic plan costs $10 monthly."
    unverified_quote = "The Premium plan includes 10 seats."
    original_article = (
        f'The vendor states, "{verified_quote}".\\n\\n'
        f'The draft also says, "{unverified_quote}".'
    )
    sources = [{
        "source_url": source_url,
        "content": verified_quote,
    }]
    ledger = [{
        "source_url": source_url,
        "quote": verified_quote,
        "evidence_status": "DIRECT",
    }]

    reference = json.loads(
        _original_quote_reference(original_article, sources, ledger)
    )

    assert reference == [
        {
            "original_quote": verified_quote,
            "verified_direct_source_urls": [source_url],
        },
        {
            "original_quote": unverified_quote,
            "verified_direct_source_urls": [],
        },
    ]



def test_repair_quote_reference_filters_to_quotes_in_current_batch():
    source_url = "https://vendor.example/pricing"
    first = "The Basic plan costs $10 monthly."
    second = "The Premium plan includes 10 seats."
    original_article = f'The vendor states, "{first}".\n\nThe draft also says, "{second}".'
    sources = [{"source_url": source_url, "content": first}]
    ledger = [{"source_url": source_url, "quote": first, "evidence_status": "DIRECT"}]

    reference = json.loads(_original_quote_reference(
        original_article,
        sources,
        ledger,
        relevant_quotations=[second],
    ))

    assert reference == [{
        "original_quote": second,
        "verified_direct_source_urls": [],
    }]



def test_repair_splits_batch_after_gemini_max_tokens_and_completes_each_finding(monkeypatch):
    import src.article_repair_agent as repair_module

    article = (
        "# Pricing Guide\\n\\n"
        "The Basic plan costs $20 monthly. The Pro plan costs $30 monthly."
    )
    sentences = [
        "The Basic plan costs $20 monthly.",
        "The Pro plan costs $30 monthly.",
    ]
    findings = [{
        "sentence_number": index,
        "sentence": sentence,
        "verdict": "unsupported",
        "source_url": "https://vendor.example/pricing",
        "evidence_quote": "The Basic plan costs $10 monthly.",
        "reason": "The stated price is unsupported.",
    } for index, sentence in enumerate(sentences, start=1)]

    class FakeResponse:
        def __init__(self, text, finish_reason):
            self.text = text
            self.candidates = [type("Candidate", (), {"finish_reason": finish_reason})()]
            self.prompt_feedback = None
            self.usage_metadata = None

    class FakeClient:
        def __init__(self, **kwargs):
            self.closed = False
            self.models = type("Models", (), {})()

        def close(self):
            self.closed = True

    clients = []
    def make_client(**kwargs):
        client = FakeClient(**kwargs)
        clients.append(client)
        return client

    prompts = []
    def fake_generate(client, prompt, model, fallback, **kwargs):
        prompts.append(prompt)
        if len(prompts) == 1:
            return FakeResponse("", "MAX_TOKENS"), model
        marker = "COMPACT FACT-CHECK FINDINGS AND MATCHED EVIDENCE:\\n"
        brief_text = prompt.split(marker, 1)[1].split("\\n\\nJSON OUTPUT SHAPE", 1)[0]
        brief = json.loads(brief_text)
        original = brief[0]["original_sentence"]
        replacement = (
            "The Basic plan costs $10 monthly."
            if original == sentences[0]
            else ""
        )
        return FakeResponse(json.dumps({"patches": [{
            "original_text": original,
            "replacement_text": replacement,
            "reason": "The supplied source does not support the original claim.",
        }]}), "STOP"), model

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(repair_module.genai, "Client", make_client)
    monkeypatch.setattr(repair_module, "generate_content_with_fallback", fake_generate)

    result = repair_article(
        article=article,
        research_record=_repair_inputs(),
        diagnostics={"fact_check_report": {"passed": False, "findings": findings}},
        title="Pricing Guide",
        primary_keyword="pricing",
    )

    assert len(prompts) == 3
    assert result["attempts"] == 2
    assert result["patch_count"] == 2
    assert "The Basic plan costs $10 monthly." in result["article"]
    assert "The Pro plan costs $30 monthly." not in result["article"]
    assert clients[0].closed is True
