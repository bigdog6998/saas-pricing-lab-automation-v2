from copy import deepcopy
import hashlib
from datetime import datetime, timedelta, timezone

import pytest

from src.pipeline_contract import REQUIRED_GATES, aggregate_gate_results, make_gate_result
from src.scheduled_release_calendar import (
    append_release_article,
    build_release_calendar,
    confirm_slot_published,
    confirm_slot_scheduled,
    move_pending_slots_forward,
    validate_release_calendar,
)


def articles():
    return [
        {
            "topic_id": f"topic-{index:03d}",
            "title": f"Pricing guide {index}",
            "article": {
                "title": f"Pricing guide {index}",
                "article": f"<p>Verified article content {index}</p>",
            },
            "quality": {
                "passed": True,
                "errors": [],
                "warnings": [],
                "unsupported_numbers": [],
                "unsupported_claim_phrases": [],
                "missing_evidence_sections": [],
                "duplicate_article_ids": [],
                "article_sha256": hashlib.sha256(
                    f"Pricing guide {index}".encode("utf-8")
                    + b"\0"
                    + f"<p>Verified article content {index}</p>".encode("utf-8")
                ).hexdigest(),
                "pipeline_contract_id": "a" * 64,
                "gate_report": aggregate_gate_results(
                    [make_gate_result(name, "PASS", required=True) for name in REQUIRED_GATES]
                ),
            },
            "pipeline_contract": {"contract_id": "a" * 64},
            "approved_for_review": True,
            "article_sha256": hashlib.sha256(
                f"Pricing guide {index}".encode("utf-8")
                + b"\0"
                + f"<p>Verified article content {index}</p>".encode("utf-8")
            ).hexdigest(),
        }
        for index in range(120)
    ]


def start_time():
    return datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=2)


def test_builds_exactly_120_slots_over_30_days_at_six_hour_intervals():
    start = start_time()
    calendar = build_release_calendar(articles(), start)
    assert calendar["slot_count"] == 120
    assert len(calendar["slots"]) == 120
    assert calendar["starts_at"] == start.isoformat().replace("+00:00", "Z")
    assert calendar["ends_at"] == (start + timedelta(days=30)).isoformat().replace("+00:00", "Z")
    assert calendar["slots"][0]["release_at"] == start.isoformat().replace("+00:00", "Z")
    assert calendar["slots"][-1]["release_at"] == (start + timedelta(hours=714)).isoformat().replace("+00:00", "Z")
    assert all(slot["status"] == "pending" for slot in calendar["slots"])
    assert validate_release_calendar(calendar) is True


def test_accepts_a_shorter_calendar_after_article_skips_and_rejects_more_than_120():
    start = start_time()
    calendar = build_release_calendar(articles()[:-1], start)
    assert calendar["slot_count"] == 119
    assert len(calendar["slots"]) == 119
    assert calendar["slots"][-1]["release_at"] == (start + timedelta(hours=708)).isoformat().replace("+00:00", "Z")
    assert calendar["ends_at"] == (start + timedelta(days=30)).isoformat().replace("+00:00", "Z")
    assert validate_release_calendar(calendar) is True
    with pytest.raises(ValueError, match="between 1 and 120"):
        build_release_calendar(articles() + [articles()[0]], start)


def test_rejects_duplicate_topic_and_unapproved_article():
    items = articles()
    items[1]["topic_id"] = items[0]["topic_id"]
    with pytest.raises(ValueError, match="distinct"):
        build_release_calendar(items, start_time())

    items = articles()
    items[0]["approved_for_review"] = False
    with pytest.raises(ValueError, match="passing, versioned pipeline quality"):
        build_release_calendar(items, start_time())

    items = articles()
    items[0]["quality"]["passed"] = False
    with pytest.raises(ValueError, match="passing, versioned"):
        build_release_calendar(items, start_time())

    items = articles()
    items[0]["quality"]["gate_report"]["passed"] = False
    with pytest.raises(ValueError, match="incomplete or inconsistent gate results"):
        build_release_calendar(items, start_time())

    items = articles()
    items[0]["pipeline_contract"]["contract_id"] = "b" * 64
    with pytest.raises(ValueError, match="stale pipeline contract"):
        build_release_calendar(items, start_time())

    items = articles()
    items[0]["article"]["article"] += " altered after approval"
    with pytest.raises(ValueError, match="hash does not match"):
        build_release_calendar(items, start_time())


@pytest.mark.parametrize(
    "start",
    [
        datetime.now() + timedelta(days=2),
        datetime.now(timezone(timedelta(hours=1))) + timedelta(days=2),
        datetime.now(timezone.utc) - timedelta(minutes=1),
    ],
)
def test_rejects_naive_non_utc_or_past_start(start):
    with pytest.raises(ValueError):
        build_release_calendar(articles(), start)


def test_schedule_confirmation_requires_exact_slot_time_and_is_idempotent():
    calendar = build_release_calendar(articles(), start_time())
    slot = calendar["slots"][0]
    planned = datetime.fromisoformat(slot["release_at"].replace("Z", "+00:00"))
    with pytest.raises(ValueError, match="does not match"):
        confirm_slot_scheduled(calendar, slot["slot_id"], 501, planned + timedelta(minutes=1))

    confirm_slot_scheduled(calendar, slot["slot_id"], 501, planned)
    confirm_slot_scheduled(calendar, slot["slot_id"], 501, planned)
    assert slot["status"] == "scheduled"
    assert slot["wordpress_post_id"] == 501


