import json
import socket

import pytest


@pytest.fixture(autouse=True)
def isolate_gemini_usage_ledger(monkeypatch, tmp_path):
    ledger = tmp_path / "gemini_usage.json"
    ledger.write_text('{"version":1,"days":{},"months":{}}', encoding="utf-8")
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(ledger))

from src.gemini_retry import gemini_http_options, run_with_retry


class FakeAPIError(Exception):
    def __init__(self, code):
        super().__init__(f"API error {code}")
        self.code = code


class FakeStatusCodeError(Exception):
    def __init__(self, status_code):
        super().__init__(f"API error {status_code}")
        self.status_code = status_code


class FakeResponse:
    def __init__(self, status_code):
        self.status_code = status_code


class FakeResponseError(Exception):
    def __init__(self, status_code):
        super().__init__(f"API error {status_code}")
        self.response = FakeResponse(status_code)


def test_retries_temporary_error_then_succeeds():
    attempts = []
    waits = []

    def operation():
        attempts.append(1)

        if len(attempts) == 1:
            raise FakeAPIError(503)

        return "success"

    result = run_with_retry(operation, sleep=waits.append)

    assert result == "success"
    assert len(attempts) == 2
    assert waits == [5]


def test_retries_status_code_error():
    attempts = []
    waits = []

    def operation():
        attempts.append(1)

        if len(attempts) == 1:
            raise FakeStatusCodeError(429)

        return "success"

    result = run_with_retry(operation, sleep=waits.append)

    assert result == "success"
    assert len(attempts) == 2
    assert waits == [5]


def test_retries_response_status_code_error():
    attempts = []
    waits = []

    def operation():
        attempts.append(1)

        if len(attempts) == 1:
            raise FakeResponseError(502)

        return "success"

    result = run_with_retry(operation, sleep=waits.append)

    assert result == "success"
    assert len(attempts) == 2
    assert waits == [5]


def test_does_not_retry_permanent_error():
    attempts = []

    def operation():
        attempts.append(1)
        raise FakeAPIError(401)

    from src.gemini_retry import GeminiAuthenticationError
    with pytest.raises(GeminiAuthenticationError):
        run_with_retry(operation, sleep=lambda delay: None)

    assert len(attempts) == 1


def test_stops_after_bounded_transient_retries():
    attempts = []
    waits = []

    def operation():
        attempts.append(1)
        if len(attempts) <= 7:
            raise FakeAPIError(503)
        return "success"

    from src.gemini_retry import GeminiRunUnavailableError
    with pytest.raises(GeminiRunUnavailableError):
        run_with_retry(operation, sleep=waits.append)

    assert len(attempts) == 5
    assert waits == [5, 10, 20, 30]


def test_retry_delay_does_not_exceed_maximum():
    attempts = []
    waits = []

    def operation():
        attempts.append(1)
        if len(attempts) <= 5:
            raise FakeAPIError(503)
        raise FakeAPIError(401)

    from src.gemini_retry import GeminiRunUnavailableError
    with pytest.raises(GeminiRunUnavailableError):
        run_with_retry(
            operation,
            max_attempts=5,
            base_delay=10,
            max_delay=15,
            sleep=waits.append,
        )

    assert len(attempts) == 5
    assert waits == [10, 15, 15, 15]


def test_attempt_count_argument_limits_retries():
    attempts = []

    def operation():
        attempts.append(1)
        if len(attempts) < 3:
            raise FakeAPIError(503)
        return "success"

    from src.gemini_retry import GeminiRunUnavailableError
    with pytest.raises(GeminiRunUnavailableError):
        run_with_retry(operation, max_attempts=1, sleep=lambda delay: None)
    assert len(attempts) == 1


@pytest.mark.parametrize("setting", [
    {"base_delay": 61},
    {"max_delay": 61},
])
def test_rejects_excessive_retry_delays(setting):
    with pytest.raises(ValueError, match="must not exceed 60 seconds"):
        run_with_retry(lambda: "success", **setting)


def test_boolean_attempt_count_is_rejected():
    with pytest.raises(ValueError, match="between 1 and 5"):
        run_with_retry(lambda: "success", max_attempts=True)


def test_retries_temporary_connection_error():
    attempts = []
    waits = []

    def operation():
        attempts.append(1)

        if len(attempts) == 1:
            raise socket.timeout("Temporary connection timeout")

        return "success"

    result = run_with_retry(operation, sleep=waits.append)

    assert result == "success"
    assert len(attempts) == 2
    assert waits == [5]


