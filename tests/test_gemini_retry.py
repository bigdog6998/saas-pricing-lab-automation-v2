import socket

import httpx
import pytest


@pytest.fixture(autouse=True)
def isolate_gemini_usage_ledger(monkeypatch, tmp_path):
    ledger = tmp_path / "gemini_usage.json"
    ledger.write_text('{"version":1,"days":{},"months":{}}', encoding="utf-8")
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(ledger))

from src import gemini_retry
from src.gemini_retry import gemini_http_options, run_with_retry


class FakeAPIError(Exception):
    def __init__(self, code, message=None):
        super().__init__(message or f"API error {code}")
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
    assert waits == [2]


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
    assert waits == [2]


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
    assert waits == [2]


def test_does_not_retry_permanent_error():
    attempts = []

    def operation():
        attempts.append(1)
        raise FakeAPIError(401)

    with pytest.raises(FakeAPIError):
        run_with_retry(operation, sleep=lambda delay: None)

    assert len(attempts) == 1


def test_stops_after_four_failed_attempts():
    attempts = []
    waits = []

    def operation():
        attempts.append(1)
        raise FakeAPIError(503)

    with pytest.raises(FakeAPIError):
        run_with_retry(operation, sleep=waits.append)

    assert len(attempts) == 4
    assert waits == [2, 4, 8]


def test_retry_delay_does_not_exceed_maximum():
    attempts = []
    waits = []

    def operation():
        attempts.append(1)
        raise FakeAPIError(503)

    with pytest.raises(FakeAPIError):
        run_with_retry(
            operation,
            max_attempts=4,
            base_delay=10,
            max_delay=15,
            sleep=waits.append,
        )

    assert len(attempts) == 4
    assert waits == [10, 15, 15]


def test_rejects_zero_attempts():
    with pytest.raises(ValueError, match="at least 1"):
        run_with_retry(lambda: "success", max_attempts=0)

def test_rejects_excessive_attempt_count():
    with pytest.raises(ValueError, match="must not exceed 4"):
        run_with_retry(lambda: "success", max_attempts=5)


@pytest.mark.parametrize("setting", [
    {"base_delay": 61},
    {"max_delay": 61},
])
def test_rejects_excessive_retry_delays(setting):
    with pytest.raises(ValueError, match="must not exceed 60 seconds"):
        run_with_retry(lambda: "success", **setting)


def test_rejects_boolean_attempt_count():
    with pytest.raises(ValueError, match="integer"):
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
    assert waits == [2]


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
    error_class = getattr(httpx, error_name)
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
    assert waits == [2]



def test_retries_http_transport_base_error():
    attempts = []
    waits = []

    def operation():
        attempts.append(1)

        if len(attempts) == 1:
            raise httpx.TransportError("temporary transport failure")

        return "success"

    result = run_with_retry(operation, sleep=waits.append)

    assert result == "success"
    assert len(attempts) == 2
    assert waits == [2]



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


def test_falls_back_to_secondary_model_after_primary_503():
    from src.gemini_retry import generate_content_with_fallback

    class FakeModels:
        def __init__(self):
            self.models_called = []

        def generate_content(self, model, contents, config=None):
            self.models_called.append(model)
            if model == "primary-model":
                raise FakeAPIError(503)
            return type("Response", (), {"text": "fallback response"})()

    class FakeClient:
        def __init__(self):
            self.models = FakeModels()

    client = FakeClient()
    waits = []
    response, used_model = generate_content_with_fallback(
        client,
        "test prompt",
        "primary-model",
        "fallback-model",
        sleep=waits.append,
    )

    assert response.text == "fallback response"
    assert used_model == "fallback-model"
    assert client.models.models_called == [
        "primary-model",
        "primary-model",
        "primary-model",
        "primary-model",
        "fallback-model",
    ]
    assert waits == [2, 4, 8]


def test_free_tier_model_limit_zero_falls_back_without_wasted_retries():
    from src.gemini_retry import (
        generate_content_with_fallback,
        is_model_access_error,
        is_retryable_error,
    )

    class FakeModels:
        def __init__(self):
            self.models_called = []

        def generate_content(self, model, contents, config=None):
            self.models_called.append(model)
            if model == "gemini-4-carbon":
                raise FakeAPIError(
                    429,
                    "RESOURCE_EXHAUSTED: limit: 0 on Free Tier for gemini-4-carbon",
                )
            return type("Response", (), {"text": "flash fallback response"})()

    class FakeClient:
        def __init__(self):
            self.models = FakeModels()

    client = FakeClient()
    waits = []
    error = FakeAPIError(429, "RESOURCE_EXHAUSTED: limit: 0 on Free Tier")
    assert is_model_access_error(error) is True
    assert is_retryable_error(error) is False

    response, used_model = generate_content_with_fallback(
        client,
        "small writer test prompt",
        "gemini-4-carbon",
        "gemini-3.8-flash",
        sleep=waits.append,
    )

    assert response.text == "flash fallback response"
    assert used_model == "gemini-3.8-flash"
    assert client.models.models_called == ["gemini-4-carbon", "gemini-3.8-flash"]
    assert waits == []


