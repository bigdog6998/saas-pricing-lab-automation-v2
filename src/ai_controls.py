"""Emergency stop and bounded Gemini usage controls."""
import fcntl
import json
import os
from datetime import datetime, timezone
from pathlib import Path

MAX_LEDGER_BYTES = 250_000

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

def reserve_gemini_request(model, prompt):
    """Reserve one request attempt before network I/O; retries count separately."""
    assert_not_stopped()
    if not isinstance(model, str) or not model.strip() or not isinstance(prompt, str):
        raise ValueError("Gemini request metadata is invalid.")
    now = datetime.now(timezone.utc)
    day, month = now.strftime("%Y-%m-%d"), now.strftime("%Y-%m")
    caps = (
        _limit("GEMINI_MAX_REQUESTS_PER_DAY", 160, 500),
        _limit("GEMINI_MAX_REQUESTS_PER_MONTH", 3200, 5000),
        _limit("GEMINI_MAX_INPUT_CHARS_PER_DAY", 200000, 5000000),
        _limit("GEMINI_MAX_INPUT_CHARS_PER_MONTH", 1000000, 50000000),
    )
    path = Path(os.getenv("GEMINI_USAGE_PATH", "data/gemini_usage.json"))
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(path.suffix + ".lock").open("a+") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        if not path.is_file():
            raise GeminiBudgetExceeded(
                "Gemini usage ledger is missing; refusing API calls until its history is restored or explicitly initialized."
            )
        with path.open("r+", encoding="utf-8") as handle:
            raw = handle.read(MAX_LEDGER_BYTES + 1)
            if len(raw) > MAX_LEDGER_BYTES:
                raise GeminiBudgetExceeded("Gemini usage ledger exceeds its size limit.")
            if not raw.strip():
                raise GeminiBudgetExceeded("Gemini usage ledger is empty; refusing API calls.")
            try:
                data = json.loads(raw)
            except (ValueError, UnicodeDecodeError) as error:
                raise GeminiBudgetExceeded("Gemini usage ledger is invalid; refusing API calls.") from error
            if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("days"), dict) or not isinstance(data.get("months"), dict):
                raise GeminiBudgetExceeded("Gemini usage ledger is invalid; refusing API calls.")
            daily = data["days"].get(day, {"requests": 0, "input_chars": 0})
            monthly = data["months"].get(month, {"requests": 0, "input_chars": 0})
            for bucket in (daily, monthly):
                if not isinstance(bucket, dict) or any(
                    not isinstance(bucket.get(key, 0), int)
                    or isinstance(bucket.get(key, 0), bool)
                    or bucket.get(key, 0) < 0
                    for key in ("requests", "input_chars")
                ):
                    raise GeminiBudgetExceeded("Gemini usage counters are invalid.")
            size = len(prompt)
            if daily["requests"] + 1 > caps[0] or daily["input_chars"] + size > caps[2]:
                raise GeminiBudgetExceeded("Daily Gemini usage budget reached.")
            if monthly["requests"] + 1 > caps[1] or monthly["input_chars"] + size > caps[3]:
                raise GeminiBudgetExceeded("Monthly Gemini usage budget reached.")
            data["days"][day] = {"requests": daily["requests"] + 1, "input_chars": daily["input_chars"] + size}
            data["months"][month] = {"requests": monthly["requests"] + 1, "input_chars": monthly["input_chars"] + size}
            data["days"] = dict(sorted(data["days"].items())[-45:])
            data["months"] = dict(sorted(data["months"].items())[-15:])
            payload = json.dumps(data, separators=(",", ":"), allow_nan=False)
            if len(payload.encode("utf-8")) > MAX_LEDGER_BYTES:
                raise GeminiBudgetExceeded("Gemini usage ledger would exceed its size limit.")
            handle.seek(0)
            handle.truncate()
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
    return {"day": day, "month": month, "input_chars": len(prompt), "model": model[:80]}
