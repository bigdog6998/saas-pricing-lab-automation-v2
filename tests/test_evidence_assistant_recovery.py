import json

import pytest

from src import evidence_assistant


def _record():
    return {
        "source_url": "https://vendor.example/pricing",
        "checked_at": "2026-12-10T12:00:00+00:00",
        "source_content": "Official pricing information.",
        "claim_evidence_map": [],
        "sources": [{
            "source_url": "https://vendor.example/pricing",
            "content": "Official pricing information.",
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


def test_audit_request_budget_stops_before_an_extra_model_request(monkeypatch):
    monkeypatch.setattr(
        evidence_assistant,
        "_audit_article_claims_single_batch",
        lambda *args, **kwargs: pytest.fail("Request budget must stop this call."),
    )
    budget = {
        "started_at": evidence_assistant.time.monotonic(),
        "requests": evidence_assistant.MAX_AUDIT_MODEL_REQUESTS,
    }
    with pytest.raises(ValueError, match="total Gemini request budget"):
        evidence_assistant._audit_batch_with_bounded_split(
            ["Compare plans before choosing a provider."],
            _record(),
            request_budget=budget,
        )


def test_audit_wall_clock_budget_stops_before_an_extra_model_request(monkeypatch):
    monkeypatch.setattr(
        evidence_assistant,
        "_audit_article_claims_single_batch",
        lambda *args, **kwargs: pytest.fail("Time budget must stop this call."),
    )
    budget = {
        "started_at": evidence_assistant.time.monotonic()
        - evidence_assistant.MAX_AUDIT_WALL_SECONDS - 1,
        "requests": 0,
    }
    with pytest.raises(ValueError, match="total time budget"):
        evidence_assistant._audit_batch_with_bounded_split(
            ["Compare plans before choosing a provider."],
            _record(),
            request_budget=budget,
        )
