import json
import pytest

from src.topic_idea_audit import append_audit_event, load_audit_log, verify_audit_log


def test_audit_log_appends_and_verifies_hash_chain(tmp_path):
    path = tmp_path / "data" / "audit.json"
    first = append_audit_event({"event_type": "idea_added", "idea_id": "alpha"}, path)
    second = append_audit_event({"event_type": "idea_held", "idea_id": "alpha"}, path)
    assert len(first["events"]) == 1
    assert len(second["events"]) == 2
    assert second["events"][1]["previous_hash"] == second["events"][0]["event_hash"]
    assert verify_audit_log(path) == second


def test_audit_log_detects_tampering(tmp_path):
    path = tmp_path / "audit.json"
    append_audit_event({"event_type": "idea_added"}, path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["events"][0]["event"]["event_type"] = "idea_deleted"
    path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError, match="hash chain"):
        load_audit_log(path)


def test_audit_log_rejects_invalid_event(tmp_path):
    with pytest.raises(ValueError, match="event object"):
        append_audit_event([], tmp_path / "audit.json")


def test_audit_log_compacts_existing_pretty_history_when_appending(tmp_path):
    path = tmp_path / "audit.json"
    append_audit_event({"event_type": "idea_added", "idea_id": "alpha"}, path)
    append_audit_event({"event_type": "idea_held", "idea_id": "alpha"}, path)

    # Existing repositories contain indented JSON. Appending should rewrite the
    # same verified events compactly, without changing the hash chain.
    pretty = json.dumps(load_audit_log(path), indent=2, ensure_ascii=False) + "\\n"
    path.write_text(pretty, encoding="utf-8")
    pretty_size = path.stat().st_size

    updated = append_audit_event(
        {"event_type": "idea_source_verification_failed", "idea_id": "alpha"},
        path,
    )

    assert path.stat().st_size < pretty_size
    assert len(updated["events"]) == 3
    assert verify_audit_log(path) == updated