@pytest.mark.parametrize(
    "setting",
    [
        {"base_delay": -1},
        {"max_delay": -1},
        {"base_delay": float("inf")},
        {"max_delay": float("nan")},
        {"base_delay": True},
        {"max_delay": "10"},
    ],
)
def test_rejects_invalid_retry_delays(setting):
    with pytest.raises(ValueError):
        run_with_retry(lambda: "success", **setting)

@pytest.mark.parametrize("error_name", ["TimeoutException", "ConnectError"])
def test_retries_google_genai_http_transport_errors(error_name):
    httpx2 = pytest.importorskip("httpx2")
    error_class = getattr(httpx2, error_name)
    attempts = []
    waits = []

    def operation():
        attempts.append(1)

        if len(attempts) == 1:
            if error_name == "ConnectError":
                raise error_class("temporary connection failure", request=None)
            raise error_class("temporary request timeout")

        return "success"

    result = run_with_retry(operation, sleep=waits.append)

    assert result == "success"
    assert len(attempts) == 2
    assert waits == [5]



def test_retries_http_transport_base_error():
    httpx2 = pytest.importorskip("httpx2")
    attempts = []
    waits = []

    def operation():
        attempts.append(1)

        if len(attempts) == 1:
            raise httpx2.TransportError("temporary transport failure")

        return "success"

    result = run_with_retry(operation, sleep=waits.append)

    assert result == "success"
    assert len(attempts) == 2
    assert waits == [5]



def test_generation_requests_have_a_bounded_output_token_config():
    from src.gemini_retry import MAX_OUTPUT_TOKENS, generate_content_with_fallback

    class FakeModels:
        def __init__(self):
            self.configs = []

        def generate_content(self, model, contents, config=None):
            self.configs.append(config)
            return type("Response", (), {"text": "bounded response"})()

    class FakeClient:
        def __init__(self):
            self.models = FakeModels()

    client = FakeClient()
    response, model = generate_content_with_fallback(
        client, "test prompt", "primary-model", "fallback-model",
        sleep=lambda delay: None,
    )
    assert response.text == "bounded response"
    assert model == "primary-model"
    assert len(client.models.configs) == 1
    assert client.models.configs[0].max_output_tokens == 8192
    assert MAX_OUTPUT_TOKENS == 32768
    assert client.models.configs[0].thinking_config.thinking_level.value == "LOW"


def test_writer_sized_generation_config_is_allowed_within_hard_cap():
    from google.genai import types
    from src.gemini_retry import _bounded_generation_config

    config = _bounded_generation_config(
        types.GenerateContentConfig(max_output_tokens=32768),
        "gemini-4-carbon",
    )

    assert config.max_output_tokens == 32768


def test_custom_generation_config_cannot_exceed_output_token_cap():
    from google.genai import types
    from src.gemini_retry import MAX_OUTPUT_TOKENS, generate_content_with_fallback

    class FakeModels:
        def generate_content(self, model, contents, config=None):
            raise AssertionError("An over-limit config must be rejected before the API call.")

    class FakeClient:
        def __init__(self):
            self.models = FakeModels()

    with pytest.raises(ValueError, match=f"between 1 and {MAX_OUTPUT_TOKENS}"):
        generate_content_with_fallback(
            FakeClient(),
            "test prompt",
            "primary-model",
            "fallback-model",
            config=types.GenerateContentConfig(max_output_tokens=MAX_OUTPUT_TOKENS + 1),
        )


def test_primary_and_fallback_stop_after_bounded_transient_errors():
    from src.gemini_retry import generate_content_with_fallback

    class FakeModels:
        def __init__(self):
            self.models_called = []

        def generate_content(self, model, contents, config=None):
            self.models_called.append(model)
            if len(self.models_called) <= 7:
                raise FakeAPIError(503)
            return type("Response", (), {"text": "primary response"})()

    class FakeClient:
        def __init__(self):
            self.models = FakeModels()

    client = FakeClient()
    waits = []
    from src.gemini_retry import GeminiRunUnavailableError
    with pytest.raises(GeminiRunUnavailableError):
        generate_content_with_fallback(
            client, "test prompt", "primary-model", "fallback-model",
            sleep=waits.append,
        )

    assert client.models.models_called == ["primary-model"] * 5 + ["fallback-model"] * 2
    assert waits == [5, 10, 20, 30, 5]


