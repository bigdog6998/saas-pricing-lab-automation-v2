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


def test_multiple_sites_record_usage_without_global_caps(monkeypatch, tmp_path):
    path = ledger_file(tmp_path)
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))
    monkeypatch.setenv("GEMINI_MAX_REQUESTS_PER_DAY", "1")
    monkeypatch.setenv("GEMINI_MAX_REQUESTS_PER_MONTH", "1")
    monkeypatch.setenv("GEMINI_SITE_ID", "site-one")
    reserve_gemini_request("model-a", "first")
    monkeypatch.setenv("GEMINI_SITE_ID", "site-two")
    reserve_gemini_request("model-a", "second")
    monkeypatch.setenv("GEMINI_SITE_ID", "site-three")
    reserve_gemini_request("model-a", "third")

    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["days"][datetime.now(timezone.utc).strftime("%Y-%m-%d")]["requests"] == 3
    assert set(saved["sites"]) == {"site-one", "site-two", "site-three"}

@pytest.mark.parametrize("site_id", ["", "UPPERCASE", "../other", "site with spaces", "x" * 65])
def test_invalid_site_identifier_fails_closed(monkeypatch, tmp_path, site_id):
    path = ledger_file(tmp_path)
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))
    monkeypatch.setenv("GEMINI_SITE_ID", site_id)
    with pytest.raises(GeminiBudgetExceeded, match="GEMINI_SITE_ID"):
        reserve_gemini_request("model-a", "prompt")


@pytest.mark.parametrize("days,months", [
    ({"not-a-date": {"requests": 1, "input_chars": 1}}, {}),
    ({"2026-02-30": {"requests": 1, "input_chars": 1}}, {}),
    ({}, {"2026-13": {"requests": 1, "input_chars": 1}}),
    ({}, {"2026-1": {"requests": 1, "input_chars": 1}}),
])
def test_malformed_usage_period_keys_fail_closed(monkeypatch, tmp_path, days, months):
    path = tmp_path / "bad-periods.json"
    path.write_text(json.dumps({
        "version": 1, "days": days, "months": months,
    }), encoding="utf-8")
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))

    with pytest.raises(GeminiBudgetExceeded, match="usage key is invalid"):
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


@pytest.mark.parametrize(
    "site_days,site_months",
    [
        ({"not-a-date": {"requests": 1, "input_chars": 1}}, {}),
        ({"2026-02-30": {"requests": 1, "input_chars": 1}}, {}),
        ({}, {"2026-13": {"requests": 1, "input_chars": 1}}),
        ({}, {"2026-1": {"requests": 1, "input_chars": 1}}),
    ],
)
def test_malformed_per_site_usage_period_keys_fail_closed(
    monkeypatch, tmp_path, site_days, site_months
):
    path = tmp_path / "bad-site-periods.json"
    path.write_text(json.dumps({
        "version": 2,
        "days": {},
        "months": {},
        "sites": {
            "site-one": {"days": site_days, "months": site_months},
        },
    }), encoding="utf-8")
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))

    with pytest.raises(GeminiBudgetExceeded, match="per-site .* usage key is invalid"):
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



def test_request_counts_continue_past_former_daily_and_monthly_caps(monkeypatch, tmp_path):
    path = ledger_file(tmp_path)
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))
    monkeypatch.setenv("GEMINI_MAX_REQUESTS_PER_DAY", "1")
    monkeypatch.setenv("GEMINI_MAX_REQUESTS_PER_MONTH", "1")

    for index in range(505):
        reserve_gemini_request("model-a", f"request-{index}")

    saved = json.loads(path.read_text(encoding="utf-8"))
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    assert saved["days"][day]["requests"] == 505
    assert saved["months"][month]["requests"] == 505


def test_daily_and_monthly_input_characters_are_tracked_without_caps(monkeypatch, tmp_path):
    path = ledger_file(tmp_path)
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))
    monkeypatch.setenv("GEMINI_MAX_INPUT_CHARS_PER_DAY", "5")
    monkeypatch.setenv("GEMINI_MAX_INPUT_CHARS_PER_MONTH", "5")

    reserve_gemini_request("model-a", "12345")
    reserve_gemini_request("model-a", "x")

    saved = json.loads(path.read_text(encoding="utf-8"))
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    assert saved["days"][day]["input_chars"] == 6
    assert saved["months"][month]["input_chars"] == 6

def test_usage_tracking_continues_when_legacy_budget_toggle_is_false(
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




def test_legacy_budget_environment_settings_are_ignored(monkeypatch, tmp_path):
    path = ledger_file(tmp_path)
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))
    monkeypatch.setenv("GEMINI_ENFORCE_BUDGET", "not-a-boolean")
    monkeypatch.setenv("GEMINI_MAX_REQUESTS_PER_DAY", "1")
    reserve_gemini_request("model-a", "first")
    reserve_gemini_request("model-a", "second")
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["days"][datetime.now(timezone.utc).strftime("%Y-%m-%d")]["requests"] == 2


def test_boolean_ledger_schema_version_is_rejected(monkeypatch, tmp_path):
    path = tmp_path / "boolean-version.json"
    path.write_text(json.dumps({
        "version": True,
        "days": {},
        "months": {},
    }), encoding="utf-8")
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))

    with pytest.raises(GeminiBudgetExceeded, match="ledger is invalid"):
        reserve_gemini_request("model-a", "prompt")


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
def test_nonstandard_json_constants_in_usage_ledger_are_rejected(
    monkeypatch, tmp_path, constant
):
    path = tmp_path / "nonstandard-json.json"
    path.write_text(
        '{"version":1,"days":{},"months":{},"unexpected":' + constant + '}',
        encoding="utf-8",
    )
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))

    with pytest.raises(GeminiBudgetExceeded, match="ledger is invalid"):
        reserve_gemini_request("model-a", "prompt")


def test_gemini_usage_ledger_rejects_symlinked_file_and_parent_paths(
    monkeypatch, tmp_path
):
    actual = tmp_path / "actual"
    actual.mkdir()
    real_file = ledger_file(actual)
    linked_file = tmp_path / "ledger-link.json"
    linked_parent = tmp_path / "parent-link"
    try:
        linked_file.symlink_to(real_file)
        linked_parent.symlink_to(actual, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are unavailable on this platform.")

    for path in (linked_file, linked_parent / "gemini_usage.json"):
        monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))
        with pytest.raises(GeminiBudgetExceeded, match="ledger path.*symbolic link"):
            reserve_gemini_request("model-a", "prompt")


def test_gemini_usage_ledger_rejects_symlinked_lock_file(
    monkeypatch, tmp_path
):
    path = ledger_file(tmp_path)
    external_lock = tmp_path / "external-lock"
    external_lock.write_text("do not touch", encoding="utf-8")
    try:
        path.with_suffix(path.suffix + ".lock").symlink_to(external_lock)
    except (OSError, NotImplementedError):
        pytest.skip("File symlinks are unavailable on this platform.")

    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))
    with pytest.raises(GeminiBudgetExceeded, match="lock path.*symbolic link"):
        reserve_gemini_request("model-a", "prompt")
    assert external_lock.read_text(encoding="utf-8") == "do not touch"


