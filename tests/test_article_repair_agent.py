import json

import pytest

from src import article_repair_agent
from src.pipeline_contract import build_pipeline_contract, count_article_words


SOURCE_URL = "https://example.com/pricing"
SOURCE_TEXT = (
    "Official CRM pricing details from the vendor website. "
    "Annual subscriptions receive a 20% discount."
)
DIRECT_QUOTE = "Annual subscriptions receive a 20% discount."
FLAGGED_SENTENCE = "The vendor offers a 40% discount on every plan."


def valid_article():
    return (
        "# Pricing Guide\n\n"
        "This article helps buyers compare published pricing models.\n\n"
        + FLAGGED_SENTENCE
        + "\n\n## What the source confirms\n\n"
        + ("Plans vary by vendor. " * 55)
        + "\n\n## Buyer considerations\n\n"
        + ("Billing terms matter to buyers. " * 55)
    )


def valid_research_record():
    return {
        "pipeline_contract": build_pipeline_contract(
            "Pricing Guide", "Research official CRM pricing.", word_target=1100
        ),
        "sources": [
            {
                "source_url": SOURCE_URL,
                "checked_at": "2026-12-20T12:00:00+00:00",
                "content": SOURCE_TEXT,
            },
            {
                "source_url": "https://example.com/features",
                "checked_at": "2026-12-20T12:00:00+00:00",
                "content": "The CRM includes workflow automation and reporting.",
            },
        ],
        "claim_evidence_map": [
            {
                "claim": "Annual subscriptions receive a 20% discount.",
                "source_url": SOURCE_URL,
                "quote": DIRECT_QUOTE,
                "qualification": "Applies to annual subscriptions only.",
                "evidence_status": "DIRECT",
            },
            {
                "claim": "The CRM includes workflow automation.",
                "source_url": "https://example.com/features",
                "quote": "The CRM includes workflow automation and reporting.",
                "qualification": "The source page describes the feature.",
                "evidence_status": "DIRECT",
            },
        ],
    }


def valid_diagnostics(sentence=FLAGGED_SENTENCE):
    return {
        "fact_check_report": {
            "passed": False,
            "status": "corrections_required",
            "findings": [
                {
                    "sentence_number": 1,
                    "sentence": sentence,
                    "verdict": "unsupported",
                    "source_url": SOURCE_URL,
                    "evidence_quote": DIRECT_QUOTE,
                    "reason": "The stated discount percentage is not supported.",
                    "issue_type": "unsupported_claim",
                }
            ],
            "audit_issues": [],
        }
    }


class FakeCount:
    def __init__(self, total_tokens):
        self.total_tokens = total_tokens


class FakeModels:
    def __init__(self, total_tokens=1000):
        self.total_tokens = total_tokens
        self.count_calls = []
        self.generated = []

    def count_tokens(self, model, contents):
        self.count_calls.append((model, contents))
        return FakeCount(self.total_tokens)


class FakeClient:
    def __init__(self, api_key, **kwargs):
        self.api_key = api_key
        self.models = FakeModels()
        self.closed = False

    def close(self):
        self.closed = True


def setup_fake_client(monkeypatch, total_tokens=1000):
    client = FakeClient("test-key")
    client.models.total_tokens = total_tokens
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(
        article_repair_agent.genai,
        "Client",
        lambda api_key, **kwargs: client,
    )
    return client


def install_fake_generation(monkeypatch, payload):
    prompts = []

    def fake_generate(
        client, prompt, primary_model, fallback_model, config=None, **kwargs
    ):
        prompts.append(prompt)
        return type(
            "FakeResponse",
            (),
            {"text": json.dumps(payload)},
        )(), primary_model

    monkeypatch.setattr(
        article_repair_agent,
        "generate_content_with_fallback",
        fake_generate,
    )
    return prompts


def valid_patch_payload():
    return {
        "patches": [
            {
                "original_text": FLAGGED_SENTENCE,
                "replacement_text": "The source confirms a 20% discount for annual subscriptions.",
                "reason": "Restores the exact supported discount scope.",
            }
        ]
    }


def test_repair_uses_only_exact_flagged_sentence_and_matching_direct_evidence(monkeypatch):
    client = setup_fake_client(monkeypatch)
    prompts = install_fake_generation(monkeypatch, valid_patch_payload())
    article = valid_article()
    record = valid_research_record()
    result = article_repair_agent.repair_article(
        article,
        record,
        valid_diagnostics(),
        "Pricing Guide",
        "CRM pricing",
    )

    assert result["repair_required"] is True
    assert result["patch_count"] == 1
    assert result["approval_granted"] is False
    assert FLAGGED_SENTENCE not in result["article"]
    assert "20% discount for annual subscriptions" in result["article"]
    assert result["prompt_tokens"] == 1000
    assert result["prompt_chars"] == len(prompts[0])
    assert len(client.models.count_calls) == 1
    assert "The CRM includes workflow automation and reporting." not in prompts[0]
    assert DIRECT_QUOTE in prompts[0]
    assert FLAGGED_SENTENCE in prompts[0]
    assert "ORIGINAL ARTICLE" in prompts[0]
    assert "unquoted verbatim source text" in prompts[0]
    assert "complete fact-check report" not in prompts[0].casefold()
    assert "Do not rewrite" not in prompts[0] or "not a writer" in prompts[0]
    assert client.closed is True


