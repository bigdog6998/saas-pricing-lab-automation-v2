import json
import threading
import time

import pytest

from src import evidence_assistant


SOURCE_URL = "https://vendor.example/pricing"
SOURCE_TEXT = (
    "The Basic plan costs $10 per month. "
    "The vendor lists customer support as an included service."
)


class FakeResponse:
    def __init__(self, text):
        self.text = text


class FakeClient:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


def research_record():
    return {
        "source_url": SOURCE_URL,
        "checked_at": "2026-12-10T12:00:00+00:00",
        "source_content": SOURCE_TEXT,
        "research": (
            "## Claim-Level Evidence Map\n"
            "Claim: The Basic plan costs $10 per month.\n"
            f"Source URL: {SOURCE_URL}\n"
            "Exact quotation: The Basic plan costs $10 per month.\n"
            "Qualification: Monthly price as stated.\n"
            "Evidence status: DIRECT\n\n"
            "Claim: The plan includes SSO.\n"
            f"Source URL: {SOURCE_URL}\n"
            "Exact quotation: \n"
            "Qualification: Not established by the source.\n"
            "Evidence status: ABSENT\n"
        ),
        "claim_evidence_map": [{
            "claim": "The Basic plan costs $10 per month.",
            "source_url": SOURCE_URL,
            "quote": "The Basic plan costs $10 per month.",
            "qualification": "Monthly price as stated.",
            "evidence_status": "DIRECT",
        }, {
            "claim": "The plan includes SSO.",
            "source_url": SOURCE_URL,
            "quote": "",
            "qualification": "Not established by the source.",
            "evidence_status": "ABSENT",
        }],
        "sources": [{
            "source_url": SOURCE_URL,
            "checked_at": "2026-12-10T12:00:00+00:00",
            "content": SOURCE_TEXT,
        }],
    }


def audit_payload(*items):
    return json.dumps({"sentences": list(items)})


def item(text, verdict="supported", quote="", url=SOURCE_URL, reason=""):
    return {
        "text": text,
        "verdict": verdict,
        "source_url": url,
        "quote": quote,
        "reason": reason,
    }


def configure_auditor(monkeypatch, payload):
    client = FakeClient()
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(
        evidence_assistant.genai,
        "Client",
        lambda **kwargs: client,
    )
    captured = {}
    def fake_generate(*args, **kwargs):
        captured["prompt"] = args[1]
        captured["config"] = kwargs.get("config")
        captured["max_attempts"] = kwargs.get("max_attempts")
        return FakeResponse(payload), "test-auditor"
    monkeypatch.setattr(
        evidence_assistant,
        "generate_content_with_fallback",
        fake_generate,
    )
    client.captured = captured
    return client



def test_evidence_auditor_receives_complete_long_claim_qualification(monkeypatch):
    qualification = ("Per-user monthly billing applies only to eligible accounts. " * 30).strip()
    record = research_record()
    record["claim_evidence_map"] = [{
        "claim": "The Basic plan costs $10 per month.",
        "source_url": SOURCE_URL,
        "quote": "The Basic plan costs $10 per month.",
        "qualification": qualification,
        "evidence_status": "DIRECT",
    }]
    record["research"] = f"""## Claim-Level Evidence Map
Claim: The Basic plan costs $10 per month.
Source URL: {SOURCE_URL}
Exact quotation: The Basic plan costs $10 per month.
Qualification: {qualification}
Evidence status: DIRECT
"""
    sentence = "The Basic plan costs $10 per month."
    client = configure_auditor(
        monkeypatch,
        audit_payload(item(sentence, quote="The Basic plan costs $10 per month.")),
    )

    result = evidence_assistant.audit_article_claims(sentence, record)

    assert result["passed"] is True
    assert qualification in client.captured["prompt"]


def test_article_sentence_extraction_ignores_headings_and_code():
    article = r"""# Pricing

## Plans

The Basic plan costs $10 per month. Compare the plans before choosing.

```text
This is a code example, not article prose.
```
"""
    assert evidence_assistant.article_sentences(article) == [
        "The Basic plan costs $10 per month.",
        "Compare the plans before choosing.",
    ]


def test_non_factual_guidance_blocks_audit_even_when_other_sentences_are_supported(monkeypatch):
    first = "The Basic plan costs $10 per month."
    second = "Compare the plans before choosing."
    payload = audit_payload(
        item(first, quote="The Basic plan costs $10 per month."),
        item(second, verdict="non_factual", quote="", url=""),
    )
    client = configure_auditor(monkeypatch, payload)

    result = evidence_assistant.audit_article_claims(
        "# Pricing\n\n" + first + " " + second,
        research_record(),
    )

    assert result["passed"] is False
    assert "CLAIM-LEVEL RESEARCH LEDGER" in client.captured["prompt"]
    assert "POST-REPAIR CHECK" in client.captured["prompt"]
    assert "matching DIRECT claim-ledger entry" in client.captured["prompt"]
    assert "PRICING CLAIM CHECK — REQUIRED" in client.captured["prompt"]
    assert "monthly display requires an annual commitment" in client.captured["prompt"]
    assert "seat/user/account/usage basis" in client.captured["prompt"]
    assert "never approve it from a matching number alone" in client.captured["prompt"]
    assert "ask/check/confirm whether a vendor" in client.captured["prompt"]
    assert " ".join(client.captured["prompt"].split()).find("never disguise a factual claim as editorial prose") >= 0
    assert "otherwise say that no supported replacement is available" in client.captured["prompt"]
    assert "Replacement candidate:" in client.captured["prompt"]
    assert "This is only a handoff hint, never proof" in client.captured["prompt"]
    assert "including reader guidance that needs factual replacement" in client.captured["prompt"]
    assert "every non_factual sentence is nevertheless an actionable content defect" in client.captured["prompt"]
    assert client.captured["config"].response_mime_type == "application/json"
    assert client.captured["config"].max_output_tokens == 8192
    assert client.captured["max_attempts"] == 2
    assert "The Basic plan costs $10 per month." in client.captured["prompt"]
    assert "AMBIGUOUS, CONFLICTING, and ABSENT entries do not support factual assertions" in client.captured["prompt"]
    assert result["sentence_count"] == 2
    assert result["supported_count"] == 1
    assert result["non_factual_count"] == 1
    assert client.closed is True


