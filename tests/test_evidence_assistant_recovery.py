import json

import pytest

from src import evidence_assistant


def _record():
    url = "https://vendor.example/pricing"
    content = "Official pricing information."
    return {
        "source_url": url,
        "checked_at": "2026-12-10T12:00:00+00:00",
        "source_content": content,
        "research": (
            "## Claim-Level Evidence Map\\n"
            "Claim: Official pricing information is available.\\n"
            f"Source URL: {url}\\n"
            f"Exact quotation: {content}\\n"
            "Qualification: Reference evidence only.\\n"
            "Evidence status: DIRECT\\n"
        ),
        "claim_evidence_map": [{
            "claim": "Official pricing information is available.",
            "source_url": url,
            "quote": content,
            "qualification": "Reference evidence only.",
            "evidence_status": "DIRECT",
        }],
        "sources": [{
            "source_url": url,
            "checked_at": "2026-12-10T12:00:00+00:00",
            "content": content,
        }],
    }


def _payload(sentences):
    return json.dumps({"sentences": [
        {
            "text": sentence,
            "verdict": "non_factual",
            "source_url": "",
            "quote": "",
            "reason": "Reader-directed guidance.",
        }
        for sentence in sentences
    ]})


class _Response:
    def __init__(self, text):
        self.text = text


class _Client:
    def close(self):
        pass


def test_malformed_json_batch_recovers_by_bounded_split(monkeypatch):
    sentences = [
        "Compare plan options before selecting a provider.",
        "Review renewal terms before committing to a subscription.",
        "Check data export options before choosing a service.",
        "Ask vendors to document support commitments in writing.",
    ]
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(
        evidence_assistant.genai, "Client", lambda **kwargs: _Client()
    )
    request_sizes = []

    def fake_generate(client, prompt, model, fallback, **kwargs):
        marker = "ARTICLE SENTENCES (untrusted):\n"
        encoded = prompt.split(marker, 1)[1].split(
            "\n\nSOURCE RECORDS", 1
        )[0]
        batch = json.loads(encoded)
        request_sizes.append(len(batch))
        if len(batch) == 4:
            # Simulate Gemini truncating a JSON string before closing it.
            return _Response('{"sentences":[{"text":"unfinished'), "test-auditor"
        return _Response(_payload(batch)), "test-auditor"

    monkeypatch.setattr(
        evidence_assistant, "generate_content_with_fallback", fake_generate
    )

    result = evidence_assistant.audit_article_claims(
        "\n".join(sentences), _record()
    )

    assert request_sizes == [4, 2, 2]
    assert result["passed"] is True
    assert result["sentence_count"] == 4
    assert result["reviewed_count"] == 4
    assert result["batch_count"] == 2
    assert len(result["sentences"]) == 4


def test_malformed_json_recovery_has_a_hard_split_depth_limit(monkeypatch):
    sentences = [
        "Compare plans before choosing a provider.",
        "Review renewal terms before signing an agreement.",
        "Check export options before selecting a service.",
        "Ask for support terms in writing before purchase.",
    ]
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(
        evidence_assistant.genai, "Client", lambda **kwargs: _Client()
    )
    request_sizes = []

    def fake_generate(client, prompt, model, fallback, **kwargs):
        marker = "ARTICLE SENTENCES (untrusted):\n"
        encoded = prompt.split(marker, 1)[1].split(
            "\n\nSOURCE RECORDS", 1
        )[0]
        batch = json.loads(encoded)
        request_sizes.append(len(batch))
        return _Response('{"sentences":[{"text":"truncated'), "test-auditor"

    monkeypatch.setattr(
        evidence_assistant, "generate_content_with_fallback", fake_generate
    )

    with pytest.raises(ValueError, match="malformed JSON"):
        evidence_assistant.audit_article_claims(
            "\n".join(sentences), _record()
        )

    # The root batch is split once; the first child is split once more.
    assert request_sizes == [4, 2, 1]
    assert len(request_sizes) <= 1 + 2 * evidence_assistant.MAX_AUDIT_SPLIT_DEPTH



def test_audit_batch_has_no_total_request_or_wall_clock_budget(monkeypatch):
    calls = []

    def fake_audit(article, research_record, preflight_report=None, audit_stage="independent_fact_check"):
        calls.append(article)
        return {"passed": True, "sentences": [article]}

    monkeypatch.setattr(
        evidence_assistant, "_audit_article_claims_single_batch", fake_audit
    )

    # Simulate a caller that has already made many requests and taken a long
    # time: neither historical count nor elapsed time is an audit stop condition.
    result = evidence_assistant._audit_batch_with_bounded_split(
        ["Compare plans before choosing a provider."], _record()
    )

    assert result[0]["passed"] is True
    assert len(calls) == 1
