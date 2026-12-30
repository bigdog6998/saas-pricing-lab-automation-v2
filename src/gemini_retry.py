import json
import math
import os
import socket
import time

from pathlib import Path
from typing import Callable, TypeVar

from .ai_controls import assert_not_stopped, reserve_gemini_request
from .run_deadline import ArticleDeadlineExceeded, check_article_deadline, remaining_timeout_seconds
from google.genai import types as genai_types


T = TypeVar("T")

RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504, 529}
MAX_RETRY_DELAY_SECONDS = 60


class GeminiRunUnavailableError(RuntimeError):
    """Gemini remained unavailable after its bounded retry and failover policy."""


class GeminiAuthenticationError(RuntimeError):
    """Gemini rejected the configured credentials or project permissions."""


class GeminiConfigurationError(RuntimeError):
    """Required Gemini configuration is missing or invalid."""


MAX_OUTPUT_TOKENS = 32768
DEFAULT_OUTPUT_TOKENS = 8192
# Per-request network deadline: five minutes, further capped by the article deadline.
GEMINI_REQUEST_TIMEOUT_MS = 5 * 60 * 1000


def gemini_http_options():
    """Use one bounded application retry layer, not nested SDK retries."""
    timeout_ms = max(
        1,
        int(remaining_timeout_seconds(GEMINI_REQUEST_TIMEOUT_MS / 1000) * 1000),
    )
    return genai_types.HttpOptions(
        timeout=timeout_ms,
        retry_options=genai_types.HttpRetryOptions(attempts=1),
    )

_HTTP_TRANSPORT_ERRORS = []

try:
    import httpx2
    _HTTP_TRANSPORT_ERRORS.append(httpx2.TransportError)
except ImportError:
    pass

try:
    import httpx
    _HTTP_TRANSPORT_ERRORS.append(httpx.TransportError)
except ImportError:
    pass

RETRYABLE_NETWORK_ERRORS = tuple(dict.fromkeys([
    TimeoutError,
    socket.timeout,
    ConnectionError,
    *_HTTP_TRANSPORT_ERRORS,
]))


def get_status_code(error: Exception):
    """Find an HTTP status code on common API error attributes."""
    candidates = [
        getattr(error, "code", None),
        getattr(error, "status_code", None),
    ]
    response = getattr(error, "response", None)
    if response is not None:
        candidates.append(getattr(response, "status_code", None))
    for value in candidates:
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        if isinstance(value, str) and value.isdigit():
            parsed = int(value)
            if 100 <= parsed <= 599:
                return parsed
    return None


def is_retryable_error(error: Exception) -> bool:
    """Return whether an API/network error is safe to retry or fail over."""
    return (
        isinstance(error, GeminiRunUnavailableError)
        or get_status_code(error) in RETRYABLE_STATUS_CODES
        or isinstance(error, RETRYABLE_NETWORK_ERRORS)
    )


def _safe_error_label(error: Exception) -> str:
    """Return diagnostic metadata without printing exception text or secrets."""
    status = get_status_code(error)
    label = type(error).__name__[:80]
    return f"{label}, HTTP {status}" if status is not None else label


def validate_delay(name: str, value: float) -> None:
    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not math.isfinite(value)
        or value < 0
    ):
        raise ValueError(f"{name} must be a finite, non-negative number.")


