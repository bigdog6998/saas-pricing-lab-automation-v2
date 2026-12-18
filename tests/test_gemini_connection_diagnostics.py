from types import SimpleNamespace

import pytest

from src import gemini_connection_test as connection_test
from src.gemini_connection_test import (
    EXPECTED_CONFIRMATION,
    MAX_CONNECTION_TEST_OUTPUT_TOKENS,
    MAX_RESPONSE_PREVIEW,
    _response_diagnostics,
    _safe_preview,
)


def test_connection_request_has_reasoning_headroom():
    assert MAX_CONNECTION_TEST_OUTPUT_TOKENS == 256


def test_main_uses_configured_output_token_limit(monkeypatch):
    observed = {}

    class FakeModels:
        def generate_content(self, **kwargs):
            observed.update(kwargs)
            return SimpleNamespace(
                text=EXPECTED_CONFIRMATION,
                candidates=[],
                prompt_feedback=None,
            )

    class FakeClient:
        def __init__(self, api_key, **kwargs):
            observed["api_key"] = api_key
            self.models = FakeModels()

        def close(self):
            observed["closed"] = True

    monkeypatch.setenv("GEMINI_API_KEY", "test-api-key")
    monkeypatch.setenv("GEMINI_MODEL", "test-model")
    monkeypatch.setattr(connection_test.genai, "Client", FakeClient)
    monkeypatch.setattr(connection_test, "reserve_gemini_request", lambda model, prompt: None)
    monkeypatch.setattr(connection_test, "run_with_retry", lambda operation: operation())

    connection_test.main()

    assert observed["api_key"] == "test-api-key"
    assert observed["model"] == "test-model"
    assert observed["config"].max_output_tokens == MAX_CONNECTION_TEST_OUTPUT_TOKENS
    assert observed["closed"] is True


def test_exact_expected_confirmation_is_recognized():
    response = SimpleNamespace(text=EXPECTED_CONFIRMATION, candidates=[])
    details = _response_diagnostics(response)
    assert details["response_empty"] is False
    assert details["response_preview"] == EXPECTED_CONFIRMATION


def test_unexpected_response_is_reported_without_changing_confirmation():
    response = SimpleNamespace(
        text="The API is reachable, but I used different wording.",
        candidates=[SimpleNamespace(finish_reason="STOP")],
        prompt_feedback=None,
    )
    details = _response_diagnostics(response)
    assert details["response_preview"] == response.text
    assert details["finish_reasons"] == ["STOP"]
    assert response.text != EXPECTED_CONFIRMATION


def test_empty_response_is_identified():
    response = SimpleNamespace(text="", candidates=[], prompt_feedback=None)
    details = _response_diagnostics(response)
    assert details["response_empty"] is True
    assert details["response_preview"] == ""
    assert details["candidate_count"] == 0


def test_blocked_response_includes_finish_and_prompt_block_reason():
    response = SimpleNamespace(
        text=None,
        candidates=[SimpleNamespace(finish_reason="SAFETY")],
        prompt_feedback=SimpleNamespace(block_reason="SAFETY"),
    )
    details = _response_diagnostics(response)
    assert details["response_empty"] is True
    assert details["finish_reasons"] == ["SAFETY"]
    assert details["prompt_block_reason"] == "SAFETY"


def test_preview_redacts_api_key_and_removes_control_characters():
    preview = _safe_preview("answer\nsecret-key\x00done", api_key="secret-key")
    assert preview == "answer [REDACTED] done"
    assert "\x00" not in preview


def test_preview_is_truncated_to_a_bounded_length():
    preview = _safe_preview("x" * (MAX_RESPONSE_PREVIEW + 100))
    assert len(preview) == MAX_RESPONSE_PREVIEW + len("... [truncated]")
    assert preview.endswith("... [truncated]")


def test_diagnostics_redact_api_key_from_response_preview():
    response = SimpleNamespace(
        text="returned secret-key by mistake",
        candidates=[],
        prompt_feedback=None,
    )
    details = _response_diagnostics(response, api_key="secret-key")
    assert "secret-key" not in details["response_preview"]
    assert "[REDACTED]" in details["response_preview"]
