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


def test_usage_report_fails_when_ledger_is_missing(tmp_path):
    with pytest.raises(FileNotFoundError, match="missing"):
        build_report(tmp_path / "missing.json")


def test_usage_report_rejects_unsupported_schema(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text('{"version":99,"days":{},"months":{}}', encoding="utf-8")
    with pytest.raises(ValueError, match="unsupported"):
        build_report(path)



def test_usage_report_shows_cached_and_billable_token_totals(tmp_path):
    now = datetime(2026, 12, 20, tzinfo=timezone.utc)
    path = tmp_path / "usage.json"
    day_bucket = {
        "requests": 2,
        "input_chars": 200,
        "input_tokens": 1000,
        "output_tokens": 400,
        "cached_input_tokens": 600,
        "thought_tokens": 50,
    }
    month_bucket = {
        "requests": 5,
        "input_chars": 500,
        "input_tokens": 2500,
        "output_tokens": 1000,
        "cached_input_tokens": 1500,
        "thought_tokens": 125,
    }
    path.write_text(json.dumps({
        "version": 2,
        "days": {"2026-12-20": day_bucket},
        "months": {"2026-12": month_bucket},
        "sites": {
            "saas-pricing-lab": {
                "days": {"2026-12-20": day_bucket},
                "months": {"2026-12": month_bucket},
            }
        },
    }), encoding="utf-8")

    report = build_report(path, now)

    assert report["global"]["daily_input_tokens"] == 1000
    assert report["global"]["daily_billable_input_tokens"] == 400
    assert report["global"]["daily_cached_input_tokens"] == 600
    assert report["global"]["daily_output_tokens"] == 400
    assert report["global"]["daily_thought_tokens"] == 50
    assert report["sites"][0]["monthly_billable_input_tokens"] == 1000