def test_invalid_direct_claim_ledger_quote_blocks_audit_before_model_call(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    record = research_record()
    record["claim_evidence_map"][0]["quote"] = "A different unsupported quotation."
    monkeypatch.setattr(
        evidence_assistant.genai,
        "Client",
        lambda **kwargs: pytest.fail("Model client must not be created."),
    )
    with pytest.raises(ValueError, match="does not match the original research brief|direct claim-ledger quotation"):
        evidence_assistant.audit_article_claims(
            "The Basic plan costs $10 per month.",
            record,
        )


def test_unknown_non_direct_claim_ledger_source_blocks_audit(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    record = research_record()
    record["claim_evidence_map"][1]["source_url"] = "https://unknown.example/page"
    monkeypatch.setattr(
        evidence_assistant.genai,
        "Client",
        lambda **kwargs: pytest.fail("Model client must not be created."),
    )
    with pytest.raises(ValueError, match="does not match the original research brief|non-direct claim-ledger entry"):
        evidence_assistant.audit_article_claims(
            "The Basic plan costs $10 per month.",
            record,
        )


def test_claim_with_quote_not_found_in_source_fails(monkeypatch):
    sentence = "The Basic plan costs $10 per month."
    payload = audit_payload(item(sentence, quote="The Basic plan costs $99 per month."))
    configure_auditor(monkeypatch, payload)

    result = evidence_assistant.audit_article_claims(sentence, research_record())

    assert result["passed"] is False
    assert any("internal evidence excerpt (quotation) does not appear" in error for error in result["errors"])


def test_unsupported_claim_fails_even_when_sentence_is_covered(monkeypatch):
    sentence = "The plan includes SSO."
    payload = audit_payload(item(
        sentence,
        verdict="unsupported",
        quote="",
        url="",
        reason="No plan-specific evidence.",
    ))
    configure_auditor(monkeypatch, payload)

    result = evidence_assistant.audit_article_claims(sentence, research_record())

    assert result["passed"] is False
    assert result["reviewed_count"] == 1


def test_uncertain_claim_fails_closed(monkeypatch):
    sentence = "The plan includes customer support."
    payload = audit_payload(item(
        sentence,
        verdict="uncertain",
        quote="",
        url="",
        reason="Source context is ambiguous.",
    ))
    configure_auditor(monkeypatch, payload)

    result = evidence_assistant.audit_article_claims(sentence, research_record())

    assert result["passed"] is False


def test_generic_business_vocabulary_is_not_enough_to_force_factual_verdict(monkeypatch):
    sentence = (
        "A plan comparison offers a framework for organizing questions "
        "about each service."
    )
    payload = audit_payload(item(sentence, verdict="non_factual", quote="", url=""))
    configure_auditor(monkeypatch, payload)

    result = evidence_assistant.audit_article_claims(sentence, research_record())

    assert result["passed"] is False
    assert result["sentences"][0]["verdict"] == "non_factual"
    assert result["failure_issue_counts"]["non_factual_guidance_requires_replacement"] == 1


def test_direct_vendor_assertion_still_requires_evidence_without_feature_keyword(monkeypatch):
    sentence = "The vendor lists customer support as an included service."
    payload = audit_payload(item(sentence, verdict="non_factual", quote="", url=""))
    configure_auditor(monkeypatch, payload)

    result = evidence_assistant.audit_article_claims(sentence, research_record())

    assert result["passed"] is False
    assert result["sentences"][0]["verdict"] == "unsupported"
    assert result["failure_issue_counts"]["factual_claim_mislabeled_non_factual"] == 1


def test_model_cannot_label_sso_claim_as_non_factual(monkeypatch):
    sentence = "This plan includes SSO."
    payload = audit_payload(item(sentence, verdict="non_factual", quote="", url=""))
    configure_auditor(monkeypatch, payload)

    result = evidence_assistant.audit_article_claims(sentence, research_record())

    assert result["passed"] is False
    assert any("incorrectly labelled non-factual" in error for error in result["errors"])


def test_missing_article_sentence_from_audit_fails(monkeypatch):
    first = "The Basic plan costs $10 per month."
    second = "The vendor lists customer support as an included service."
    payload = audit_payload(item(first, quote="The Basic plan costs $10 per month."))
    configure_auditor(monkeypatch, payload)

    result = evidence_assistant.audit_article_claims(
        first + " " + second,
        research_record(),
    )

    assert result["passed"] is False
    assert any("every article sentence" in error for error in result["errors"])


def test_extra_or_rewritten_sentence_from_audit_fails(monkeypatch):
    expected = "The Basic plan costs $10 per month."
    payload = audit_payload(item(
        "The Basic plan costs ten dollars monthly.",
        quote="The Basic plan costs $10 per month.",
    ))
    configure_auditor(monkeypatch, payload)

    result = evidence_assistant.audit_article_claims(expected, research_record())

    assert result["passed"] is False
    assert any("sentence coverage" in error for error in result["errors"])


def test_supported_claim_requires_a_known_source_url(monkeypatch):
    sentence = "The Basic plan costs $10 per month."
    payload = audit_payload(item(
        sentence,
        quote="The Basic plan costs $10 per month.",
        url="https://unknown.example/fake",
    ))
    configure_auditor(monkeypatch, payload)

    result = evidence_assistant.audit_article_claims(sentence, research_record())

    assert result["passed"] is False
    assert any("missing its source" in error for error in result["errors"])


def test_invalid_source_inventory_fails_before_model_call(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    record = research_record()
    record["sources"] = [{
        "source_url": "http://vendor.example/pricing",
        "content": SOURCE_TEXT,
    }]

    with pytest.raises(ValueError, match="source evidence"):
        evidence_assistant.audit_article_claims(
            "The Basic plan costs $10 per month.",
            record,
        )


def test_missing_api_key_stops_audit(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        evidence_assistant.audit_article_claims(
            "The Basic plan costs $10 per month.",
            research_record(),
        )


def test_malformed_json_response_fails_closed(monkeypatch):
    configure_auditor(monkeypatch, "not json")

    with pytest.raises(ValueError, match="malformed JSON"):
        evidence_assistant.audit_article_claims(
            "The Basic plan costs $10 per month.",
            research_record(),
        )



def test_reader_advice_can_mention_guarantees_without_claiming_vendor_promise(monkeypatch):
    sentence = (
        "Review auto-renewal clauses, price-lock guarantees, and data-export "
        "policies prior to signing."
    )
    payload = audit_payload(item(
        sentence,
        verdict="non_factual",
        quote="",
        url="",
        reason="Reader-directed recommendation, not a vendor promise.",
    ))
    configure_auditor(monkeypatch, payload)

    result = evidence_assistant.audit_article_claims(sentence, research_record())

    assert result["passed"] is False
    assert result["advisory_count"] == 1
    assert result["sentences"][0]["verdict"] == "non_factual"


def test_imperative_sentence_with_named_vendor_claim_is_not_advice(monkeypatch):
    sentence = "Compare the options carefully because Acme offers SSO."
    payload = audit_payload(item(sentence, verdict="non_factual", quote="", url=""))
    configure_auditor(monkeypatch, payload)

    result = evidence_assistant.audit_article_claims(sentence, research_record())

    assert result["passed"] is False
    assert result["sentences"][0]["verdict"] == "unsupported"
    assert any("incorrectly labelled non-factual" in error for error in result["errors"])


def test_imperative_sentence_with_named_vendor_has_claim_is_not_advice(monkeypatch):
    sentence = "Compare the options carefully because Acme has SSO."
    payload = audit_payload(item(sentence, verdict="non_factual", quote="", url=""))
    configure_auditor(monkeypatch, payload)

    result = evidence_assistant.audit_article_claims(sentence, research_record())

    assert result["passed"] is False
    assert result["sentences"][0]["verdict"] == "unsupported"
    assert any("incorrectly labelled non-factual" in error for error in result["errors"])


def test_ask_vendor_whether_feature_is_available_is_reader_advice(monkeypatch):
    sentence = "Ask the vendor whether its plan includes SSO before signing."
    payload = audit_payload(item(sentence, verdict="non_factual", quote="", url=""))
    configure_auditor(monkeypatch, payload)

    result = evidence_assistant.audit_article_claims(sentence, research_record())

    assert result["passed"] is False
    assert result["advisory_count"] == 1
    assert result["sentences"][0]["verdict"] == "non_factual"


def test_confirm_whether_named_vendor_supports_feature_is_reader_advice(monkeypatch):
    sentence = "Confirm whether Acme supports SAML before selecting a plan."
    payload = audit_payload(item(sentence, verdict="non_factual", quote="", url=""))
    configure_auditor(monkeypatch, payload)

    result = evidence_assistant.audit_article_claims(sentence, research_record())

    assert result["passed"] is False
    assert result["advisory_count"] == 1


def test_actual_vendor_guarantee_claim_still_requires_evidence(monkeypatch):
    sentence = "The vendor guarantees a price lock for annual contracts."
    payload = audit_payload(item(
        sentence,
        verdict="non_factual",
        quote="",
        url="",
    ))
    configure_auditor(monkeypatch, payload)

    result = evidence_assistant.audit_article_claims(sentence, research_record())

    assert result["passed"] is False
    assert any("incorrectly labelled non-factual" in error for error in result["errors"])


def test_reader_advice_about_regulatory_topics_is_not_a_compliance_claim(monkeypatch):
    sentence = "Review GDPR requirements with your legal adviser before selecting a provider."
    payload = audit_payload(item(sentence, verdict="non_factual", quote="", url=""))
    configure_auditor(monkeypatch, payload)

    result = evidence_assistant.audit_article_claims(sentence, research_record())

    assert result["passed"] is False
    assert result["advisory_count"] == 1


def test_imperative_opening_does_not_override_unsupported_model_verdict(monkeypatch):
    sentence = "Compare plans carefully before choosing."
    payload = audit_payload(item(
        sentence,
        verdict="unsupported",
        quote="",
        url="",
        reason="The auditor could not verify the classification.",
    ))
    configure_auditor(monkeypatch, payload)

    result = evidence_assistant.audit_article_claims(sentence, research_record())

    assert result["passed"] is False
    assert result["sentences"][0]["verdict"] == "unsupported"
    assert result["advisory_count"] == 0


def test_coverage_diagnostics_count_rewritten_and_duplicate_sentences(monkeypatch):
    expected_one = "The Basic plan costs $10 per month."
    expected_two = "The vendor lists customer support as an included service."
    payload = audit_payload(
        item(expected_one, quote="The Basic plan costs $10 per month."),
        item(expected_one, quote="The Basic plan costs $10 per month."),
    )
    configure_auditor(monkeypatch, payload)

    result = evidence_assistant.audit_article_claims(
        expected_one + " " + expected_two,
        research_record(),
    )

    assert result["passed"] is False
    assert result["coverage_missing_count"] == 1
    assert result["coverage_unexpected_count"] == 1
    assert result["coverage_duplicate_count"] == 1
    assert result["article_duplicate_sentence_count"] == 0
    assert result["audit_duplicate_sentence_count"] == 1



def test_duplicate_article_sentences_are_reported_separately_from_audit_duplicates(monkeypatch):
    sentence = "The Basic plan costs $10 per month."
    payload = audit_payload(
        item(sentence, quote="The Basic plan costs $10 per month."),
        item(sentence, quote="The Basic plan costs $10 per month."),
    )
    configure_auditor(monkeypatch, payload)

    result = evidence_assistant.audit_article_claims(
        sentence + " " + sentence,
        research_record(),
    )

    assert result["passed"] is True
    assert result["coverage_missing_count"] == 0
    assert result["coverage_unexpected_count"] == 0
    assert result["article_duplicate_sentence_count"] == 1
    assert result["audit_duplicate_sentence_count"] == 1



def test_audit_returns_bounded_failure_codes_without_sentence_text(monkeypatch):
    unsupported = "The plan includes SSO."
    missing_quote = "The Basic plan costs $10 per month."
    payload = audit_payload(
        item(
            unsupported,
            verdict="unsupported",
            quote="",
            url="",
            reason="Private model explanation must not enter diagnostic output.",
        ),
        item(
            missing_quote,
            quote="The Basic plan costs $99 per month.",
        ),
    )
    configure_auditor(monkeypatch, payload)

    result = evidence_assistant.audit_article_claims(
        unsupported + " " + missing_quote,
        research_record(),
    )

    assert result["passed"] is False
    assert result["failure_diagnostics"] == [
        {"sentence_index": 1, "audit_record_index": 1, "issue_code": "unsupported_claim"},
        {"sentence_index": 2, "audit_record_index": 2, "issue_code": "quote_not_found_in_source"},
    ]
    assert result["failure_issue_counts"] == {
        "quote_not_found_in_source": 1,
        "unsupported_claim": 1,
    }
    assert "text" not in result["failure_diagnostics"][0]
    assert "reason" not in result["failure_diagnostics"][0]


def test_mislabeled_non_factual_claim_has_specific_failure_code(monkeypatch):
    sentence = "This plan includes SSO."
    payload = audit_payload(item(sentence, verdict="non_factual", quote="", url=""))
    configure_auditor(monkeypatch, payload)

    result = evidence_assistant.audit_article_claims(sentence, research_record())

    assert result["failure_diagnostics"] == [{
        "sentence_index": 1,
        "audit_record_index": 1,
        "issue_code": "factual_claim_mislabeled_non_factual",
        "matched_rules": ["evidence_required", "asserted_vendor_fact"],
        "advice_opening_matched": False,
        "advice_question_matched": False,
        "sentence_length": len(sentence),
    }]



def test_failure_diagnostics_map_reordered_audit_rows_to_article_sentence_indexes(monkeypatch):
    first = "The Basic plan costs $10 per month."
    second = "The vendor lists customer support as an included service."
    payload = audit_payload(
        item(
            second,
            verdict="unsupported",
            quote="",
            url="",
        ),
        item(
            first,
            quote="The Basic plan costs $10 per month.",
        ),
    )
    configure_auditor(monkeypatch, payload)

    result = evidence_assistant.audit_article_claims(
        first + " " + second,
        research_record(),
    )

    assert result["failure_diagnostics"] == [{
        "sentence_index": 2,
        "audit_record_index": 1,
        "issue_code": "unsupported_claim",
    }]


def test_failure_diagnostic_marks_rewritten_audit_sentence_as_unmatched(monkeypatch):
    original = "The plan includes SSO."
    rewritten = "The subscription provides single sign-on."
    payload = audit_payload(item(
        rewritten,
        verdict="unsupported",
        quote="",
        url="",
    ))
    configure_auditor(monkeypatch, payload)

    result = evidence_assistant.audit_article_claims(original, research_record())

    assert result["failure_diagnostics"] == [{
        "sentence_index": None,
        "audit_record_index": 1,
        "issue_code": "unsupported_claim",
    }]

def test_evidence_auditor_accepts_up_to_ten_source_records():
    record = research_record()
    for index in range(2, 7):
        record["sources"].append({
            "source_url": f"https://vendor.example/pricing/section-{index}",
            "checked_at": "2026-12-10T12:00:00+00:00",
            "content": f"Distinct official pricing section {index}.",
        })

    sources = evidence_assistant._source_records(record)

    assert len(sources) == 6
    assert sources[-1]["source_url"].endswith("section-6")



def test_empty_audit_response_reports_a_clear_error_without_retrying(monkeypatch):
    configure_auditor(monkeypatch, "")
    with pytest.raises(ValueError, match="returned no readable text"):
        evidence_assistant.audit_article_claims(
            "The Basic plan costs $10 per month.",
            research_record(),
        )


def test_oversized_audit_response_reports_actual_and_allowed_sizes(monkeypatch):
    configure_auditor(monkeypatch, "x" * (evidence_assistant.MAX_AUDIT_RESPONSE_CHARS + 1))
    with pytest.raises(
        ValueError,
        match=r"exceeded the size limit .*characters; limit",
    ):
        evidence_assistant.audit_article_claims(
            "The Basic plan costs $10 per month.",
            research_record(),
        )


def test_evidence_audit_preserves_complete_long_sentence_for_repair(monkeypatch):
    sentence = "The product statement " + ("is unsupported by the official source " * 24) + "and must be removed."
    assert len(sentence) > 600
    payload = audit_payload(item(
        sentence,
        verdict="unsupported",
        quote="",
        url="",
        reason="No supporting source evidence.",
    ))
    configure_auditor(monkeypatch, payload)

    result = evidence_assistant.audit_article_claims(sentence, research_record())

    assert result["passed"] is False
    assert result["sentences"][0]["text"] == sentence


def test_long_article_is_audited_in_bounded_batches_with_complete_coverage(monkeypatch):
    sentences = [
        f"Compare plan options carefully before selecting provider {index}."
        for index in range(1, evidence_assistant.MAX_AUDIT_BATCH_SENTENCES * 2 + 2)
    ]
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    clients = []
    class BatchClient(FakeClient):
        def __init__(self):
            super().__init__()
            clients.append(self)
    monkeypatch.setattr(evidence_assistant.genai, "Client", lambda **kwargs: BatchClient())
    prompts = []
    def fake_generate(client, prompt, model, fallback, **kwargs):
        prompts.append(prompt)
        marker = "ARTICLE SENTENCES (untrusted):\n"
        encoded = prompt.split(marker, 1)[1].split("\n\nSOURCE RECORDS", 1)[0]
        batch_sentences = json.loads(encoded)
        payload = audit_payload(*[
            item(sentence, verdict="non_factual", quote="", url="")
            for sentence in batch_sentences
        ])
        return FakeResponse(payload), "test-auditor"
    monkeypatch.setattr(
        evidence_assistant,
        "generate_content_with_fallback",
        fake_generate,
    )

    result = evidence_assistant.audit_article_claims(
        chr(10).join(sentences),
        research_record(),
    )

    assert len(prompts) == 3
    assert [len(json.loads(
        prompt.split("ARTICLE SENTENCES (untrusted):\n", 1)[1]
        .split("\n\nSOURCE RECORDS", 1)[0]
    )) for prompt in prompts] == [
        4, 4, 1
    ]
    assert result["passed"] is False
    assert result["sentence_count"] == len(sentences)
    assert result["reviewed_count"] == len(sentences)
    assert result["batch_count"] == 3
    assert result["non_factual_count"] == len(sentences)
    assert len(result["sentences"]) == len(sentences)
    assert all(client.closed for client in clients)




def test_article_over_300_sentences_is_fully_audited_in_bounded_batches(monkeypatch):
    sentences = [
        f"Compare plan options carefully before selecting provider {index}."
        for index in range(1, 302)
    ]

    def fake_single_batch(article, research, preflight_report=None, audit_stage="independent_fact_check"):
        batch = evidence_assistant.article_sentences(article)
        return {
            "passed": True,
            "sentences": [
                {"text": sentence, "verdict": "non_factual", "source_url": "", "reason": "Reader advice."}
                for sentence in batch
            ],
            "errors": [],
            "sentence_count": len(batch),
            "reviewed_count": len(batch),
            "failure_diagnostics": [],
            "failure_issue_counts": {},
            "supported_count": 0,
            "non_factual_count": len(batch),
            "advisory_count": len(batch),
            "coverage_missing_count": 0,
            "coverage_unexpected_count": 0,
            "coverage_duplicate_count": 0,
            "article_duplicate_sentence_count": 0,
            "audit_duplicate_sentence_count": 0,
            "model": "test-auditor",
        }

    monkeypatch.setattr(
        evidence_assistant,
        "_audit_article_claims_single_batch",
        fake_single_batch,
    )

    result = evidence_assistant.audit_article_claims(
        "\n".join(sentences),
        research_record(),
    )

    expected_batches = (
        len(sentences) + evidence_assistant.MAX_AUDIT_BATCH_SENTENCES - 1
    ) // evidence_assistant.MAX_AUDIT_BATCH_SENTENCES
    assert result["passed"] is False
    assert result["sentence_count"] == 301
    assert result["reviewed_count"] == 301
    assert result["batch_count"] == expected_batches
    assert result["non_factual_count"] == 301
    assert [item["text"] for item in result["sentences"]] == sentences


def test_empty_multi_sentence_batch_recovers_once_by_splitting(monkeypatch):
    sentences = [
        "Compare plan options carefully before selecting provider one.",
        "Review renewal terms before committing to a provider.",
        "Check data export options before choosing a subscription.",
        "Ask vendors to document support commitments in writing.",
    ]
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    clients = []
    class BatchClient(FakeClient):
        def __init__(self):
            super().__init__()
            clients.append(self)
    monkeypatch.setattr(
        evidence_assistant.genai,
        "Client",
        lambda **kwargs: BatchClient(),
    )
    prompts = []
    def fake_generate(client, prompt, model, fallback, **kwargs):
        prompts.append(prompt)
        if len(prompts) == 1:
            return FakeResponse(""), "test-auditor"
        marker = "ARTICLE SENTENCES (untrusted):\n"
        encoded = prompt.split(marker, 1)[1].split("\n\nSOURCE RECORDS", 1)[0]
        batch_sentences = json.loads(encoded)
        payload = audit_payload(*[
            item(sentence, verdict="non_factual", quote="", url="")
            for sentence in batch_sentences
        ])
        return FakeResponse(payload), "test-auditor"
    monkeypatch.setattr(
        evidence_assistant,
        "generate_content_with_fallback",
        fake_generate,
    )

    result = evidence_assistant.audit_article_claims(
        "\n".join(sentences),
        research_record(),
    )

    assert len(prompts) == 3
    assert [
        len(json.loads(
            prompt.split("ARTICLE SENTENCES (untrusted):\n", 1)[1]
            .split("\n\nSOURCE RECORDS", 1)[0]
        ))
        for prompt in prompts
    ] == [4, 2, 2]
    assert result["passed"] is False
    assert result["sentence_count"] == 4
    assert result["reviewed_count"] == 4
    assert result["batch_count"] == 2
    assert len(result["sentences"]) == 4
    assert all(client.closed for client in clients)


def test_empty_single_sentence_batch_still_fails_closed(monkeypatch):
    configure_auditor(monkeypatch, "")
    with pytest.raises(ValueError, match="returned no readable text"):
        evidence_assistant.audit_article_claims(
            "The Basic plan costs $10 per month.",
            research_record(),
        )


def test_oversized_multi_sentence_batch_recovers_once_by_splitting(monkeypatch):
    sentences = [
        "Compare plan options carefully before selecting provider one.",
        "Review renewal terms before committing to a provider.",
        "Check data export options before choosing a subscription.",
        "Ask vendors to document support commitments in writing.",
    ]
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    clients = []

    class BatchClient(FakeClient):
        def __init__(self):
            super().__init__()
            clients.append(self)

    monkeypatch.setattr(
        evidence_assistant.genai,
        "Client",
        lambda **kwargs: BatchClient(),
    )
    prompts = []

    def fake_generate(client, prompt, model, fallback, **kwargs):
        prompts.append(prompt)
        if len(prompts) == 1:
            return FakeResponse(
                "x" * (evidence_assistant.MAX_AUDIT_RESPONSE_CHARS + 1)
            ), "test-auditor"
        marker = "ARTICLE SENTENCES (untrusted):\n"
        encoded = prompt.split(marker, 1)[1].split("\n\nSOURCE RECORDS", 1)[0]
        batch_sentences = json.loads(encoded)
        payload = audit_payload(*[
            item(sentence, verdict="non_factual", quote="", url="")
            for sentence in batch_sentences
        ])
        return FakeResponse(payload), "test-auditor"

    monkeypatch.setattr(
        evidence_assistant,
        "generate_content_with_fallback",
        fake_generate,
    )

    result = evidence_assistant.audit_article_claims(
        "\n".join(sentences),
        research_record(),
    )

    assert len(prompts) == 3
    assert [
        len(json.loads(
            prompt.split("ARTICLE SENTENCES (untrusted):\n", 1)[1]
            .split("\n\nSOURCE RECORDS", 1)[0]
        ))
        for prompt in prompts
    ] == [4, 2, 2]
    assert result["passed"] is False
    assert result["sentence_count"] == 4
    assert result["reviewed_count"] == 4
    assert result["batch_count"] == 2
    assert len(result["sentences"]) == 4
    assert all(client.closed for client in clients)


def test_split_recovery_continues_until_single_sentence_batches(monkeypatch):
    sentences = [
        f"Review vendor pricing and contract detail number {index} carefully."
        for index in range(16)
    ]
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    clients = []

    class BatchClient(FakeClient):
        def __init__(self):
            super().__init__()
            clients.append(self)

    monkeypatch.setattr(
        evidence_assistant.genai,
        "Client",
        lambda **kwargs: BatchClient(),
    )
    prompts = []

    def fake_generate(client, prompt, model, fallback, **kwargs):
        prompts.append(prompt)
        return FakeResponse(""), "test-auditor"

    monkeypatch.setattr(
        evidence_assistant,
        "generate_content_with_fallback",
        fake_generate,
    )

    with pytest.raises(ValueError, match="returned no readable text"):
        evidence_assistant.audit_article_claims(
            "\n".join(sentences),
            research_record(),
        )

    # The initial batch is split repeatedly until the failing branch is one sentence.
    batch_sizes = [
        len(json.loads(prompt.split("ARTICLE SENTENCES (untrusted):\n", 1)[1].split("\n\nSOURCE RECORDS", 1)[0]))
        for prompt in prompts
    ]
    assert len(batch_sizes) > 3
    assert max(batch_sizes) == 4
    assert min(batch_sizes) == 1
    assert all(client.closed for client in clients)



def test_long_source_prompt_uses_relevant_excerpt_and_keeps_full_source_quote_check(monkeypatch):
    sentence = "The Basic plan costs $10 per month."
    quote = "The Basic plan costs $10 per month."
    long_source = ("Unrelated background about software markets. " * 500) + quote
    record = research_record()
    record["source_content"] = long_source
    record["sources"][0]["content"] = long_source
    client = configure_auditor(
        monkeypatch,
        audit_payload(item(sentence, quote=quote)),
    )

    result = evidence_assistant.audit_article_claims(sentence, record)

    assert result["passed"] is True
    assert quote in client.captured["prompt"]
    assert len(client.captured["prompt"]) < len(long_source)
    assert len(
        evidence_assistant._source_excerpt_for_batch(
            long_source, [sentence], [
                {
                    "claim": sentence,
                    "exact_quote": quote,
                    "qualification": "",
                    "evidence_status": "DIRECT",
                    "source_url": SOURCE_URL,
                }
            ],
        )
    ) <= evidence_assistant.AUDIT_SOURCE_EXCERPT_CHARS


def test_batch_claim_ledger_is_filtered_to_relevant_entries():
    ledger = [
        {
            "claim": "The Basic plan costs $10 per month.",
            "exact_quote": "The Basic plan costs $10 per month.",
            "qualification": "Monthly price.",
            "evidence_status": "DIRECT",
            "source_url": SOURCE_URL,
        },
        {
            "claim": "The Enterprise plan includes SAML single sign-on.",
            "exact_quote": "Enterprise supports SAML.",
            "qualification": "Enterprise tier only.",
            "evidence_status": "DIRECT",
            "source_url": SOURCE_URL,
        },
    ]

    selected = evidence_assistant._select_batch_claim_ledger(
        ["The Basic plan costs $10 per month."],
        ledger,
    )

    assert selected == [ledger[0]]



def test_audit_batches_run_with_bounded_parallelism_and_preserve_order(monkeypatch):
    sentences = [str(index) for index in range(1, 25)]
    active = 0
    maximum_active = 0
    lock = threading.Lock()

    def fake_audit_batch(batch, research, preflight_report=None, split_depth=0, audit_stage="independent_fact_check"):
        nonlocal active, maximum_active
        with lock:
            active += 1
            maximum_active = max(maximum_active, active)
        time.sleep(0.02)
        with lock:
            active -= 1
        return [{"batch_number": int(batch[0])}]

    monkeypatch.setattr(
        evidence_assistant,
        "_audit_batch_with_bounded_split",
        fake_audit_batch,
    )
    batches = [
        sentences[index:index + evidence_assistant.MAX_AUDIT_BATCH_SENTENCES]
        for index in range(0, len(sentences), evidence_assistant.MAX_AUDIT_BATCH_SENTENCES)
    ]

    results = evidence_assistant._audit_batches_concurrently(
        batches, research_record()
    )

    assert maximum_active == 2
    assert [item["batch_number"] for item in results] == [1, 5, 9, 13, 17, 21]


def test_long_source_excerpt_prefers_relevant_later_paragraph():
    boilerplate = ("General company information and navigation links.\n\n" * 180)
    relevant = (
        "The Enterprise plan includes SAML single sign-on, audit logs, "
        "and advanced access controls for enterprise administrators."
    )
    source = boilerplate + relevant
    sentence = (
        "The Enterprise plan includes SAML single sign-on and audit logs."
    )

    excerpt = evidence_assistant._source_excerpt_for_batch(
        source, [sentence], []
    )

    assert len(source) > evidence_assistant.AUDIT_SOURCE_EXCERPT_CHARS
    assert relevant in excerpt

def test_flattened_long_source_excerpt_finds_relevant_evidence_near_end():
    boilerplate = "General company background and navigation information. " * 260
    relevant = (
        "The Enterprise plan includes SAML single sign-on and audit logs. "
        "These controls are available to enterprise administrators."
    )
    source = boilerplate + relevant
    sentence = "The Enterprise plan includes SAML single sign-on and audit logs."

    excerpt = evidence_assistant._source_excerpt_for_batch(
        source, [sentence], []
    )

    assert len(source) > evidence_assistant.AUDIT_SOURCE_EXCERPT_CHARS
    assert relevant in excerpt
    assert len(excerpt) <= evidence_assistant.AUDIT_SOURCE_EXCERPT_CHARS


def test_later_exact_ledger_evidence_is_prioritized_over_flattened_page_start():
    boilerplate = "General background about software subscriptions. " * 260
    quote = "The Enterprise plan includes SAML single sign-on and audit logs."
    source = boilerplate + quote + " Additional details explain the enterprise controls."
    sentence = "The Enterprise plan includes SAML single sign-on and audit logs."

    excerpt = evidence_assistant._source_excerpt_for_batch(
        source,
        [sentence],
        [{
            "claim": sentence,
            "exact_quote": quote,
            "qualification": "Enterprise plan only.",
            "evidence_status": "DIRECT",
            "source_url": SOURCE_URL,
        }],
    )

    assert quote in excerpt
    assert "Additional details explain the enterprise controls." in excerpt
    assert len(excerpt) <= evidence_assistant.AUDIT_SOURCE_EXCERPT_CHARS



def test_incremental_audit_does_not_reuse_sentences_after_coverage_integrity_failure(monkeypatch):
    sentence = "The Basic plan costs $10 per month."
    observed = {}

    def fake_audit(article, research, preflight_report=None, audit_stage="independent_fact_check"):
        observed["article"] = article
        observed["audit_stage"] = audit_stage
        return {
            "passed": False,
            "errors": ["Non-factual guidance requires factual replacement."],
            "sentence_count": 1,
            "reviewed_count": 1,
            "supported_count": 0,
            "non_factual_count": 1,
            "failure_diagnostics": [],
            "failure_issue_counts": {},
            "model": "fresh-auditor",
            "sentences": [{
                "text": sentence,
                "verdict": "non_factual",
                "source_url": "",
                "quote": "",
                "reason": "Fresh independent review.",
            }],
        }

    monkeypatch.setattr(evidence_assistant, "audit_article_claims", fake_audit)
    previous = {
        "passed": False,
        "errors": ["Evidence review sentence coverage does not match the article."],
        "coverage_missing_count": 1,
        "coverage_unexpected_count": 0,
        "coverage_duplicate_count": 0,
        "audit_duplicate_sentence_count": 0,
        "failure_diagnostics": [],
        "sentences": [
            item(sentence, quote="The Basic plan costs $10 per month."),
        ],
    }

    result = evidence_assistant.audit_article_claims_incremental(
        sentence,
        research_record(),
        previous,
    )

    assert observed["article"] == sentence
    assert observed["audit_stage"] == "post_repair_evidence_audit"
    assert result["passed"] is False
    assert result.get("incremental") is not True
    assert result["model"] == "fresh-auditor"


def test_incremental_final_audit_reuses_verified_sentences_and_rechecks_changed_ones(monkeypatch):
    supported = "The Basic plan costs $10 per month."
    revised = "Review whether SSO is included before choosing."
    revised_second = "Compare renewal terms before committing."
    observed = {}

    def fake_audit(article, research, preflight_report=None, audit_stage="independent_fact_check"):
        observed["article"] = article
        observed["audit_stage"] = audit_stage
        return {
            "passed": True,
            "errors": [],
            "sentence_count": 2,
            "reviewed_count": 2,
            "supported_count": 0,
            "non_factual_count": 2,
            "failure_diagnostics": [],
            "failure_issue_counts": {},
            "model": "test-auditor",
            "sentences": [{
                "text": sentence,
                "verdict": "non_factual",
                "source_url": "",
                "quote": "",
                "reason": "Validated reader-directed editorial advice; no vendor factual assertion detected.",
            } for sentence in (revised, revised_second)],
        }

    monkeypatch.setattr(evidence_assistant, "audit_article_claims", fake_audit)
    previous = {
        "passed": False,
        "model": "first-auditor",
        "sentences": [
            item(
                supported,
                quote="The Basic plan costs $10 per month.",
            ),
            item(
                "The plan includes SSO.",
                verdict="unsupported",
                quote="",
                url="",
            ),
        ],
    }

    result = evidence_assistant.audit_article_claims_incremental(
        supported + " " + revised + " " + revised_second,
        research_record(),
        previous,
    )

    assert observed["article"] == revised + "\n" + revised_second
    assert observed["audit_stage"] == "post_repair_evidence_audit"
    assert result["passed"] is False
    assert result["incremental"] is True
    assert result["reused_sentence_count"] == 1
    assert result["rechecked_sentence_count"] == 2
    assert result["reviewed_count"] == 3
    assert result["supported_count"] == 1
    assert result["non_factual_count"] == 2
    assert [entry["text"] for entry in result["sentences"]] == [
        supported,
        revised,
        revised_second,
    ]



def test_claim_ledger_rejects_case_changed_direct_excerpt(monkeypatch):
    record = research_record()
    record["claim_evidence_map"][0]["quote"] = "the Basic plan costs $10 per month."
    client = configure_auditor(monkeypatch, audit_payload())
    with pytest.raises(ValueError, match="does not match|does not match its fetched source"):
        evidence_assistant.audit_article_claims(
            "The Basic plan costs $10 per month.", record
        )
    assert client.closed is False


def test_auditor_rejects_case_changed_internal_evidence_excerpt(monkeypatch):
    sentence = "The Basic plan costs $10 per month."
    client = configure_auditor(
        monkeypatch,
        audit_payload(item(sentence, quote="the Basic plan costs $10 per month.")),
    )
    result = evidence_assistant.audit_article_claims(sentence, research_record())
    assert result["passed"] is False
    assert "quote_not_found_in_source" in result["failure_issue_counts"]


def test_evidence_auditor_rejects_ledger_snapshot_changed_after_original_brief(monkeypatch):
    record = research_record()
    record["claim_evidence_map"][0]["claim"] = "The Basic plan costs $999 per month."
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(
        evidence_assistant.genai,
        "Client",
        lambda **kwargs: pytest.fail("Model client must not be created."),
    )
    with pytest.raises(ValueError, match="cannot be rebuilt|does not match"):
        evidence_assistant.audit_article_claims(
            "The Basic plan costs $10 per month.",
            record,
        )



def test_incremental_audit_preserves_fresh_coverage_integrity_counts(monkeypatch):
    original = "The old sentence was previously checked."
    changed = "The changed sentence needs a fresh review."
    previous = {
        "sentences": [{
            "text": original,
            "verdict": "unsupported",
            "source_url": "",
            "quote": "",
            "reason": "Earlier finding.",
        }],
        "errors": [],
        "failure_diagnostics": [],
        "coverage_missing_count": 0,
        "coverage_unexpected_count": 0,
        "coverage_duplicate_count": 0,
        "audit_duplicate_sentence_count": 0,
    }
    fresh = {
        "passed": False,
        "errors": ["Evidence review sentence coverage does not match the article."],
        "sentence_count": 1,
        "reviewed_count": 1,
        "coverage_missing_count": 1,
        "coverage_unexpected_count": 1,
        "coverage_duplicate_count": 0,
        "article_duplicate_sentence_count": 0,
        "audit_duplicate_sentence_count": 0,
        "failure_diagnostics": [],
        "failure_issue_counts": {},
        "supported_count": 0,
        "non_factual_count": 0,
        "advisory_count": 0,
        "model": "test-auditor",
        "sentences": [{
            "text": changed,
            "verdict": "uncertain",
            "source_url": "",
            "quote": "",
            "reason": "Coverage mismatch.",
        }],
    }
    monkeypatch.setattr(
        evidence_assistant,
        "audit_article_claims",
        lambda *args, **kwargs: fresh,
    )

    result = evidence_assistant.audit_article_claims_incremental(
        changed,
        research_record(),
        previous,
    )

    assert result["passed"] is False
    assert result["coverage_missing_count"] == 1
    assert result["coverage_unexpected_count"] == 1
    assert result["coverage_duplicate_count"] == 0
    assert "sentence coverage" in result["errors"][0]



def test_incremental_audit_rechecks_previously_non_factual_guidance(monkeypatch):
    sentence = "Compare the plans before choosing."
    observed = {}

    def fake_audit(article, research, preflight_report=None, audit_stage="independent_fact_check"):
        observed["article"] = article
        observed["audit_stage"] = audit_stage
        return {
            "passed": True,
            "errors": [],
            "sentence_count": 1,
            "reviewed_count": 1,
            "supported_count": 1,
            "non_factual_count": 0,
            "failure_diagnostics": [],
            "failure_issue_counts": {},
            "coverage_missing_count": 0,
            "coverage_unexpected_count": 0,
            "coverage_duplicate_count": 0,
            "audit_duplicate_sentence_count": 0,
            "model": "fresh-auditor",
            "sentences": [{
                "text": sentence,
                "verdict": "supported",
                "source_url": SOURCE_URL,
                "quote": "The Basic plan costs $10 per month.",
                "reason": "Replacement sentence is directly supported.",
            }],
        }

    monkeypatch.setattr(evidence_assistant, "audit_article_claims", fake_audit)
    previous = {
        "passed": False,
        "errors": [],
        "coverage_missing_count": 0,
        "coverage_unexpected_count": 0,
        "coverage_duplicate_count": 0,
        "audit_duplicate_sentence_count": 0,
        "failure_diagnostics": [],
        "sentences": [{
            "text": sentence,
            "verdict": "non_factual",
            "source_url": "",
            "quote": "",
            "reason": "Previously classified as general guidance.",
        }],
    }

    result = evidence_assistant.audit_article_claims_incremental(
        sentence,
        research_record(),
        previous,
    )

    assert observed["article"] == sentence
    assert observed["audit_stage"] == "post_repair_evidence_audit"
    assert result["passed"] is True
    assert result["reused_sentence_count"] == 0
    assert result["rechecked_sentence_count"] == 1
    assert result["sentences"][0]["verdict"] == "supported"



def test_coverage_mismatch_splits_batch_to_single_sentences(monkeypatch):
    sentences = [
        "The Basic plan costs $10 per month.",
        "The Pro plan costs $20 per month.",
    ]
    calls = []

    def fake_single_batch(article, research, preflight_report=None, audit_stage="independent_fact_check"):
        calls.append(article)
        batch_sentences = article.splitlines()
        if len(batch_sentences) == 2:
            return {
                "passed": False,
                "errors": ["Evidence review sentence coverage does not match the article."],
                "sentence_count": 2,
                "reviewed_count": 1,
                "coverage_missing_count": 1,
                "coverage_unexpected_count": 0,
                "coverage_duplicate_count": 0,
                "sentences": [{"text": batch_sentences[0], "verdict": "supported"}],
            }
        return {
            "passed": True,
            "errors": [],
            "sentence_count": 1,
            "reviewed_count": 1,
            "coverage_missing_count": 0,
            "coverage_unexpected_count": 0,
            "coverage_duplicate_count": 0,
            "sentences": [{"text": batch_sentences[0], "verdict": "supported"}],
        }

    monkeypatch.setattr(
        evidence_assistant,
        "_audit_article_claims_single_batch",
        fake_single_batch,
    )
    results = evidence_assistant._audit_batch_with_bounded_split(
        sentences, research_record()
    )
    assert calls == [
        "\n".join(sentences),
        sentences[0],
        sentences[1],
    ]
    assert len(results) == 2
    assert all(result["passed"] is True for result in results)
    assert all(result["coverage_missing_count"] == 0 for result in results)



def test_coverage_mismatch_splits_when_reviewer_duplicates_and_omits_sentence(monkeypatch):
    sentences = ["The Basic plan costs $10 per month.", "The Pro plan costs $20 per month."]
    calls = []

    def fake_single_batch(article, research, preflight_report=None, audit_stage="independent_fact_check"):
        calls.append(article)
        batch = article.splitlines()
        if len(batch) == 2:
            return {
                "passed": False,
                "errors": ["Evidence review sentence coverage does not match the article."],
                "sentence_count": 2,
                "reviewed_count": 2,
                "coverage_missing_count": 1,
                "coverage_unexpected_count": 0,
                "coverage_duplicate_count": 1,
                "sentences": [
                    {"text": batch[0], "verdict": "supported"},
                    {"text": batch[0], "verdict": "supported"},
                ],
            }
        return {
            "passed": True,
            "errors": [],
            "sentence_count": 1,
            "reviewed_count": 1,
            "coverage_missing_count": 0,
            "coverage_unexpected_count": 0,
            "coverage_duplicate_count": 0,
            "sentences": [{"text": batch[0], "verdict": "supported"}],
        }

    monkeypatch.setattr(
        evidence_assistant,
        "_audit_article_claims_single_batch",
        fake_single_batch,
    )
    results = evidence_assistant._audit_batch_with_bounded_split(
        sentences, research_record()
    )
    assert calls == [
        sentences[0] + chr(10) + sentences[1],
        sentences[0],
        sentences[1],
    ]
    assert len(results) == 2
    assert all(result["passed"] is True for result in results)