def test_same_wordpress_post_cannot_be_assigned_to_two_slots():
    calendar = build_release_calendar(articles(), start_time())
    first, second = calendar["slots"][:2]
    first_time = datetime.fromisoformat(first["release_at"].replace("Z", "+00:00"))
    second_time = datetime.fromisoformat(second["release_at"].replace("Z", "+00:00"))
    confirm_slot_scheduled(calendar, first["slot_id"], 501, first_time)
    with pytest.raises(ValueError, match="already assigned"):
        confirm_slot_scheduled(calendar, second["slot_id"], 501, second_time)


def test_slot_is_published_only_after_wordpress_readback_confirms_publish():
    calendar = build_release_calendar(articles(), start_time())
    slot = calendar["slots"][0]
    planned = datetime.fromisoformat(slot["release_at"].replace("Z", "+00:00"))
    confirm_slot_scheduled(calendar, slot["slot_id"], 501, planned)

    with pytest.raises(ValueError, match="status=publish"):
        confirm_slot_published(
            calendar, slot["slot_id"], 501, "future", planned + timedelta(minutes=1)
        )
    with pytest.raises(ValueError, match="before its scheduled release"):
        confirm_slot_published(
            calendar, slot["slot_id"], 501, "publish", planned - timedelta(seconds=1)
        )

    confirm_slot_published(
        calendar, slot["slot_id"], 501, "publish", planned + timedelta(minutes=2)
    )
    assert slot["status"] == "published"
    assert slot["published_at"] == (planned + timedelta(minutes=2)).isoformat().replace("+00:00", "Z")
    assert validate_release_calendar(calendar) is True


def test_calendar_validation_detects_tampered_slot_identity_or_article_hash():
    calendar = build_release_calendar(articles(), start_time())

    corrupted = deepcopy(calendar)
    corrupted["slots"][4]["slot_id"] = "005-another-topic"
    with pytest.raises(ValueError, match="identity"):
        validate_release_calendar(corrupted)

    corrupted = deepcopy(calendar)
    corrupted["slots"][4]["article_sha256"] = "not-a-hash"
    with pytest.raises(ValueError, match="content hash"):
        validate_release_calendar(corrupted)


def test_calendar_validation_detects_a_changed_release_interval():
    calendar = build_release_calendar(articles(), start_time())
    corrupted = deepcopy(calendar)
    corrupted["slots"][10]["release_at"] = (
        datetime.fromisoformat(corrupted["slots"][10]["release_at"].replace("Z", "+00:00"))
        - timedelta(minutes=1)
    ).isoformat().replace("+00:00", "Z")
    with pytest.raises(ValueError, match="at least six hours"):
        validate_release_calendar(corrupted)


def test_incremental_calendar_appends_one_article_at_next_six_hour_slot():
    items = articles()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    first_start = now + timedelta(hours=6)
    manifest = build_release_calendar([items[0]], first_start)

    updated = append_release_article(manifest, items[1], now=now)

    assert updated["slot_count"] == 2
    assert updated["starts_at"] == manifest["starts_at"]
    assert updated["slots"][1]["slot_number"] == 2
    assert updated["slots"][1]["slot_id"] == "002-topic-001"
    assert updated["slots"][1]["release_at"] == (
        first_start + timedelta(hours=6)
    ).isoformat().replace("+00:00", "Z")
    assert validate_release_calendar(updated) is True


def test_incremental_calendar_rejects_duplicate_and_moves_late_append_forward():
    items = articles()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    first_start = now + timedelta(hours=6)
    manifest = build_release_calendar([items[0]], first_start)

    with pytest.raises(ValueError, match="already present"):
        append_release_article(manifest, items[0], now=now)

    late_now = first_start + timedelta(hours=1)
    resumed = append_release_article(manifest, items[1], now=late_now)
    resumed_time = datetime.fromisoformat(
        resumed["slots"][1]["release_at"].replace("Z", "+00:00")
    )
    assert resumed_time == late_now + timedelta(hours=6)
    assert resumed_time - first_start > timedelta(hours=6)
    assert validate_release_calendar(resumed) is True


def test_expired_pending_slot_is_moved_forward_before_scheduling():
    items = articles()
    start = start_time()
    manifest = build_release_calendar(items[:2], start)
    late_now = start + timedelta(hours=1)

    updated = move_pending_slots_forward(manifest, items[0]["topic_id"], now=late_now)

    moved = datetime.fromisoformat(
        updated["slots"][0]["release_at"].replace("Z", "+00:00")
    )
    next_slot = datetime.fromisoformat(
        updated["slots"][1]["release_at"].replace("Z", "+00:00")
    )
    assert moved == late_now + timedelta(hours=6)
    assert next_slot == start + timedelta(hours=13)
    assert next_slot - moved == timedelta(hours=6)
    assert validate_release_calendar(updated) is True
