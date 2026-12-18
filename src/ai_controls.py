"""Emergency stop and shared, site-attributed Gemini usage controls."""
import fcntl
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

MAX_LEDGER_BYTES = 1_000_000
DEFAULT_SITE_ID = "saas-pricing-lab"
SITE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


class EmergencyStopError(RuntimeError):
    pass


class GeminiBudgetExceeded(RuntimeError):
    pass


def assert_not_stopped():
    if os.getenv("EMERGENCY_STOP", "false").strip().lower() in {"1", "true", "yes", "on"}:
        raise EmergencyStopError("Emergency stop is active.")
    if Path(os.getenv("EMERGENCY_STOP_FILE", "STOP_AUTOMATION")).exists():
        raise EmergencyStopError("Emergency stop marker is present.")


def _limit(name, default, maximum):
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError) as error:
        raise GeminiBudgetExceeded(f"{name} must be a whole number.") from error
    if value < 1 or value > maximum:
        raise GeminiBudgetExceeded(f"{name} is outside the permitted safety range.")
    return value


def _empty_bucket():
    return {"requests": 0, "input_chars": 0}


def _validate_bucket(bucket):
    if not isinstance(bucket, dict) or any(
        not isinstance(bucket.get(key, 0), int)
        or isinstance(bucket.get(key, 0), bool)
        or bucket.get(key, 0) < 0
        for key in ("requests", "input_chars")
    ):
        raise GeminiBudgetExceeded("Gemini usage counters are invalid.")
    return {"requests": bucket.get("requests", 0), "input_chars": bucket.get("input_chars", 0)}


def _normalize_ledger(data):
    """Migrate legacy v1 ledgers in memory without discarding aggregate history."""
    if not isinstance(data, dict) or data.get("version") not in (1, 2):
        raise GeminiBudgetExceeded("Gemini usage ledger is invalid; refusing API calls.")
    if not isinstance(data.get("days"), dict) or not isinstance(data.get("months"), dict):
        raise GeminiBudgetExceeded("Gemini usage ledger is invalid; refusing API calls.")
    days = {key: _validate_bucket(value) for key, value in data["days"].items()}
    months = {key: _validate_bucket(value) for key, value in data["months"].items()}
    sites = data.get("sites", {})
    if data.get("version") == 1:
        sites = {}
    if not isinstance(sites, dict):
        raise GeminiBudgetExceeded("Gemini per-site usage ledger is invalid.")
    normalized_sites = {}
    for site_id, record in sites.items():
        if not isinstance(site_id, str) or not SITE_ID_PATTERN.fullmatch(site_id):
            raise GeminiBudgetExceeded("Gemini per-site usage ledger contains an invalid site ID.")
        if not isinstance(record, dict) or not isinstance(record.get("days", {}), dict) or not isinstance(record.get("months", {}), dict):
            raise GeminiBudgetExceeded("Gemini per-site usage counters are invalid.")
        normalized_sites[site_id] = {
            "days": {key: _validate_bucket(value) for key, value in record.get("days", {}).items()},
            "months": {key: _validate_bucket(value) for key, value in record.get("months", {}).items()},
        }
    return {"version": 2, "days": days, "months": months, "sites": normalized_sites}


