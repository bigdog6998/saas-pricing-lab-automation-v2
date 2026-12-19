import json
import os
import re

from google import genai
from google.genai import types

from src.ai_controls import reserve_gemini_request
from src.gemini_retry import gemini_http_options, run_with_retry, thinking_config_for_model


EXPECTED_CONFIRMATION = "SaaS Pricing Lab connection successful."
MAX_RESPONSE_PREVIEW = 600
# Gemini may spend part of its output budget on internal reasoning. Sixteen
# tokens can therefore be exhausted before the short confirmation is emitted.
# Keep this diagnostic request small, but leave enough headroom for reasoning.
MAX_CONNECTION_TEST_OUTPUT_TOKENS = 256


def _safe_preview(value, api_key=None):
    """Return a short, single-line diagnostic preview with secrets/control chars removed."""
    text = str(value or "")
    if api_key:
        text = text.replace(api_key, "[REDACTED]")
    # Remove non-printable control characters before writing diagnostics to CI logs.
    text = "".join(char if char.isprintable() else " " for char in text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > MAX_RESPONSE_PREVIEW:
        return text[:MAX_RESPONSE_PREVIEW] + "... [truncated]"
    return text


def _response_diagnostics(response, api_key=None):
    """Collect bounded response metadata without exposing prompts or credentials."""
    raw_text = getattr(response, "text", None) or ""
    candidates = getattr(response, "candidates", None) or []
    finish_reasons = []
    for candidate in candidates[:5]:
        reason = getattr(candidate, "finish_reason", None)
        if reason is not None:
            finish_reasons.append(_safe_preview(reason, api_key=api_key)[:80])

    prompt_feedback = getattr(response, "prompt_feedback", None)
    block_reason = getattr(prompt_feedback, "block_reason", None)
    return {
        "response_empty": not bool(str(raw_text).strip()),
        "response_preview": _safe_preview(raw_text, api_key=api_key),
        "candidate_count": len(candidates),
        "finish_reasons": finish_reasons,
        "prompt_block_reason": (
            _safe_preview(block_reason, api_key=api_key)[:120]
            if block_reason is not None else None
        ),
    }


def main():
    api_key = os.getenv("GEMINI_API_KEY")

    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is missing.")

    model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
    prompt = (
        "Reply with exactly: "
        "SaaS Pricing Lab connection successful."
    )
    client = genai.Client(api_key=api_key, http_options=gemini_http_options())

    def request():
        # Reserve every attempt, including retries, before network I/O.
        reserve_gemini_request(model, prompt)
        return client.models.generate_content(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(
                max_output_tokens=MAX_CONNECTION_TEST_OUTPUT_TOKENS,
                thinking_config=thinking_config_for_model(model),
            ),
        )

    try:
        response = run_with_retry(request)
    finally:
        client.close()

    diagnostics = _response_diagnostics(response, api_key=api_key)
    result = getattr(response, "text", None) or ""

    if result.strip() != EXPECTED_CONFIRMATION:
        print(
            "Gemini connection response diagnostics: "
            + json.dumps(diagnostics, ensure_ascii=True, sort_keys=True)
        )
        raise RuntimeError(
            "Gemini responded, but the connection test did not receive "
            "the exact expected confirmation. See the bounded response "
            "diagnostics above; the test remains failed."
        )

    print("Gemini connection successful.")
    print(f"Model: {model}")
    print("No website content was published or changed.")


if __name__ == "__main__":
    main()
