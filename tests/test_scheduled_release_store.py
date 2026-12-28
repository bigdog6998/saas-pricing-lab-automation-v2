import hashlib
from datetime import datetime, timedelta, timezone

import pytest

from src.pipeline_contract import REQUIRED_GATES, aggregate_gate_results, make_gate_result
from src.scheduled_release_calendar import build_release_calendar
from src.scheduled_release_store import load_release_calendar, save_release_calendar


def calendar():
    start = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=2)
    articles = []
    for index in range(120):
        title = f"Article {index}"
        content = f"Verified body {index}"
        digest = hashlib.sha256(
            title.encode("utf-8") + b"\\0" + content.encode("utf-8")
        ).hexdigest()
        quality = {
            "passed": True,
            "errors": [],
            "warnings": [],
            "unsupported_numbers": [],
            "unsupported_claim_phrases": [],
            "missing_evidence_sections": [],
            "duplicate_article_ids": [],
            "article_sha256": digest,
            "pipeline_contract_id": "a" * 64,
            "gate_report": aggregate_gate_results(
                [make_gate_result(name, "PASS", required=True) for name in REQUIRED_GATES]
            ),
        }
        articles.append({
            "topic_id": f"topic-{index:03d}",
            "title": title,
            "article": {"title": title, "article": content},
            "quality": quality,
            "pipeline_contract": {"contract_id": "a" * 64},
            "approved_for_review": True,
            "article_sha256": digest,
        })
    return build_release_calendar(articles, start)


def test_atomic_store_round_trip_and_revision_increments(tmp_path):
    path = tmp_path / "state" / "release-calendar.json"
    original = calendar()
    assert load_release_calendar(path) is None

    first = save_release_calendar(original, path, expected_revision=0)
    assert first["revision"] == 1
    assert load_release_calendar(path) == first

    second = save_release_calendar(first, path, expected_revision=1)
    assert second["revision"] == 2
    assert load_release_calendar(path) == second


def test_rejects_stale_revision_without_overwriting_newer_calendar(tmp_path):
    path = tmp_path / "release-calendar.json"
    first = save_release_calendar(calendar(), path, expected_revision=0)
    changed = dict(first)
    changed["audit_note"] = "new state"
    second = save_release_calendar(changed, path, expected_revision=1)

    stale = dict(first)
    stale["audit_note"] = "stale state"
    with pytest.raises(RuntimeError, match="changed since it was read"):
        save_release_calendar(stale, path, expected_revision=1)

    assert load_release_calendar(path) == second


def test_rejects_corrupt_or_oversized_calendar(tmp_path):
    path = tmp_path / "release-calendar.json"
    path.write_text("{not-json", encoding="utf-8")
    with pytest.raises(ValueError, match="could not be read"):
        load_release_calendar(path)

    path.write_bytes(b" " * 1_000_001)
    with pytest.raises(ValueError, match="exceeds the allowed size"):
        load_release_calendar(path)


def test_rejects_symlinked_calendar_path(tmp_path):
    target = tmp_path / "target.json"
    target.write_text("{}", encoding="utf-8")
    link = tmp_path / "calendar.json"
    link.symlink_to(target)
    with pytest.raises(ValueError, match="symbolic link"):
        load_release_calendar(link)