def run_with_retry(
    operation: Callable[[], T],
    max_attempts: int = 5,
    base_delay: float = 5,
    max_delay: float = 30,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Retry transient Gemini API/network failures a finite number of times."""
    validate_delay("base_delay", base_delay)
    validate_delay("max_delay", max_delay)
    if base_delay > MAX_RETRY_DELAY_SECONDS or max_delay > MAX_RETRY_DELAY_SECONDS:
        raise ValueError(
            f"retry delays must not exceed {MAX_RETRY_DELAY_SECONDS} seconds."
        )
    if not callable(operation):
        raise ValueError("operation must be callable.")
    if not callable(sleep):
        raise ValueError("sleep must be callable.")

    if (
        not isinstance(max_attempts, int)
        or isinstance(max_attempts, bool)
        or not 1 <= max_attempts <= 5
    ):
        raise ValueError("max_attempts must be an integer between 1 and 5.")

    for attempt in range(1, max_attempts + 1):
        check_article_deadline()
        try:
            result = operation()
            check_article_deadline()
            return result
        except ArticleDeadlineExceeded:
            raise
        except Exception as error:
            status = get_status_code(error)
            detail = str(error).casefold()
            if status in {401, 403} or any(
                marker in detail
                for marker in ("api key not valid", "invalid api key", "api_key_invalid")
            ):
                raise GeminiAuthenticationError(
                    "Gemini authentication or project permission was rejected."
                ) from error
            if status == 404 or any(
                marker in detail
                for marker in ("model not found", "unknown model", "not supported for generatecontent")
            ):
                raise GeminiConfigurationError(
                    "The configured Gemini model or API endpoint is unavailable."
                ) from error
            if not is_retryable_error(error):
                raise
            if attempt >= max_attempts:
                raise GeminiRunUnavailableError(
                    "Gemini remained unavailable after bounded retries."
                ) from error
            delay = min(base_delay * (2 ** (attempt - 1)), max_delay)
            remaining = remaining_timeout_seconds(delay)
            delay = min(delay, remaining)
            print(
                "Temporary Gemini API/network error "
                f"({_safe_error_label(error)}). "
                f"Retrying in {delay:.1f} seconds "
                f"(attempt {attempt + 1}/{max_attempts})."
            )
            sleep(delay)

def thinking_config_for_model(model):
    """Choose low thinking for Flash and minimal thinking for Flash-Lite."""
    if not isinstance(model, str) or not model.strip():
        raise ValueError("Gemini model name is required for thinking configuration.")
    level = "minimal" if "flash-lite" in model.casefold() else "low"
    return genai_types.ThinkingConfig(thinking_level=level)


def _bounded_generation_config(config=None, model="gemini-3.8-flash"):
    thinking_config = thinking_config_for_model(model)
    if config is None:
        return genai_types.GenerateContentConfig(
            max_output_tokens=DEFAULT_OUTPUT_TOKENS,
            thinking_config=thinking_config,
        )
    configured_limit = (
        config.get("max_output_tokens")
        if isinstance(config, dict)
        else getattr(config, "max_output_tokens", None)
    )
    if (
        not isinstance(configured_limit, int)
        or isinstance(configured_limit, bool)
        or not 1 <= configured_limit <= MAX_OUTPUT_TOKENS
    ):
        raise ValueError(
            f"Gemini max_output_tokens must be between 1 and {MAX_OUTPUT_TOKENS}."
        )
    if isinstance(config, dict):
        values = dict(config)
        if values.get("thinking_config") is None:
            values["thinking_config"] = thinking_config
        return genai_types.GenerateContentConfig(**values)
    if getattr(config, "thinking_config", None) is not None:
        return config
    values = config.model_dump(exclude_none=True)
    values["thinking_config"] = thinking_config
    return genai_types.GenerateContentConfig(**values)


def _log_response_usage(model, response):
    """Log token totals without exposing prompts, responses, or credentials."""
    usage = getattr(response, "usage_metadata", None)
    if usage is None:
        print(
            "[GEMINI USAGE] "
            f"model={str(model)[:80]} metadata=missing"
        )
        return

    fields = (
        ("prompt_tokens", "prompt_token_count"),
        ("output_tokens", "candidates_token_count"),
        ("total_tokens", "total_token_count"),
        ("cached_tokens", "cached_content_token_count"),
        ("thinking_tokens", "thoughts_token_count"),
    )
    values = []
    for label, attribute in fields:
        value = getattr(usage, attribute, None)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            values.append(f"{label}={value}")
    if not values:
        values.append("metadata=present_without_token_counts")
    print(f"[GEMINI USAGE] model={str(model)[:80]} " + " ".join(values))


def _append_queue_free_response_diagnostic(model, response):
    """Capture bounded raw outputs only when the queue-free debug artifact is enabled."""
    path_value = os.getenv("QUEUE_FREE_DEBUG_PATH", "").strip()
    if not path_value:
        return
    usage = getattr(response, "usage_metadata", None)
    usage_fields = {
        "prompt_tokens": "prompt_token_count",
        "output_tokens": "candidates_token_count",
        "total_tokens": "total_token_count",
        "thinking_tokens": "thoughts_token_count",
    }
    usage_data = {}
    for label, attribute in usage_fields.items():
        value = getattr(usage, attribute, None) if usage is not None else None
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            usage_data[label] = value
    raw = getattr(response, "text", None)
    raw = raw if isinstance(raw, str) else ""
    record = {
        "stage": "gemini_api_call",
        "model": str(model)[:100],
        "status": "response_received" if raw else "no_text_candidate",
        "response_chars": len(raw),
        "usage": usage_data,
        "raw_output": raw[:20000],
        "raw_output_truncated": len(raw) > 20000,
    }
    try:
        path = Path(path_value)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, ensure_ascii=False) + "\\n")
    except OSError as error:
        print(
            "[GENERATION DIAGNOSTIC] unable to persist model output: "
            f"{type(error).__name__}"
        )


def _budgeted_generate(client, model, prompt, config=None):
    assert_not_stopped()
    bounded_config = _bounded_generation_config(config, model)
    reserve_gemini_request(model, prompt)
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=bounded_config,
    )
    _log_response_usage(model, response)
    _append_queue_free_response_diagnostic(model, response)
    return response


def generate_content_with_fallback(
    client,
    prompt: str,
    primary_model: str,
    fallback_model: str,
    sleep: Callable[[float], None] = time.sleep,
    config=None,
    max_attempts=5,
    fallback_max_attempts=2,
    allow_fallback=True,
):
    """Generate with bounded transient retries; failover remains caller-controlled."""
    if (
        not isinstance(primary_model, str)
        or not primary_model.strip()
        or not isinstance(fallback_model, str)
        or not fallback_model.strip()
    ):
        raise GeminiConfigurationError(
            "Primary and fallback Gemini model names must be configured."
        )
    primary_model = primary_model.strip()
    fallback_model = fallback_model.strip()

    try:
        response = run_with_retry(
            lambda: _budgeted_generate(client, primary_model, prompt, config=config),
            max_attempts=max_attempts,
            sleep=sleep,
        )
        return response, primary_model
    except Exception as error:
        if (
            not allow_fallback
            or not is_retryable_error(error)
            or fallback_model == primary_model
        ):
            raise

        print(
            "Primary Gemini model temporarily unavailable after retries "
            f"({_safe_error_label(error)}). "
            f"Trying fallback model: {fallback_model}."
        )

    try:
        response = run_with_retry(
            lambda: _budgeted_generate(client, fallback_model, prompt, config=config),
            max_attempts=fallback_max_attempts,
            base_delay=5,
            max_delay=10,
            sleep=sleep,
        )
    except Exception as error:
        if is_retryable_error(error):
            print(
                "Fallback Gemini model also unavailable after bounded retries "
                f"({_safe_error_label(error)})."
            )
        raise
    return response, fallback_model
