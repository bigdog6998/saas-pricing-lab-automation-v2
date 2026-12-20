import math
import socket
import time

import httpx

from typing import Callable, TypeVar

from .ai_controls import assert_not_stopped, reserve_gemini_request
from google.genai import types as genai_types


T = TypeVar("T")

RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504, 529}
MAX_RETRY_ATTEMPTS = 4
MAX_RETRY_DELAY_SECONDS = 60
MAX_OUTPUT_TOKENS = 32768
DEFAULT_OUTPUT_TOKENS = 8192
# Per-request Gemini HTTP deadline: five minutes (milliseconds).
GEMINI_REQUEST_TIMEOUT_MS = 5 * 60 * 1000

def gemini_http_options():
    """Use one bounded application retry layer, not nested SDK retries."""
    return genai_types.HttpOptions(
        timeout=GEMINI_REQUEST_TIMEOUT_MS,
        retry_options=genai_types.HttpRetryOptions(attempts=1),
    )


RETRYABLE_NETWORK_ERRORS = (
    TimeoutError,
    socket.timeout,
    ConnectionError,
    httpx.TransportError,
)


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


def _error_text_for_classification(error: Exception) -> str:
    """Read error metadata for routing decisions without logging sensitive text."""
    parts = [str(error)]
    for attribute in ("message", "details", "status"):
        value = getattr(error, attribute, None)
        if isinstance(value, str):
            parts.append(value)
    response = getattr(error, "response", None)
    if response is not None:
        try:
            value = getattr(response, "text", None)
        except Exception:
            value = None
        if isinstance(value, str):
            parts.append(value)
    return " ".join(parts).casefold()


def is_model_access_error(error: Exception) -> bool:
    """Identify model/tier access failures that should fail over immediately."""
    status = get_status_code(error)
    if status not in {400, 403, 404, 429}:
        return False
    message = _error_text_for_classification(error)
    permanent_markers = (
        "limit: 0",
        "limit=0",
        "limit '0'",
        'limit "0"',
        "limit of 0",
        "limit is 0",
        "quota_limit_value: 0",
        "quota_limit_value=0",
        '"quota_limit_value": "0"',
        "'quota_limit_value': '0'",
        "quota limit value is 0",
        "not available on the free tier",
        "not available on free tier",
        "free tier is not available",
        "requires a paid tier",
        "requires paid tier",
        "requires billing",
        "billing is not enabled",
        "billing not enabled",
        "model not found",
        "not found for api version",
        "model is not available for this project",
        "model not available for this project",
        "model is not supported for generatecontent",
    )
    return any(marker in message for marker in permanent_markers)


def is_permanent_quota_error(error: Exception) -> bool:
    """Avoid retries when payment, project spend, or quota requires user action."""
    status = get_status_code(error)
    # HTTP 402 is Payment Required, including depleted Gemini prepayment credits.
    if status == 402:
        return True
    if status not in {403, 429}:
        return False
    message = _error_text_for_classification(error)
    permanent_markers = (
        "spend cap exceeded",
        "project spend cap",
        "prepay balance is depleted",
        "prepay funds depleted",
        "prepayment credits are depleted",
        "prepayment credit is depleted",
        "prepaid credits are depleted",
        "prepaid balance is depleted",
        "insufficient funds",
        "payment required",
        "check your plan and billing details",
        "billing account is disabled",
        "billing account disabled",
        "daily request limit",
        "requests per day",
        "request limit per day",
        "rpd limit",
        "daily quota exhausted",
        "daily quota exceeded",
        "generaterequestsperdayperprojectpermodel",
        "requestsperdayperprojectpermodel",
        "generate_content_free_tier_requests",
    )
    return any(marker in message for marker in permanent_markers)


def is_model_daily_quota_error(error: Exception) -> bool:
    """Identify a per-model daily quota so a distinct model can be tried once."""
    if get_status_code(error) != 429:
        return False
    message = _error_text_for_classification(error)
    model_quota_markers = (
        "generaterequestsperdayperprojectpermodel",
        "requestsperdayperprojectpermodel",
        "generate_content_free_tier_requests",
        "daily request limit for this model",
        "daily quota for this model",
        "model-specific daily quota",
    )
    return any(marker in message for marker in model_quota_markers)


def is_retryable_error(error: Exception) -> bool:
    """Retry transient failures, not exhausted model/tier entitlements."""
    if is_model_access_error(error) or is_permanent_quota_error(error):
        return False
    return (
        get_status_code(error) in RETRYABLE_STATUS_CODES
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
    max_attempts: int = 4,
    base_delay: float = 2,
    max_delay: float = 30,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Retry transient API/network failures with bounded exponential backoff."""
    if not isinstance(max_attempts, int) or isinstance(max_attempts, bool):
        raise ValueError("max_attempts must be an integer.")
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1.")
    if max_attempts > MAX_RETRY_ATTEMPTS:
        raise ValueError(f"max_attempts must not exceed {MAX_RETRY_ATTEMPTS}.")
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

    for attempt in range(1, max_attempts + 1):
        try:
            return operation()
        except Exception as error:
            if not is_retryable_error(error) or attempt == max_attempts:
                raise
            delay = min(base_delay * (2 ** (attempt - 1)), max_delay)
            print(
                "Temporary Gemini API/network error "
                f"({_safe_error_label(error)}). "
                f"Retrying in {delay} seconds "
                f"(attempt {attempt + 1} of {max_attempts})."
            )
            sleep(delay)
    raise RuntimeError("Retry process ended unexpectedly.")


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


def _budgeted_generate(client, model, prompt, config=None):
    assert_not_stopped()
    bounded_config = _bounded_generation_config(config, model)
    reservation = reserve_gemini_request(model, prompt)
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=bounded_config,
    )
    try:
        record_gemini_response_usage(reservation, response)
    except Exception as error:
        # The request reservation remains recorded. Do not discard a successful
        # article/research response because optional token telemetry failed.
        print(
            "Gemini response token telemetry could not be saved: "
            + type(error).__name__
        )
    return response


def generate_content_with_fallback(
    client,
    prompt: str,
    primary_model: str,
    fallback_model: str,
    sleep: Callable[[float], None] = time.sleep,
    config=None,
    max_attempts=4,
    fallback_max_attempts=2,
    allow_fallback=True,
):
    """Generate with bounded retries; callers may disable failover for strict stages."""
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
        model_access_failure = is_model_access_error(error)
        model_daily_quota_failure = is_model_daily_quota_error(error)
        if (
            not allow_fallback
            or not (
                is_retryable_error(error)
                or model_access_failure
                or model_daily_quota_failure
            )
            or fallback_model == primary_model
        ):
            raise

        if model_access_failure:
            print(
                "Primary Gemini model is unavailable to this API tier "
                f"({_safe_error_label(error)}). "
                f"Trying fallback model: {fallback_model}."
            )
        elif model_daily_quota_failure:
            print(
                "Primary Gemini model daily quota is exhausted "
                f"({_safe_error_label(error)}). "
                f"Trying the distinct fallback model once within its own quota."
            )
        else:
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
