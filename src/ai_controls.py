"""Emergency stop and shared, site-attributed Gemini usage controls."""
import fcntl
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

MAX_LEDGER_BYTES = 1_000_000
# Four article runs/day x 20 expected request attempts/run, plus 25% headroom.
MAX_REQUESTS_PER_DAY = 100
MAX_REQUESTS_PER_MONTH = 3_100  # 100/day x 31 days
# Estimated 1.6M prompt characters/run x four runs/day, plus 25% headroom.
MAX_INPUT_CHARS_PER_REQUEST = 2_500_000
MAX_INPUT_CHARS_PER_DAY = 8_000_000
MAX_INPUT_CHARS_PER_MONTH = 248_000_000  # 8M/day x 31 days
DEFAULT_SITE_ID = "saas-pricing-lab"
SITE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


def _reject_symlinked_path_components(path, description):
    """Reject existing symlink components before reading or writing the usage ledger."""
    absolute = Path(os.path.abspath(os.fspath(path)))
    current = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        current = current / part
        if current.is_symlink():
            raise GeminiBudgetExceeded(
                f"{description} must not contain a symbolic link."
            )
    return absolute


def _reject_json_constant(value):
    raise ValueError(f"Invalid JSON constant: {value}")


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
    return {"requests": 0, "input_chars": 0}


def _assert_bucket_capacity(bucket, size, label, request_limit, character_limit):
    """Fail closed before reserving a request that would exceed any usage cap."""
    if bucket["requests"] >= request_limit:
        raise GeminiBudgetExceeded(
            f"Gemini {label} request limit reached ({request_limit})."
        )
    if bucket["input_chars"] + size > character_limit:
        raise GeminiBudgetExceeded(
            f"Gemini {label} input-character limit would be exceeded ({character_limit})."
        )


def _validate_bucket(bucket):
    if not isinstance(bucket, dict) or any(
        not isinstance(bucket.get(key, 0), int)
        or isinstance(bucket.get(key, 0), bool)
        or bucket.get(key, 0) < 0
        for key in ("requests", "input_chars")
    ):
        raise GeminiBudgetExceeded("Gemini usage counters are invalid.")
    return {"requests": bucket.get("requests", 0), "input_chars": bucket.get("input_chars", 0)}


def _validate_period_buckets(values, date_format, label):
    normalized = {}
    for key, bucket in values.items():
        if not isinstance(key, str):
            raise GeminiBudgetExceeded(f"Gemini {label} usage key is invalid.")
        expected_pattern = r"^\d{4}-\d{2}-\d{2}$" if date_format == "%Y-%m-%d" else r"^\d{4}-\d{2}$"
        if not re.fullmatch(expected_pattern, key):
            raise GeminiBudgetExceeded(f"Gemini {label} usage key is invalid.")
        try:
            datetime.strptime(key, date_format)
        except ValueError as error:
            raise GeminiBudgetExceeded(f"Gemini {label} usage key is invalid.") from error
        normalized[key] = _validate_bucket(bucket)
    return normalized


def _normalize_ledger(data):
    """Migrate legacy v1 ledgers in memory without discarding aggregate history."""
    if (
        not isinstance(data, dict)
        or isinstance(data.get("version"), bool)
        or data.get("version") not in (1, 2)
    ):
        raise GeminiBudgetExceeded("Gemini usage ledger is invalid; refusing API calls.")
    if not isinstance(data.get("days"), dict) or not isinstance(data.get("months"), dict):
        raise GeminiBudgetExceeded("Gemini usage ledger is invalid; refusing API calls.")
    days = _validate_period_buckets(data["days"], "%Y-%m-%d", "daily")
    months = _validate_period_buckets(data["months"], "%Y-%m", "monthly")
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
            "days": _validate_period_buckets(
                record.get("days", {}), "%Y-%m-%d", "per-site daily"
            ),
            "months": _validate_period_buckets(
                record.get("months", {}), "%Y-%m", "per-site monthly"
            ),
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
    size = len(prompt)
    if size > MAX_INPUT_CHARS_PER_REQUEST:
        raise GeminiBudgetExceeded(
            f"Gemini request exceeds the per-request input-character limit ({MAX_INPUT_CHARS_PER_REQUEST})."
        )
    path = _reject_symlinked_path_components(
        os.getenv("GEMINI_USAGE_PATH", "data/gemini_usage.json"),
        "Gemini usage ledger path",
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path = _reject_symlinked_path_components(path, "Gemini usage ledger path")
    lock_path = _reject_symlinked_path_components(
        path.with_suffix(path.suffix + ".lock"),
        "Gemini usage lock path",
    )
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
            data = _normalize_ledger(
                json.loads(raw, parse_constant=_reject_json_constant)
            )
        except (ValueError, UnicodeDecodeError, RecursionError) as error:
            raise GeminiBudgetExceeded("Gemini usage ledger is invalid; refusing API calls.") from error

        daily = data["days"].get(day, _empty_bucket())
        monthly = data["months"].get(month, _empty_bucket())
        site = data["sites"].setdefault(site_id, {"days": {}, "months": {}})
        site_daily = site["days"].get(day, _empty_bucket())
        site_monthly = site["months"].get(month, _empty_bucket())
        _assert_bucket_capacity(
            daily, size, "global daily",
            MAX_REQUESTS_PER_DAY, MAX_INPUT_CHARS_PER_DAY,
        )
        _assert_bucket_capacity(
            monthly, size, "global monthly",
            MAX_REQUESTS_PER_MONTH, MAX_INPUT_CHARS_PER_MONTH,
        )
        _assert_bucket_capacity(
            site_daily, size, "per-site daily",
            MAX_REQUESTS_PER_DAY, MAX_INPUT_CHARS_PER_DAY,
        )
        _assert_bucket_capacity(
            site_monthly, size, "per-site monthly",
            MAX_REQUESTS_PER_MONTH, MAX_INPUT_CHARS_PER_MONTH,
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
