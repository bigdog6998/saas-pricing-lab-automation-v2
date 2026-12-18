import json
from datetime import datetime, timezone

import pytest

from src.ai_controls import GeminiBudgetExceeded, reserve_gemini_request


def ledger_file(tmp_path):
    path = tmp_path / "gemini_usage.json"
    path.write_text(json.dumps({"version": 1, "days": {}, "months": {}}), encoding="utf-8")
    return path


def test_v1_ledger_migrates_and_records_site_attribution(monkeypatch, tmp_path):
    path = ledger_file(tmp_path)
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))
    monkeypatch.setenv("GEMINI_SITE_ID", "saas-pricing-lab")

    result = reserve_gemini_request("model-a", "hello")

    saved = json.loads(path.read_text(encoding="utf-8"))
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    assert saved["version"] == 2
    assert saved["days"][day] == {"requests": 1, "input_chars": 5}
    assert saved["months"][month] == {"requests": 1, "input_chars": 5}
    assert saved["sites"]["saas-pricing-lab"]["days"][day] == {
        "requests": 1, "input_chars": 5
    }
    assert result["site_id"] == "saas-pricing-lab"


def test_multiple_sites_share_one_global_daily_budget(monkeypatch, tmp_path):
    path = ledger_file(tmp_path)
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))
    monkeypatch.setenv("GEMINI_MAX_REQUESTS_PER_DAY", "2")
    monkeypatch.setenv("GEMINI_MAX_REQUESTS_PER_MONTH", "20")

    monkeypatch.setenv("GEMINI_SITE_ID", "site-one")
    reserve_gemini_request("model-a", "first")
    monkeypatch.setenv("GEMINI_SITE_ID", "site-two")
    reserve_gemini_request("model-a", "second")

    with pytest.raises(GeminiBudgetExceeded, match="Daily Gemini request budget reached"):
        monkeypatch.setenv("GEMINI_SITE_ID", "site-three")
        reserve_gemini_request("model-a", "third")

    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["days"][datetime.now(timezone.utc).strftime("%Y-%m-%d")]["requests"] == 2
    assert set(saved["sites"]) == {"site-one", "site-two"}


@pytest.mark.parametrize("site_id", ["", "UPPERCASE", "../other", "site with spaces", "x" * 65])
def test_invalid_site_identifier_fails_closed(monkeypatch, tmp_path, site_id):
    path = ledger_file(tmp_path)
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))
    monkeypatch.setenv("GEMINI_SITE_ID", site_id)
    with pytest.raises(GeminiBudgetExceeded, match="GEMINI_SITE_ID"):
        reserve_gemini_request("model-a", "prompt")


def test_malformed_site_history_fails_closed(monkeypatch, tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({
        "version": 2, "days": {}, "months": {},
        "sites": {"bad/site": {"days": {}, "months": {}}},
    }), encoding="utf-8")
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))
    with pytest.raises(GeminiBudgetExceeded, match="invalid site ID"):
        reserve_gemini_request("model-a", "prompt")


def test_site_usage_is_attributed_without_replacing_global_totals(monkeypatch, tmp_path):
    path = ledger_file(tmp_path)
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))
    monkeypatch.setenv("GEMINI_SITE_ID", "saas-pricing-lab")
    reserve_gemini_request("model-a", "one")
    monkeypatch.setenv("GEMINI_SITE_ID", "second-site")
    reserve_gemini_request("model-a", "two")

    saved = json.loads(path.read_text(encoding="utf-8"))
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    assert saved["days"][day]["requests"] == 2
    assert saved["sites"]["saas-pricing-lab"]["days"][day]["requests"] == 1
    assert saved["sites"]["second-site"]["days"][day]["requests"] == 1



def test_default_request_budgets_are_500_daily_and_5000_monthly(monkeypatch, tmp_path):
    path = ledger_file(tmp_path)
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))
    monkeypatch.delenv("GEMINI_MAX_REQUESTS_PER_DAY", raising=False)
    monkeypatch.delenv("GEMINI_MAX_REQUESTS_PER_MONTH", raising=False)
    monkeypatch.setenv("GEMINI_MAX_INPUT_CHARS_PER_DAY", "10000")
    monkeypatch.setenv("GEMINI_MAX_INPUT_CHARS_PER_MONTH", "100000")

    for index in range(500):
        reserve_gemini_request("model-a", f"request-{index}")
    with pytest.raises(GeminiBudgetExceeded, match="Daily Gemini request budget reached"):
        reserve_gemini_request("model-a", "daily request 501")

    ledger = json.loads(path.read_text(encoding="utf-8"))
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    ledger["days"] = {}
    ledger["months"][month] = {"requests": 5000, "input_chars": 0}
    path.write_text(json.dumps(ledger), encoding="utf-8")
    with pytest.raises(GeminiBudgetExceeded, match="Monthly Gemini request budget reached"):
        reserve_gemini_request("model-a", "monthly request 5001")



