"""Read-only, credential-free summary of the shared Gemini usage ledger."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from .ai_controls import MAX_LEDGER_BYTES


def _counter(bucket, key):
    value = bucket.get(key, 0)
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ValueError("Gemini usage ledger contains an invalid token counter.")
    return value


def _token_metrics(bucket, prefix):
    input_tokens = _counter(bucket, "input_tokens")
    cached_tokens = min(input_tokens, _counter(bucket, "cached_input_tokens"))
    return {
        f"{prefix}_input_tokens": input_tokens,
        f"{prefix}_billable_input_tokens": input_tokens - cached_tokens,
        f"{prefix}_cached_input_tokens": cached_tokens,
        f"{prefix}_output_tokens": _counter(bucket, "output_tokens"),
        f"{prefix}_thought_tokens": _counter(bucket, "thought_tokens"),
    }


def build_report(path=None, now=None):
    ledger_path = Path(path or os.getenv("GEMINI_USAGE_PATH", "data/gemini_usage.json"))
    if not ledger_path.is_file():
        raise FileNotFoundError("Gemini usage ledger is missing; no usage report is available.")
    raw = ledger_path.read_text(encoding="utf-8")
    if len(raw.encode("utf-8")) > MAX_LEDGER_BYTES:
        raise ValueError("Gemini usage ledger exceeds its size limit.")
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("version") not in (1, 2):
        raise ValueError("Gemini usage ledger has an unsupported format.")
    if not isinstance(data.get("days"), dict) or not isinstance(data.get("months"), dict):
        raise ValueError("Gemini usage ledger counters are invalid.")

    moment = now or datetime.now(timezone.utc)
    day, month = moment.strftime("%Y-%m-%d"), moment.strftime("%Y-%m")
    global_day = data["days"].get(day, {})
    global_month = data["months"].get(month, {})
    if not isinstance(global_day, dict) or not isinstance(global_month, dict):
        raise ValueError("Gemini aggregate usage bucket is invalid.")
    sites = data.get("sites", {}) if data.get("version") == 2 else {}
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
            "daily_requests": _counter(site_day, "requests"),
            "daily_input_chars": _counter(site_day, "input_chars"),
            "monthly_requests": _counter(site_month, "requests"),
            "monthly_input_chars": _counter(site_month, "input_chars"),
            **_token_metrics(site_day, "daily"),
            **_token_metrics(site_month, "monthly"),
        })

    return {
        "ledger_version": data["version"],
        "date_utc": day,
        "month_utc": month,
        "global": {
            "daily_requests": _counter(global_day, "requests"),
            "daily_input_chars": _counter(global_day, "input_chars"),
            "monthly_requests": _counter(global_month, "requests"),
            "monthly_input_chars": _counter(global_month, "input_chars"),
            **_token_metrics(global_day, "daily"),
            **_token_metrics(global_month, "monthly"),
        },
        "sites": rows,
        "legacy_v1_note": (
            "This ledger predates per-site attribution; existing aggregate usage is retained."
            if data["version"] == 1 else None
        ),
    }


def main():
    report = build_report()
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
