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


def _empty_bucket():
    return {
        "requests": 0,
        "input_chars": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cached_input_tokens": 0,
        "thought_tokens": 0,
    }


def _validate_bucket(bucket):
    if not isinstance(bucket, dict) or any(
        not isinstance(bucket.get(key, 0), int)
        or isinstance(bucket.get(key, 0), bool)
        or bucket.get(key, 0) < 0
        for key in (
            "requests",
            "input_chars",
            "input_tokens",
            "output_tokens",
            "cached_input_tokens",
            "thought_tokens",
        )
    ):
        raise GeminiBudgetExceeded("Gemini usage counters are invalid.")
    return {
        key: bucket.get(key, 0)
        for key in (
            "requests",
            "input_chars",
            "input_tokens",
            "output_tokens",
            "cached_input_tokens",
            "thought_tokens",
        )
    }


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
    # Gemini request and input-character caps have been removed. Usage is still
    # recorded for visibility, reconciliation, and cost monitoring.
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


def _usage_counter(usage, *names):
    """Read a non-negative integer from SDK usage metadata without trusting its type."""
    for name in names:
        value = usage.get(name) if isinstance(usage, dict) else getattr(usage, name, None)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
    return 0


def record_gemini_response_usage(reservation, response):
    """Record actual Gemini token usage after a successful response."""
    if not isinstance(reservation, dict):
        return False
    day = reservation.get("day")
    month = reservation.get("month")
    site_id = reservation.get("site_id")
    if (
        not isinstance(day, str)
        or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day)
        or not isinstance(month, str)
        or not re.fullmatch(r"\d{4}-\d{2}", month)
        or not isinstance(site_id, str)
        or not SITE_ID_PATTERN.fullmatch(site_id)
    ):
        return False
    usage = getattr(response, "usage_metadata", None)
    if usage is None and isinstance(response, dict):
        usage = response.get("usage_metadata")
    if usage is None:
        return False

    input_tokens = _usage_counter(usage, "prompt_token_count", "promptTokenCount")
    output_tokens = _usage_counter(
        usage, "candidates_token_count", "candidatesTokenCount"
    )
    cached_tokens = min(
        input_tokens,
        _usage_counter(
            usage, "cached_content_token_count", "cachedContentTokenCount"
        ),
    )
    thought_tokens = _usage_counter(
        usage, "thoughts_token_count", "thoughtsTokenCount"
    )
    if not any((input_tokens, output_tokens, cached_tokens, thought_tokens)):
        return False

    path = Path(os.getenv("GEMINI_USAGE_PATH", "data/gemini_usage.json"))
    lock_path = path.with_suffix(path.suffix + ".lock")
    with lock_path.open("a+") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        if not path.is_file():
            raise GeminiBudgetExceeded("Gemini usage ledger disappeared after the API call.")
        with path.open("r", encoding="utf-8") as handle:
            raw = handle.read(MAX_LEDGER_BYTES + 1)
        if len(raw.encode("utf-8")) > MAX_LEDGER_BYTES or not raw.strip():
            raise GeminiBudgetExceeded("Gemini usage ledger is invalid after the API call.")
        try:
            data = _normalize_ledger(json.loads(raw))
        except (ValueError, UnicodeDecodeError) as error:
            raise GeminiBudgetExceeded(
                "Gemini usage ledger is invalid after the API call."
            ) from error

        site = data["sites"].setdefault(site_id, {"days": {}, "months": {}})
        buckets = (
            data["days"].setdefault(day, _empty_bucket()),
            data["months"].setdefault(month, _empty_bucket()),
            site["days"].setdefault(day, _empty_bucket()),
            site["months"].setdefault(month, _empty_bucket()),
        )
        for bucket in buckets:
            bucket["input_tokens"] += input_tokens
            bucket["output_tokens"] += output_tokens
            bucket["cached_input_tokens"] += cached_tokens
            bucket["thought_tokens"] += thought_tokens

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
                mode="w",
                encoding="utf-8",
                dir=path.parent,
                prefix=f".{path.name}.",
                suffix=".tmp",
                delete=False,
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
    return True