def reserve_gemini_request(model, prompt):
    """Reserve one request attempt globally and attribute it to one site before network I/O.

    All Gemini-enabled GitHub workflows in this repository must use the same
    concurrency group and restore/save the shared ledger artifact. The file lock
    protects concurrent processes within a single runner; workflow serialization
    protects the repository-level artifact read/modify/write cycle.
    """
    assert_not_stopped()
    if not isinstance(model, str) or not model.strip() or not isinstance(prompt, str):
        raise ValueError("Gemini request metadata is invalid.")
    site_id = os.getenv("GEMINI_SITE_ID", DEFAULT_SITE_ID).strip()
    if not SITE_ID_PATTERN.fullmatch(site_id):
        raise GeminiBudgetExceeded("GEMINI_SITE_ID must be a short lowercase identifier.")
    now = datetime.now(timezone.utc)
    day, month = now.strftime("%Y-%m-%d"), now.strftime("%Y-%m")
    enforcement = os.getenv("GEMINI_ENFORCE_BUDGET", "true").strip().lower()
    if enforcement not in {"true", "false", "1", "0", "yes", "no", "on", "off"}:
        raise GeminiBudgetExceeded("GEMINI_ENFORCE_BUDGET must be a boolean.")
    enforce_budget = enforcement in {"true", "1", "yes", "on"}
    caps = None
    if enforce_budget:
        caps = (
            _limit("GEMINI_MAX_REQUESTS_PER_DAY", 500, 500),
            _limit("GEMINI_MAX_REQUESTS_PER_MONTH", 5000, 5000),
            _limit("GEMINI_MAX_INPUT_CHARS_PER_DAY", 3000000, 5000000),
            _limit("GEMINI_MAX_INPUT_CHARS_PER_MONTH", 10000000, 50000000),
        )
    path = Path(os.getenv("GEMINI_USAGE_PATH", "data/gemini_usage.json"))
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_suffix(path.suffix + ".lock")
    with lock_path.open("a+") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        if not path.is_file():
            raise GeminiBudgetExceeded(
                "Gemini usage ledger is missing; refusing API calls until its history is restored or explicitly initialized."
            )
        with path.open("r", encoding="utf-8") as handle:
            raw = handle.read(MAX_LEDGER_BYTES + 1)
        if len(raw.encode("utf-8")) > MAX_LEDGER_BYTES:
            raise GeminiBudgetExceeded("Gemini usage ledger exceeds its size limit.")
        if not raw.strip():
            raise GeminiBudgetExceeded("Gemini usage ledger is empty; refusing API calls.")
        try:
            data = _normalize_ledger(json.loads(raw))
        except (ValueError, UnicodeDecodeError) as error:
            raise GeminiBudgetExceeded("Gemini usage ledger is invalid; refusing API calls.") from error

        daily = data["days"].get(day, _empty_bucket())
        monthly = data["months"].get(month, _empty_bucket())
        site = data["sites"].setdefault(site_id, {"days": {}, "months": {}})
        site_daily = site["days"].get(day, _empty_bucket())
        site_monthly = site["months"].get(month, _empty_bucket())
        size = len(prompt)
        if enforce_budget:
            if daily["requests"] + 1 > caps[0]:
                raise GeminiBudgetExceeded(
                    f"Daily Gemini request budget reached "
                    f"({daily['requests']}/{caps[0]} requests used)."
                )
            if daily["input_chars"] + size > caps[2]:
                raise GeminiBudgetExceeded(
                    "Daily Gemini input-character budget reached "
                    f"({daily['input_chars']} used + {size} requested > "
                    f"{caps[2]} characters)."
                )
            if monthly["requests"] + 1 > caps[1]:
                raise GeminiBudgetExceeded(
                    f"Monthly Gemini request budget reached "
                    f"({monthly['requests']}/{caps[1]} requests used)."
                )
            if monthly["input_chars"] + size > caps[3]:
                raise GeminiBudgetExceeded(
                    "Monthly Gemini input-character budget reached "
                    f"({monthly['input_chars']} used + {size} requested > "
                    f"{caps[3]} characters)."
                )

        for bucket in (daily, monthly, site_daily, site_monthly):
            bucket["requests"] += 1
            bucket["input_chars"] += size
        data["days"][day] = daily
        data["months"][month] = monthly
        site["days"][day] = site_daily
        site["months"][month] = site_monthly
        data["days"] = dict(sorted(data["days"].items())[-45:])
        data["months"] = dict(sorted(data["months"].items())[-15:])
        for site_record in data["sites"].values():
            site_record["days"] = dict(sorted(site_record["days"].items())[-45:])
            site_record["months"] = dict(sorted(site_record["months"].items())[-15:])
        payload = json.dumps(data, separators=(",", ":"), allow_nan=False)
        if len(payload.encode("utf-8")) > MAX_LEDGER_BYTES:
            raise GeminiBudgetExceeded("Gemini usage ledger would exceed its size limit.")

        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=path.parent,
                prefix=f".{path.name}.", suffix=".tmp", delete=False
            ) as handle:
                temporary_path = Path(handle.name)
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_path, path)
            directory_fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        finally:
            if temporary_path is not None and temporary_path.exists():
                temporary_path.unlink()
        fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
    return {
        "day": day,
        "month": month,
        "input_chars": len(prompt),
        "model": model[:80],
        "site_id": site_id,
        "global_daily_requests": daily["requests"],
        "global_monthly_requests": monthly["requests"],
    }