def test_daily_input_character_budget_has_specific_diagnostic(monkeypatch, tmp_path):
    path = ledger_file(tmp_path)
    path.write_text(json.dumps({
        "version": 2,
        "days": {},
        "months": {},
        "sites": {},
    }), encoding="utf-8")
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))
    monkeypatch.setenv("GEMINI_MAX_INPUT_CHARS_PER_DAY", "5")

    reserve_gemini_request("model-a", "12345")
    with pytest.raises(
        GeminiBudgetExceeded,
        match=r"Daily Gemini input-character budget reached \(5 used \+ 1 requested > 5 characters\)",
    ):
        reserve_gemini_request("model-a", "x")


def test_monthly_input_character_budget_has_specific_diagnostic(monkeypatch, tmp_path):
    path = ledger_file(tmp_path)
    path.write_text(json.dumps({
        "version": 2,
        "days": {},
        "months": {},
        "sites": {},
    }), encoding="utf-8")
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))
    monkeypatch.setenv("GEMINI_MAX_INPUT_CHARS_PER_DAY", "100")
    monkeypatch.setenv("GEMINI_MAX_INPUT_CHARS_PER_MONTH", "5")

    reserve_gemini_request("model-a", "12345")
    with pytest.raises(
        GeminiBudgetExceeded,
        match=r"Monthly Gemini input-character budget reached \(5 used \+ 1 requested > 5 characters\)",
    ):
        reserve_gemini_request("model-a", "x")

def test_default_daily_input_character_budget_is_three_million(monkeypatch, tmp_path):
    path = ledger_file(tmp_path)
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    path.write_text(json.dumps({
        "version": 2,
        "days": {day: {"requests": 0, "input_chars": 2_999_999}},
        "months": {month: {"requests": 0, "input_chars": 2_999_999}},
        "sites": {},
    }), encoding="utf-8")
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))
    monkeypatch.delenv("GEMINI_MAX_INPUT_CHARS_PER_DAY", raising=False)
    monkeypatch.setenv("GEMINI_MAX_INPUT_CHARS_PER_MONTH", "10000000")

    reserve_gemini_request("model-a", "x")

    with pytest.raises(
        GeminiBudgetExceeded,
        match=r"Daily Gemini input-character budget reached \(3000000 used \+ 1 requested > 3000000 characters\)",
    ):
        reserve_gemini_request("model-a", "x")


def test_budget_caps_can_be_disabled_for_testing_without_losing_usage_tracking(
    monkeypatch, tmp_path
):
    path = ledger_file(tmp_path)
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))
    monkeypatch.setenv("GEMINI_ENFORCE_BUDGET", "false")
    monkeypatch.setenv("GEMINI_MAX_REQUESTS_PER_DAY", "1")
    monkeypatch.setenv("GEMINI_MAX_REQUESTS_PER_MONTH", "1")
    monkeypatch.setenv("GEMINI_MAX_INPUT_CHARS_PER_DAY", "1")
    monkeypatch.setenv("GEMINI_MAX_INPUT_CHARS_PER_MONTH", "1")

    reserve_gemini_request("model-a", "first request")
    reserve_gemini_request("model-a", "second request")

    saved = json.loads(path.read_text(encoding="utf-8"))
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    assert saved["days"][day] == {"requests": 2, "input_chars": 27}
    assert saved["months"][month] == {"requests": 2, "input_chars": 27}


def test_budget_enforcement_remains_enabled_by_default(monkeypatch, tmp_path):
    path = ledger_file(tmp_path)
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))
    monkeypatch.delenv("GEMINI_ENFORCE_BUDGET", raising=False)
    monkeypatch.setenv("GEMINI_MAX_REQUESTS_PER_DAY", "1")

    reserve_gemini_request("model-a", "first")
    with pytest.raises(GeminiBudgetExceeded, match="Daily Gemini request budget reached"):
        reserve_gemini_request("model-a", "second")


def test_invalid_budget_enforcement_setting_fails_closed(monkeypatch, tmp_path):
    path = ledger_file(tmp_path)
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))
    monkeypatch.setenv("GEMINI_ENFORCE_BUDGET", "sometimes")

    with pytest.raises(GeminiBudgetExceeded, match="GEMINI_ENFORCE_BUDGET must be a boolean"):
        reserve_gemini_request("model-a", "prompt")