def test_model_specific_daily_quota_uses_distinct_fallback_without_retry():
    from src.gemini_retry import (
        generate_content_with_fallback,
        is_model_daily_quota_error,
        is_permanent_quota_error,
        is_retryable_error,
    )

    quota_error = FakeAPIError(
        429,
        "RESOURCE_EXHAUSTED: quota metric generate_content_free_tier_requests; "
        "limit GenerateRequestsPerDayPerProjectPerModel-FreeTier",
    )
    assert is_model_daily_quota_error(quota_error) is True
    assert is_permanent_quota_error(quota_error) is True
    assert is_retryable_error(quota_error) is False

    class FakeModels:
        def __init__(self):
            self.models_called = []

        def generate_content(self, model, contents, config=None):
            self.models_called.append(model)
            if model == "gemini-3.8-flash":
                raise quota_error
            return type("Response", (), {"text": "fallback succeeded"})()

    class FakeClient:
        def __init__(self):
            self.models = FakeModels()

    client = FakeClient()
    waits = []
    response, used_model = generate_content_with_fallback(
        client,
        "short fact-check prompt",
        "gemini-3.8-flash",
        "gemini-3.5-flash-lite",
        sleep=waits.append,
    )

    assert response.text == "fallback succeeded"
    assert used_model == "gemini-3.5-flash-lite"
    assert client.models.models_called == [
        "gemini-3.8-flash",
        "gemini-3.5-flash-lite",
    ]
    assert waits == []


def test_project_spend_cap_does_not_trigger_model_fallback():
    from src.gemini_retry import generate_content_with_fallback

    class FakeModels:
        def __init__(self):
            self.models_called = []

        def generate_content(self, model, contents, config=None):
            self.models_called.append(model)
            raise FakeAPIError(429, "Project spend cap exceeded.")

    class FakeClient:
        def __init__(self):
            self.models = FakeModels()

    client = FakeClient()
    with pytest.raises(FakeAPIError):
        generate_content_with_fallback(
            client,
            "short fact-check prompt",
            "gemini-3.8-flash",
            "gemini-3.5-flash-lite",
            sleep=lambda delay: None,
        )
    assert client.models.models_called == ["gemini-3.8-flash"]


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
    with pytest.raises(FakeAPIError):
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


def test_strict_stage_can_disable_retries_and_fallback():
    from src.gemini_retry import generate_content_with_fallback

    class FakeModels:
        def __init__(self):
            self.calls = []

        def generate_content(self, model, contents, config=None):
            self.calls.append(model)
            raise FakeAPIError(503)

    class FakeClient:
        def __init__(self):
            self.models = FakeModels()

    client = FakeClient()
    with pytest.raises(FakeAPIError):
        generate_content_with_fallback(
            client,
            "small evidence audit prompt",
            "primary-model",
            "fallback-model",
            max_attempts=1,
            fallback_max_attempts=1,
            allow_fallback=False,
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
    assert waits == [2]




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
    assert waits == [2]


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


@pytest.mark.parametrize("message", [
    "Project spend cap exceeded.",
    "Prepay balance is depleted.",
    "You exceeded the daily request limit.",
])
def test_permanent_quota_failures_are_not_retried(message):
    error = FakeAPIError(429, message)
    assert gemini_retry.is_permanent_quota_error(error) is True
    assert gemini_retry.is_retryable_error(error) is False


def test_transient_rate_limit_remains_retryable():
    error = FakeAPIError(429, "Requests per minute rate limit exceeded.")
    assert gemini_retry.is_permanent_quota_error(error) is False
    assert gemini_retry.is_retryable_error(error) is True



def test_gemini_http_402_prepaid_credit_exhaustion_is_permanent():
    error = FakeAPIError(
        402,
        "Your prepayment credits are depleted. Please manage billing in AI Studio.",
    )

    assert gemini_retry.is_permanent_quota_error(error) is True
    assert gemini_retry.is_retryable_error(error) is False
