from src.gemini_retry import _safe_error_label, get_status_code


class StringStatusError(Exception):
    code = "503"


class SecretBearingError(Exception):
    code = 503


def test_status_code_accepts_numeric_string_from_google_api_error():
    assert get_status_code(StringStatusError()) == 503


def test_retry_diagnostic_reports_error_type_and_status_only():
    error = SecretBearingError("request included sensitive response details")
    label = _safe_error_label(error)

    assert "SecretBearingError" in label
    assert "503" in label
    assert "sensitive" not in label
    assert "request included" not in label
