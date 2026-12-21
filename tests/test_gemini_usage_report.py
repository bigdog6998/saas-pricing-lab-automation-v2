import json
from datetime import datetime, timezone

import pytest

from src.gemini_usage_report import build_report


def test_usage_report_summarizes_global_and_site_counters(tmp_path):
    now = datetime(2026, 12, 12, tzinfo=timezone.utc)
    path = tmp_path / "usage.json"
    path.write_text(json.dumps({
        "version": 2,
        "days": {"2026-12-12": {"requests": 7, "input_chars": 70}},
        "months": {"2026-12": {"requests": 77, "input_chars": 770}},
        "sites": {
            "site-one": {
                "days": {"2026-12-12": {"requests": 3, "input_chars": 30}},
                "months": {"2026-12": {"requests": 33, "input_chars": 330}},
            }
        },
    }), encoding="utf-8")

    report = build_report(path, now)

    assert report["global"]["daily_requests"] == 7
    assert report["global"]["monthly_requests"] == 77
    assert report["sites"][0]["site_id"] == "site-one"
    assert report["sites"][0]["monthly_input_chars"] == 330
    assert report["legacy_v1_note"] is None


def test_usage_report_explains_legacy_ledger_without_fabricating_site_usage(tmp_path):
    path = tmp_path / "legacy.json"
    path.write_text(json.dumps({
        "version": 1,
        "days": {"2026-12-12": {"requests": 4, "input_chars": 40}},
        "months": {"2026-12": {"requests": 40, "input_chars": 400}},
    }), encoding="utf-8")

    report = build_report(path, datetime(2026, 12, 12, tzinfo=timezone.utc))

    assert report["global"]["daily_requests"] == 4
    assert report["sites"] == []
    assert "predates per-site attribution" in report["legacy_v1_note"]



@pytest.mark.parametrize("ledger", [
    {"version": 2, "days": {"2026-12-12": {"requests": "7", "input_chars": 70}}, "months": {}, "sites": {}},
    {"version": 2, "days": {}, "months": {}, "sites": {"bad/site": {"days": {}, "months": {}}}},
    {"version": 2, "days": {}, "months": {}, "sites": {"site-one": {"days": {"2026-12-12": {"requests": -1, "input_chars": 0}}, "months": {}}}},
])
def test_usage_report_rejects_malformed_counters_and_site_ids(tmp_path, ledger):
    path = tmp_path / "malformed.json"
    path.write_text(json.dumps(ledger), encoding="utf-8")

    with pytest.raises(ValueError, match="invalid|counters"):
        build_report(path, datetime(2026, 12, 12, tzinfo=timezone.utc))


def test_usage_report_rejects_ledger_larger_than_bounded_read_limit(tmp_path):
    from src.ai_controls import MAX_LEDGER_BYTES

    path = tmp_path / "oversized.json"
    path.write_bytes(b" " * (MAX_LEDGER_BYTES + 1))

    with pytest.raises(ValueError, match="size limit"):
        build_report(path)


def test_usage_report_fails_when_ledger_is_missing(tmp_path):
    with pytest.raises(FileNotFoundError, match="missing"):
        build_report(tmp_path / "missing.json")


def test_usage_report_rejects_unsupported_schema(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text('{"version":99,"days":{},"months":{}}', encoding="utf-8")
    with pytest.raises(ValueError, match="unsupported"):
        build_report(path)


@pytest.mark.parametrize(
    "raw",
    [
        '{"version":true,"days":{},"months":{}}',
        '{"version":2,"days":{},"months":{},"unexpected":NaN}',
        '{"version":2,"days":{},"months":{},"unexpected":Infinity}',
    ],
)
def test_usage_report_rejects_boolean_versions_and_nonstandard_json(tmp_path, raw):
    path = tmp_path / "invalid-json.json"
    path.write_text(raw, encoding="utf-8")
    with pytest.raises(ValueError):
        build_report(path, datetime(2026, 12, 12, tzinfo=timezone.utc))