def test_does_not_fall_back_for_permanent_primary_error():
    from src.gemini_retry import generate_content_with_fallback

    class FakeModels:
        def __init__(self):
            self.models_called = []

        def generate_content(self, model, contents, config=None):
            self.models_called.append(model)
            raise FakeAPIError(401)

    class FakeClient:
        def __init__(self):
            self.models = FakeModels()

    client = FakeClient()
    from src.gemini_retry import GeminiAuthenticationError
    with pytest.raises(GeminiAuthenticationError):
        generate_content_with_fallback(
            client,
            "test prompt",
            "primary-model",
            "fallback-model",
            sleep=lambda delay: None,
        )

    assert client.models.models_called == ["primary-model"]



def test_missing_gemini_usage_ledger_fails_closed(monkeypatch, tmp_path):
    from src.ai_controls import GeminiBudgetExceeded, reserve_gemini_request

    monkeypatch.setenv("GEMINI_USAGE_PATH", str(tmp_path / "missing.json"))
    with pytest.raises(GeminiBudgetExceeded, match="ledger is missing"):
        reserve_gemini_request("test-model", "test prompt")


def test_empty_gemini_usage_ledger_fails_closed(monkeypatch, tmp_path):
    from src.ai_controls import GeminiBudgetExceeded, reserve_gemini_request

    ledger = tmp_path / "empty.json"
    ledger.write_text("", encoding="utf-8")
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(ledger))
    with pytest.raises(GeminiBudgetExceeded, match="ledger is empty"):
        reserve_gemini_request("test-model", "test prompt")


def test_strict_stage_disables_fallback_but_keeps_transient_retries():
    from src.gemini_retry import generate_content_with_fallback

    class FakeModels:
        def __init__(self):
            self.calls = []

        def generate_content(self, model, contents, config=None):
            self.calls.append(model)
            if len(self.calls) == 1:
                raise FakeAPIError(503)
            return type("Response", (), {"text": "recovered"})()

    class FakeClient:
        def __init__(self):
            self.models = FakeModels()

    client = FakeClient()
    from src.gemini_retry import GeminiRunUnavailableError
    with pytest.raises(GeminiRunUnavailableError):
        generate_content_with_fallback(
            client, "small evidence audit prompt", "primary-model", "fallback-model",
            max_attempts=1, fallback_max_attempts=1, allow_fallback=False,
            sleep=lambda delay: None,
        )
    assert client.models.calls == ["primary-model"]

def test_retries_gateway_deadline_timeout_504():
    attempts = []
    waits = []

    def operation():
        attempts.append(1)
        if len(attempts) == 1:
            raise FakeAPIError(504)
        return "success"

    result = run_with_retry(
        operation,
        max_attempts=2,
        sleep=waits.append,
    )

    assert result == "success"
    assert len(attempts) == 2
    assert waits == [5]




@pytest.mark.parametrize("status_code", [408, 529])
def test_retries_additional_google_documented_transient_status_codes(status_code):
    attempts = []
    waits = []

    def operation():
        attempts.append(1)
        if len(attempts) == 1:
            raise FakeAPIError(status_code)
        return "success"

    assert run_with_retry(operation, sleep=waits.append) == "success"
    assert len(attempts) == 2
    assert waits == [5]


def test_shared_gemini_http_options_disable_nested_sdk_retries():
    options = gemini_http_options()

    assert options.timeout == 5 * 60 * 1000
    assert options.retry_options.attempts == 1



def test_model_appropriate_thinking_levels_are_selected():
    from src.gemini_retry import thinking_config_for_model

    assert thinking_config_for_model("gemini-3.8-flash").thinking_level.value == "LOW"
    assert thinking_config_for_model("gemini-3.5-flash-lite").thinking_level.value == "MINIMAL"


def test_custom_generation_config_receives_model_appropriate_thinking():
    from google.genai import types
    from src.gemini_retry import _bounded_generation_config

    flash_config = _bounded_generation_config(
        types.GenerateContentConfig(max_output_tokens=1200),
        "gemini-3.8-flash",
    )
    lite_config = _bounded_generation_config(
        types.GenerateContentConfig(max_output_tokens=1200),
        "gemini-3.5-flash-lite",
    )

    assert flash_config.thinking_config.thinking_level.value == "LOW"
    assert lite_config.thinking_config.thinking_level.value == "MINIMAL"


def test_explicit_thinking_configuration_is_preserved():
    from google.genai import types
    from src.gemini_retry import _bounded_generation_config

    custom = types.GenerateContentConfig(
        max_output_tokens=1200,
        thinking_config=types.ThinkingConfig(thinking_level="high"),
    )
    result = _bounded_generation_config(custom, "gemini-3.8-flash")

    assert result.thinking_config.thinking_level.value == "HIGH"



