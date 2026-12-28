"""Append-only, hash-chained audit log for topic idea lifecycle events."""
import hashlib
import json
import os
import tempfile
from pathlib import Path


DEFAULT_AUDIT_PATH = Path("data/topic_idea_audit.json")
# The rolling discovery workflow legitimately records thousands of events.
# Keep a firm ceiling, but leave enough headroom for multiple full cycles.
MAX_AUDIT_BYTES = 20_000_000
MAX_AUDIT_EVENTS = 100_000
ZERO_HASH = "0" * 64


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _event_hash(previous_hash, event):
    payload = (previous_hash + _canonical(event)).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def load_audit_log(path=DEFAULT_AUDIT_PATH):
    target = Path(path)
    if not target.exists():
        return {"version": 1, "events": []}
    if target.is_symlink():
        raise ValueError("Topic idea audit path must not be a symbolic link.")
    raw = target.read_bytes()
    if len(raw) > MAX_AUDIT_BYTES:
        raise ValueError("Topic idea audit log exceeds its file-size limit.")
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError("Topic idea audit log is invalid JSON.") from error
    if not isinstance(parsed, dict) or set(parsed) != {"version", "events"} or parsed["version"] != 1:
        raise ValueError("Topic idea audit log has an invalid structure.")
    events = parsed["events"]
    if not isinstance(events, list) or len(events) > MAX_AUDIT_EVENTS:
        raise ValueError("Topic idea audit log exceeds its event limit.")
    previous = ZERO_HASH
    for item in events:
        if not isinstance(item, dict) or set(item) != {"event", "previous_hash", "event_hash"}:
            raise ValueError("Topic idea audit event has an invalid structure.")
        if item["previous_hash"] != previous or item["event_hash"] != _event_hash(previous, item["event"]):
            raise ValueError("Topic idea audit hash chain is invalid.")
        previous = item["event_hash"]
    return parsed


def append_audit_events(events, path=DEFAULT_AUDIT_PATH):
    """Append a batch in one verified read and one atomic write."""
    if not isinstance(events, (list, tuple)) or not events:
        raise ValueError("A non-empty list of audit event objects is required.")
    encoded_events = []
    for event in events:
        if not isinstance(event, dict) or not event:
            raise ValueError("A non-empty audit event object is required.")
        encoded_events.append(json.loads(_canonical(event)))

    current = load_audit_log(path)
    if len(current["events"]) + len(encoded_events) > MAX_AUDIT_EVENTS:
        raise ValueError("Topic idea audit log reached its event limit.")

    records = list(current["events"])
    previous = records[-1]["event_hash"] if records else ZERO_HASH
    for event in encoded_events:
        record = {
            "event": event,
            "previous_hash": previous,
            "event_hash": _event_hash(previous, event),
        }
        records.append(record)
        previous = record["event_hash"]

    updated = {"version": 1, "events": records}
    encoded = (json.dumps(updated, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")
    if len(encoded) > MAX_AUDIT_BYTES:
        raise ValueError("Topic idea audit log exceeds its file-size limit.")

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink():
        raise ValueError("Topic idea audit path must not be a symbolic link.")
    descriptor, temporary = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent)
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return updated


def append_audit_event(event, path=DEFAULT_AUDIT_PATH):
    """Compatibility wrapper for callers that append a single event."""
    return append_audit_events([event], path)


def verify_audit_log(path=DEFAULT_AUDIT_PATH):
    return load_audit_log(path)
