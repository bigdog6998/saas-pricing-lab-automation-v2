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


def test_multiple_sites_share_global_caps_and_keep_site_attribution(monkeypatch, tmp_path):
    from src import ai_controls

    path = ledger_file(tmp_path)
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))
    monkeypatch.setattr(ai_controls, "MAX_REQUESTS_PER_DAY", 2)
    monkeypatch.setattr(ai_controls, "MAX_REQUESTS_PER_MONTH", 2)
    monkeypatch.setenv("GEMINI_SITE_ID", "site-one")
    reserve_gemini_request("model-a", "first")
    monkeypatch.setenv("GEMINI_SITE_ID", "site-two")
    reserve_gemini_request("model-a", "second")
    monkeypatch.setenv("GEMINI_SITE_ID", "site-three")
    with pytest.raises(GeminiBudgetExceeded, match="global daily request limit"):
        reserve_gemini_request("model-a", "third")

    saved = json.loads(path.read_text(encoding="utf-8"))
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    assert saved["days"][day]["requests"] == 2
    assert set(saved["sites"]) == {"site-one", "site-two"}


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



def test_daily_request_limit_blocks_before_ledger_write(monkeypatch, tmp_path):
    from src import ai_controls

    path = ledger_file(tmp_path)
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))
    monkeypatch.setattr(ai_controls, "MAX_REQUESTS_PER_DAY", 1)
    reserve_gemini_request("model-a", "first")
    before = path.read_text(encoding="utf-8")

    with pytest.raises(GeminiBudgetExceeded, match="global daily request limit"):
        reserve_gemini_request("model-a", "second")

    assert path.read_text(encoding="utf-8") == before


def test_daily_input_character_limit_blocks_before_ledger_write(monkeypatch, tmp_path):
    from src import ai_controls

    path = ledger_file(tmp_path)
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))
    monkeypatch.setattr(ai_controls, "MAX_INPUT_CHARS_PER_DAY", 5)
    reserve_gemini_request("model-a", "12345")
    before = path.read_text(encoding="utf-8")

    with pytest.raises(GeminiBudgetExceeded, match="global daily input-character limit"):
        reserve_gemini_request("model-a", "x")

    assert path.read_text(encoding="utf-8") == before

def test_monthly_request_limit_is_enforced(monkeypatch, tmp_path):
    from src import ai_controls

    path = ledger_file(tmp_path)
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))
    monkeypatch.setattr(ai_controls, "MAX_REQUESTS_PER_MONTH", 1)
    reserve_gemini_request("model-a", "first")
    with pytest.raises(GeminiBudgetExceeded, match="global monthly request limit"):
        reserve_gemini_request("model-a", "second")


def test_per_request_character_limit_is_enforced(monkeypatch, tmp_path):
    from src import ai_controls

    path = ledger_file(tmp_path)
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))
    monkeypatch.setattr(ai_controls, "MAX_INPUT_CHARS_PER_REQUEST", 4)

    with pytest.raises(GeminiBudgetExceeded, match="per-request input-character limit"):
        reserve_gemini_request("model-a", "12345")

    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["days"] == {}
    assert saved["months"] == {}


def test_monthly_input_character_limit_is_enforced(monkeypatch, tmp_path):
    from src import ai_controls

    path = ledger_file(tmp_path)
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(path))
    monkeypatch.setattr(ai_controls, "MAX_INPUT_CHARS_PER_MONTH", 5)
    reserve_gemini_request("model-a", "12345")
    with pytest.raises(GeminiBudgetExceeded, match="global monthly input-character limit"):
        reserve_gemini_request("model-a", "x")


def test_default_budget_matches_four_runs_with_25_percent_buffer():
    from src.ai_controls import (
        MAX_REQUESTS_PER_DAY, MAX_REQUESTS_PER_MONTH,
        MAX_INPUT_CHARS_PER_REQUEST, MAX_INPUT_CHARS_PER_DAY,
        MAX_INPUT_CHARS_PER_MONTH,
    )

    assert MAX_REQUESTS_PER_DAY == 100
    assert MAX_REQUESTS_PER_MONTH == 3_100
    assert MAX_INPUT_CHARS_PER_REQUEST == 2_500_000
    assert MAX_INPUT_CHARS_PER_DAY == 8_000_000
    assert MAX_INPUT_CHARS_PER_MONTH == 248_000_000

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


