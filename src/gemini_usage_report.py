"""Read-only, credential-free summary of the shared Gemini usage ledger."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from .ai_controls import GeminiBudgetExceeded, MAX_LEDGER_BYTES, _normalize_ledger, _reject_json_constant


def build_report(path=None, now=None):
    ledger_path = Path(path or os.getenv("GEMINI_USAGE_PATH", "data/gemini_usage.json"))
    if not ledger_path.is_file():
        raise FileNotFoundError("Gemini usage ledger is missing; no usage report is available.")
    with ledger_path.open("rb") as handle:
        raw_bytes = handle.read(MAX_LEDGER_BYTES + 1)
    if len(raw_bytes) > MAX_LEDGER_BYTES:
        raise ValueError("Gemini usage ledger exceeds its size limit.")
    try:
        raw = raw_bytes.decode("utf-8")
        original_data = json.loads(raw, parse_constant=_reject_json_constant)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("Gemini usage ledger is invalid.") from error
    if (
        not isinstance(original_data, dict)
        or isinstance(original_data.get("version"), bool)
        or original_data.get("version") not in (1, 2)
    ):
        raise ValueError("Gemini usage ledger has an unsupported format.")
    original_version = original_data["version"]
    try:
        data = _normalize_ledger(original_data)
    except (GeminiBudgetExceeded, TypeError, ValueError) as error:
        raise ValueError("Gemini usage ledger counters are invalid.") from error

    moment = now or datetime.now(timezone.utc)
    day, month = moment.strftime("%Y-%m-%d"), moment.strftime("%Y-%m")
    global_day = data["days"].get(day, {})
    global_month = data["months"].get(month, {})
    if not isinstance(global_day, dict) or not isinstance(global_month, dict):
        raise ValueError("Gemini aggregate usage bucket is invalid.")
    sites = data.get("sites", {}) if original_version == 2 else {}
    if not isinstance(sites, dict):
        raise ValueError("Gemini per-site usage ledger is invalid.")

    rows = []
    for site_id, site_data in sorted(sites.items()):
        if not isinstance(site_id, str) or not isinstance(site_data, dict):
            raise ValueError("Gemini per-site usage record is invalid.")
        site_days = site_data.get("days", {})
        site_months = site_data.get("months", {})
        if not isinstance(site_days, dict) or not isinstance(site_months, dict):
            raise ValueError("Gemini per-site counters are invalid.")
        site_day = site_days.get(day, {})
        site_month = site_months.get(month, {})
        if not isinstance(site_day, dict) or not isinstance(site_month, dict):
            raise ValueError("Gemini per-site usage bucket is invalid.")
        rows.append({
            "site_id": site_id,
            "daily_requests": site_day.get("requests", 0),
            "daily_input_chars": site_day.get("input_chars", 0),
            "monthly_requests": site_month.get("requests", 0),
            "monthly_input_chars": site_month.get("input_chars", 0),
        })

    return {
        "ledger_version": original_version,
        "date_utc": day,
        "month_utc": month,
        "global": {
            "daily_requests": global_day.get("requests", 0),
            "daily_input_chars": global_day.get("input_chars", 0),
            "monthly_requests": global_month.get("requests", 0),
            "monthly_input_chars": global_month.get("input_chars", 0),
        },
        "sites": rows,
        "legacy_v1_note": (
            "This ledger predates per-site attribution; existing aggregate usage is retained."
            if original_version == 1 else None
        ),
    }


def main():
    report = build_report()
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