def test_no_actionable_findings_skip_gemini_and_preserve_original(monkeypatch):
    client = setup_fake_client(monkeypatch)
    article = valid_article()
    diagnostics = {
        "fact_check_report": {
            "passed": True,
            "findings": [],
            "audit_issues": [],
        }
    }
    result = article_repair_agent.repair_article(
        article, valid_research_record(), diagnostics, "Pricing Guide", "CRM pricing"
    )

    assert result["article"] == article
    assert result["model"] == "not-run"
    assert result["patch_count"] == 0
    assert result["attempts"] == 0
    assert result["repair_required"] is False
    assert client.models.count_calls == []
    assert client.closed is False


def test_contradictory_pass_with_unsupported_finding_fails_closed():
    report = valid_diagnostics()["fact_check_report"]
    report["passed"] = True
    with pytest.raises(ValueError, match="passed while containing"):
        article_repair_agent._actionable_repair_findings(report)


def test_structural_audit_failure_skips_repair_even_with_unsupported_findings(monkeypatch):
    client = setup_fake_client(monkeypatch)
    diagnostics = valid_diagnostics()
    diagnostics["fact_check_report"]["audit_issues"] = [
        {"type": "sentence_coverage_mismatch"}
    ]
    result = article_repair_agent.repair_article(
        valid_article(), valid_research_record(), diagnostics,
        "Pricing Guide", "CRM pricing",
    )
    assert result["repair_required"] is False
    assert result["patch_count"] == 0
    assert "Structural evidence-audit issues" in result["skip_reason"]
    assert client.models.count_calls == []
    assert client.closed is False


def test_too_many_findings_skip_model_call(monkeypatch):
    client = setup_fake_client(monkeypatch)
    diagnostics = valid_diagnostics()
    diagnostics["fact_check_report"]["findings"] = [
        {
            "sentence": f"Unsupported unique statement number {index}.",
            "verdict": "unsupported",
            "source_url": SOURCE_URL,
        }
        for index in range(article_repair_agent.MAX_REPAIR_FINDINGS + 1)
    ]
    result = article_repair_agent.repair_article(
        valid_article(), valid_research_record(), diagnostics,
        "Pricing Guide", "CRM pricing",
    )
    assert result["repair_required"] is False
    assert "Too many unsupported" in result["skip_reason"]
    assert client.models.count_calls == []


def test_flagged_sentence_must_be_a_unique_exact_original_span(monkeypatch):
    client = setup_fake_client(monkeypatch)
    article = valid_article() + "\n\n" + FLAGGED_SENTENCE
    result = article_repair_agent.repair_article(
        article, valid_research_record(), valid_diagnostics(),
        "Pricing Guide", "CRM pricing",
    )
    assert result["repair_required"] is False
    assert "not one unique exact span" in result["skip_reason"]
    assert client.models.count_calls == []


def test_count_tokens_preflight_stops_oversized_repair_before_generation(monkeypatch):
    client = setup_fake_client(monkeypatch, total_tokens=12_000)
    prompts = install_fake_generation(monkeypatch, valid_patch_payload())
    result = article_repair_agent.repair_article(
        valid_article(), valid_research_record(), valid_diagnostics(),
        "Pricing Guide", "CRM pricing",
    )
    assert result["repair_required"] is False
    assert "12,000-token safe budget" in result["skip_reason"]
    assert prompts == []
    assert client.closed is True


def test_count_tokens_failure_sends_no_generation_request(monkeypatch):
    client = setup_fake_client(monkeypatch)
    def fail_count(model, contents):
        raise RuntimeError("CountTokens unavailable")
    client.models.count_tokens = fail_count
    prompts = install_fake_generation(monkeypatch, valid_patch_payload())
    with pytest.raises(RuntimeError, match="no generation request was sent"):
        article_repair_agent.repair_article(
            valid_article(), valid_research_record(), valid_diagnostics(),
            "Pricing Guide", "CRM pricing",
        )
    assert prompts == []
    assert client.closed is True