def test_dictionary_generation_config_receives_thinking_when_none():
    from src.gemini_retry import _bounded_generation_config

    result = _bounded_generation_config(
        {"max_output_tokens": 1200, "thinking_config": None},
        "gemini-3.5-flash-lite",
    )

    assert result.thinking_config.thinking_level.value == "MINIMAL"



def test_successful_generation_logs_token_usage_without_content(capsys):
    from src.gemini_retry import generate_content_with_fallback

    class FakeModels:
        def generate_content(self, model, contents, config=None):
            usage = type("Usage", (), {
                "prompt_token_count": 1200,
                "candidates_token_count": 350,
                "total_token_count": 1550,
                "cached_content_token_count": 100,
                "thoughts_token_count": 40,
            })()
            return type("Response", (), {
                "text": "PRIVATE GENERATED CONTENT",
                "usage_metadata": usage,
            })()

    class FakeClient:
        models = FakeModels()

    response, model = generate_content_with_fallback(
        FakeClient(), "PRIVATE PROMPT CONTENT", "primary-model", "fallback-model",
        sleep=lambda delay: None,
    )
    output = capsys.readouterr().out

    assert response.text == "PRIVATE GENERATED CONTENT"
    assert model == "primary-model"
    assert "[GEMINI USAGE] model=primary-model" in output
    assert "prompt_tokens=1200" in output
    assert "output_tokens=350" in output
    assert "total_tokens=1550" in output
    assert "cached_tokens=100" in output
    assert "thinking_tokens=40" in output
    assert "PRIVATE PROMPT CONTENT" not in output
    assert "PRIVATE GENERATED CONTENT" not in output


def test_successful_generation_reports_missing_usage_metadata(capsys):
    from src.gemini_retry import generate_content_with_fallback

    class FakeModels:
        def generate_content(self, model, contents, config=None):
            return type("Response", (), {"text": "response"})()

    class FakeClient:
        models = FakeModels()

    generate_content_with_fallback(
        FakeClient(), "prompt", "primary-model", "fallback-model",
        sleep=lambda delay: None,
    )
    output = capsys.readouterr().out

    assert "[GEMINI USAGE] model=primary-model metadata=missing" in output

def test_article_deadline_caps_model_http_timeout_and_expires():
    import time
    from src.run_deadline import ArticleDeadlineExceeded, article_deadline
    from src.gemini_retry import GEMINI_REQUEST_TIMEOUT_MS

    with article_deadline(0.5):
        options = gemini_http_options()
        assert 0 < options.timeout <= GEMINI_REQUEST_TIMEOUT_MS
    with pytest.raises(ArticleDeadlineExceeded):
        with article_deadline(0.01):
            time.sleep(0.02)

def test_gemini_usage_ledger_storage_error_is_a_global_budget_stop(monkeypatch, tmp_path):
    from src.ai_controls import GeminiBudgetExceeded, reserve_gemini_request

    blocker = tmp_path / "not-a-directory"
    blocker.write_text("file", encoding="utf-8")
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(blocker / "ledger.json"))
    with pytest.raises(GeminiBudgetExceeded, match="storage is unavailable"):
        reserve_gemini_request("test-model", "test prompt")


def test_queue_free_mode_captures_bounded_output_from_all_gemini_stages(monkeypatch, tmp_path):
    from src.gemini_retry import generate_content_with_fallback

    debug_path = tmp_path / "queue-free-debug.jsonl"
    monkeypatch.setenv("QUEUE_FREE_DEBUG_PATH", str(debug_path))
    raw_output = "generated-content-" * 2000

    class FakeModels:
        def generate_content(self, model, contents, config=None):
            usage = type("Usage", (), {
                "prompt_token_count": 100,
                "candidates_token_count": 200,
                "total_token_count": 300,
            })()
            return type("Response", (), {
                "text": raw_output,
                "usage_metadata": usage,
            })()

    class FakeClient:
        models = FakeModels()

    generate_content_with_fallback(
        FakeClient(), "prompt", "primary-model", "fallback-model",
        sleep=lambda delay: None,
    )

    record = json.loads(debug_path.read_text(encoding="utf-8").splitlines()[0])
    assert record["stage"] == "gemini_api_call"
    assert record["response_chars"] == len(raw_output)
    assert len(record["raw_output"]) == 20000
    assert record["raw_output_truncated"] is True
    assert record["usage"]["prompt_tokens"] == 100
    assert record["usage"]["output_tokens"] == 200