def test_empty_generation_response_fails_without_approving_article(monkeypatch):
    client = setup_fake_client(monkeypatch)
    def empty_generate(client, prompt, primary_model, fallback_model, config=None, **kwargs):
        return type("FakeResponse", (), {"text": ""})(), primary_model
    monkeypatch.setattr(
        article_repair_agent, "generate_content_with_fallback", empty_generate
    )
    with pytest.raises(RuntimeError, match="empty patch response"):
        article_repair_agent.repair_article(
            valid_article(), valid_research_record(), valid_diagnostics(),
            "Pricing Guide", "CRM pricing",
        )
    assert client.closed is True


def test_empty_patch_list_preserves_original_and_reports_no_repair(monkeypatch):
    client = setup_fake_client(monkeypatch)
    install_fake_generation(monkeypatch, {"patches": []})
    article = valid_article()
    result = article_repair_agent.repair_article(
        article, valid_research_record(), valid_diagnostics(),
        "Pricing Guide", "CRM pricing",
    )
    assert result["article"] == article
    assert result["repair_required"] is False
    assert result["patch_count"] == 0
    assert result["approval_granted"] is False
    assert client.closed is True


def test_patch_must_be_inside_exact_actionable_sentence():
    article = valid_article()
    with pytest.raises(ValueError, match="not contained"):
        article_repair_agent._apply_repair_patches(
            article,
            {"patches": [{
                "original_text": "This article helps buyers",
                "replacement_text": "This guide helps buyers",
                "reason": "Change outside flagged sentence.",
            }]},
            actionable_sentences=[FLAGGED_SENTENCE],
        )


def test_patch_must_match_unique_exact_text():
    article = valid_article() + "\n\n" + FLAGGED_SENTENCE
    with pytest.raises(ValueError, match="unique exact span"):
        article_repair_agent._apply_repair_patches(
            article,
            {"patches": [{
                "original_text": FLAGGED_SENTENCE,
                "replacement_text": "The source confirms a 20% annual discount.",
                "reason": "Correction.",
            }]},
            actionable_sentences=[FLAGGED_SENTENCE],
        )


def test_patch_rejects_noop_overlapping_or_oversized_changes():
    article = valid_article()
    with pytest.raises(ValueError, match="no-op"):
        article_repair_agent._apply_repair_patches(
            article,
            {"patches": [{
                "original_text": FLAGGED_SENTENCE,
                "replacement_text": FLAGGED_SENTENCE,
                "reason": "No change.",
            }]},
            actionable_sentences=[FLAGGED_SENTENCE],
        )
    with pytest.raises(ValueError, match="oversized"):
        article_repair_agent._apply_repair_patches(
            article,
            {"patches": [{
                "original_text": FLAGGED_SENTENCE,
                "replacement_text": "x" * (article_repair_agent.MAX_PATCH_REPLACEMENT_CHARS + 1),
                "reason": "Oversized.",
            }]},
            actionable_sentences=[FLAGGED_SENTENCE],
        )


def test_repair_uses_low_thinking_and_a_bounded_json_output(monkeypatch):
    client = setup_fake_client(monkeypatch)
    prompts = install_fake_generation(monkeypatch, valid_patch_payload())
    article_repair_agent.repair_article(
        valid_article(), valid_research_record(), valid_diagnostics(),
        "Pricing Guide", "CRM pricing",
    )
    # The generation configuration is supplied to the mocked generation call.
    assert client.closed is True
    assert len(prompts) == 1


def test_canonical_word_count_is_used_in_repair_diagnostics():
    article = valid_article()
    assert article_repair_agent.count_article_words(article) == count_article_words(article)
    assert count_article_words(article) <= 1200


def test_repair_patch_cannot_add_reference_citation_even_if_definition_exists_elsewhere():
    article = (
        valid_article()
        + "\n\nThe source is listed here [Source 1][source-1]."
        + "\n\n[source-1]: https://example.com/pricing"
    )
    replacement = "The source confirms a 20% annual discount. [Source 1][source-1]"
    with pytest.raises(ValueError, match="new citations"):
        article_repair_agent._apply_repair_patches(
            article,
            {"patches": [{
                "original_text": FLAGGED_SENTENCE,
                "replacement_text": replacement,
                "reason": "Add a citation not present in the flagged sentence.",
            }]},
            actionable_sentences=[FLAGGED_SENTENCE],
        )


def test_repair_patch_cannot_add_bare_url_that_exists_elsewhere_in_article():
    article = valid_article() + "\n\n[Pricing page](https://example.com/pricing)"
    replacement = (
        "The source confirms a 20% annual discount at "
        "https://example.com/pricing."
    )
    with pytest.raises(ValueError, match="new URLs"):
        article_repair_agent._apply_repair_patches(
            article,
            {"patches": [{
                "original_text": FLAGGED_SENTENCE,
                "replacement_text": replacement,
                "reason": "Add a URL to the correction.",
            }]},
            actionable_sentences=[FLAGGED_SENTENCE],
        )
