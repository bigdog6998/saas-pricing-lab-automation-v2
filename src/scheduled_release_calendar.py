"""Incremental six-hour release calendar for verified article payloads.

Planning only: this module makes no model or WordPress requests. Articles must
pass the complete quality/evidence contract before they can be appended.
Slots are never less than six hours apart; a resumed run may extend the nominal
30-day window rather than backdate a post.
"""
import hashlib
import re
from datetime import datetime, timedelta, timezone


RELEASE_INTERVAL_HOURS = 6
RELEASE_WINDOW_DAYS = 30
RELEASE_SLOT_COUNT = 120


def _utc_datetime(value, field_name):
    if not isinstance(value, datetime):
        raise ValueError(f"{field_name} must be a timezone-aware UTC datetime.")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must include a timezone.")
    if value.utcoffset().total_seconds() != 0:
        raise ValueError(f"{field_name} must be expressed in UTC.")
    return value.astimezone(timezone.utc).replace(microsecond=0)


def _article_digest(title, content):
    return hashlib.sha256(
        title.encode("utf-8") + b"\0" + content.encode("utf-8")
    ).hexdigest()


def build_release_calendar(articles, start_at):
    """Build up to 120 six-hour UTC slots from reviewed articles."""
    start = _utc_datetime(start_at, "Release start")
    if start <= datetime.now(timezone.utc).replace(microsecond=0):
        raise ValueError("Release start must be in the future.")
    if not isinstance(articles, list) or not 1 <= len(articles) <= RELEASE_SLOT_COUNT:
        raise ValueError("The 30-day calendar requires between 1 and 120 reviewed articles.")

    seen_topics = set()
    slots = []
    for index, article in enumerate(articles):
        if not isinstance(article, dict):
            raise ValueError("Every calendar article must be an object.")
        topic_id = article.get("topic_id")
        article_record = article.get("article")
        quality = article.get("quality")
        pipeline_contract = article.get("pipeline_contract")
        title = article.get("title")
        content = article_record.get("article") if isinstance(article_record, dict) else None
        if (
            not isinstance(topic_id, str)
            or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", topic_id)
            or topic_id in seen_topics
        ):
            raise ValueError("Calendar article topic IDs must be valid and distinct.")
        if (
            not isinstance(title, str) or not title.strip() or title != title.strip() or len(title) > 300
            or not isinstance(article_record, dict)
            or article_record.get("title") != title
            or not isinstance(content, str) or not content.strip() or len(content) > 100_000
        ):
            raise ValueError("Calendar article title or content is invalid.")
        if (
            article.get("approved_for_review") is not True
            or not isinstance(quality, dict)
            or quality.get("passed") is not True
            or not isinstance(pipeline_contract, dict)
            or not isinstance(pipeline_contract.get("contract_id"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", pipeline_contract["contract_id"])
        ):
            raise ValueError("Every calendar article must carry a passing, versioned pipeline quality report.")
        seen_topics.add(topic_id)
        release_at = start + timedelta(hours=RELEASE_INTERVAL_HOURS * index)
        digest = _article_digest(title, content)
        if article.get("article_sha256") != digest:
            raise ValueError("Pipeline article content hash does not match its approved payload.")
        from .article_pipeline import validate_quality_result
        validate_quality_result(
            quality,
            expected_contract_id=pipeline_contract["contract_id"],
            expected_article_sha256=digest,
        )
        slots.append({
            "slot_number": index + 1,
            "slot_id": f"{index + 1:03d}-{topic_id}",
            "topic_id": topic_id,
            "title": title.strip(),
            "article_sha256": digest,
            "release_at": release_at.isoformat().replace("+00:00", "Z"),
            "status": "pending",
            "wordpress_post_id": None,
            "published_at": None,
        })

    manifest = {
        "version": 1,
        "window_days": RELEASE_WINDOW_DAYS,
        "interval_hours": RELEASE_INTERVAL_HOURS,
        "slot_count": len(slots),
        "starts_at": start.isoformat().replace("+00:00", "Z"),
        "ends_at": (start + timedelta(days=RELEASE_WINDOW_DAYS)).isoformat().replace("+00:00", "Z"),
        "slots": slots,
    }
    validate_release_calendar(manifest)
    return manifest



def append_release_article(manifest, article, now=None):
    """Append one newly reviewed article at the next six-hour future slot."""
    current = now or datetime.now(timezone.utc)
    current = _utc_datetime(current, "Scheduler clock")

    if manifest is None:
        return build_release_calendar(
            [article],
            current.replace(microsecond=0) + timedelta(hours=RELEASE_INTERVAL_HOURS),
        )

    validate_release_calendar(manifest)
    if manifest["slot_count"] >= RELEASE_SLOT_COUNT:
        raise ValueError("The 120-slot release calendar is already full.")

    topic_id = article.get("topic_id") if isinstance(article, dict) else None
    if any(slot["topic_id"] == topic_id for slot in manifest["slots"]):
        raise ValueError("The article is already present in the release calendar.")

    start = _utc_datetime(
        datetime.fromisoformat(manifest["starts_at"].replace("Z", "+00:00")),
        "Release start",
    )
    planned_next_release = start + timedelta(
        hours=RELEASE_INTERVAL_HOURS * manifest["slot_count"]
    )
    next_release = max(
        planned_next_release,
        current + timedelta(hours=RELEASE_INTERVAL_HOURS),
    )

    one_slot = build_release_calendar([article], next_release)
    slot = one_slot["slots"][0]
    slot_number = manifest["slot_count"] + 1
    slot["slot_number"] = slot_number
    slot["slot_id"] = f"{slot_number:03d}-{topic_id}"

    updated = dict(manifest)
    updated["slots"] = list(manifest["slots"]) + [slot]
    updated["slot_count"] = slot_number
    # If a run resumes after a long pause, preserve the six-hour minimum
    # spacing and extend the outer window rather than backdating a post.
    capacity_end = next_release + timedelta(
        hours=RELEASE_INTERVAL_HOURS * (RELEASE_SLOT_COUNT - slot_number + 1)
    )
    existing_end = _utc_datetime(
        datetime.fromisoformat(manifest["ends_at"].replace("Z", "+00:00")),
        "Release end",
    )
    updated["ends_at"] = max(existing_end, capacity_end).isoformat().replace("+00:00", "Z")
    validate_release_calendar(updated)
    return updated


def move_pending_slots_forward(manifest, topic_id, now=None):
    """Move an expired pending slot and later pending slots forward safely."""
    validate_release_calendar(manifest)
    current = _utc_datetime(now or datetime.now(timezone.utc), "Scheduler clock")
    slots = [dict(slot) for slot in manifest["slots"]]
    index = next(
        (position for position, slot in enumerate(slots) if slot["topic_id"] == topic_id),
        None,
    )
    if index is None:
        raise ValueError("The topic is not present in the saved release calendar.")
    if slots[index]["status"] != "pending":
        return manifest

    start = _utc_datetime(
        datetime.fromisoformat(manifest["starts_at"].replace("Z", "+00:00")),
        "Release start",
    )
    slot_time = _utc_datetime(
        datetime.fromisoformat(slots[index]["release_at"].replace("Z", "+00:00")),
        "Pending slot release",
    )
    if slot_time > current:
        return manifest

    previous_release = (
        start if index == 0
        else _utc_datetime(
            datetime.fromisoformat(slots[index - 1]["release_at"].replace("Z", "+00:00")),
            "Previous slot release",
        )
    )
    new_release = max(
        current + timedelta(hours=RELEASE_INTERVAL_HOURS),
        previous_release + timedelta(hours=RELEASE_INTERVAL_HOURS),
    )
    shift = new_release - slot_time

    for pending_slot in slots[index:]:
        if pending_slot["status"] != "pending":
            raise ValueError("Cannot move a pending slot past a later confirmed WordPress post.")
        old_time = _utc_datetime(
            datetime.fromisoformat(pending_slot["release_at"].replace("Z", "+00:00")),
            "Pending slot release",
        )
        pending_slot["release_at"] = (old_time + shift).isoformat().replace("+00:00", "Z")

    updated = dict(manifest)
    updated["slots"] = slots
    last_release = _utc_datetime(
        datetime.fromisoformat(slots[-1]["release_at"].replace("Z", "+00:00")),
        "Last slot release",
    )
    capacity_end = last_release + timedelta(
        hours=RELEASE_INTERVAL_HOURS * (RELEASE_SLOT_COUNT - manifest["slot_count"] + 1)
    )
    existing_end = _utc_datetime(
        datetime.fromisoformat(manifest["ends_at"].replace("Z", "+00:00")),
        "Release end",
    )
    updated["ends_at"] = max(existing_end, capacity_end).isoformat().replace("+00:00", "Z")
    validate_release_calendar(updated)
    return updated

def validate_release_calendar(manifest):
    """Validate the immutable plan and its minimum six-hour spacing."""
    if not isinstance(manifest, dict):
        raise ValueError("Release calendar must be an object.")
    if (
        manifest.get("version") != 1
        or manifest.get("window_days") != RELEASE_WINDOW_DAYS
        or manifest.get("interval_hours") != RELEASE_INTERVAL_HOURS
        or isinstance(manifest.get("slot_count"), bool)
        or not isinstance(manifest.get("slot_count"), int)
        or not 1 <= manifest.get("slot_count") <= RELEASE_SLOT_COUNT
        or not isinstance(manifest.get("slots"), list)
        or len(manifest["slots"]) != manifest.get("slot_count")
    ):
        raise ValueError("Release calendar must contain exactly 120 six-hour slots over 30 days.")
    start = _utc_datetime(
        datetime.fromisoformat(manifest["starts_at"].replace("Z", "+00:00")),
        "Release start",
    )
    expected_end = start + timedelta(days=RELEASE_WINDOW_DAYS)
    end = _utc_datetime(
        datetime.fromisoformat(manifest["ends_at"].replace("Z", "+00:00")),
        "Release end",
    )
    if end < expected_end:
        raise ValueError("Release calendar end cannot be shorter than its 30-day window.")

    topics = set()
    post_ids = set()
    previous_release = None
    for index, slot in enumerate(manifest["slots"]):
        if not isinstance(slot, dict) or slot.get("slot_number") != index + 1:
            raise ValueError("Release slots must be ordered and numbered without gaps.")
        topic_id = slot.get("topic_id")
        if (
            not isinstance(topic_id, str)
            or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", topic_id)
            or topic_id in topics
        ):
            raise ValueError("Release slots must use valid, distinct topic IDs.")
        if slot.get("slot_id") != f"{index + 1:03d}-{topic_id}":
            raise ValueError("Release slot identity does not match its ordered topic.")
        if (
            not isinstance(slot.get("title"), str)
            or not slot["title"].strip()
            or slot["title"] != slot["title"].strip()
            or len(slot["title"]) > 300
            or not isinstance(slot.get("article_sha256"), str)
            or re.fullmatch(r"[0-9a-f]{64}", slot["article_sha256"]) is None
        ):
            raise ValueError("Release slot article identity or content hash is invalid.")
        topics.add(topic_id)
        actual_time = _utc_datetime(
            datetime.fromisoformat(slot["release_at"].replace("Z", "+00:00")),
            "Slot release",
        )
        minimum_time = (
            start if previous_release is None
            else previous_release + timedelta(hours=RELEASE_INTERVAL_HOURS)
        )
        if actual_time < minimum_time or actual_time >= end:
            raise ValueError("Release slots must remain future-ordered with at least six hours between posts and inside the release window.")
        previous_release = actual_time
        if slot.get("status") not in {"pending", "scheduled", "published"}:
            raise ValueError("Release slot has an unsupported state.")
        post_id = slot.get("wordpress_post_id")
        if slot["status"] == "pending":
            if post_id is not None or slot.get("published_at") is not None:
                raise ValueError("Pending slots cannot contain WordPress confirmations.")
        else:
            if not isinstance(post_id, int) or isinstance(post_id, bool) or post_id <= 0:
                raise ValueError("Scheduled slots require a confirmed WordPress post ID.")
            if post_id in post_ids:
                raise ValueError("A WordPress post cannot be assigned to multiple release slots.")
            post_ids.add(post_id)
            if slot["status"] == "scheduled" and slot.get("published_at") is not None:
                raise ValueError("A scheduled slot cannot claim a publication time.")
            if slot["status"] == "published":
                published_at = slot.get("published_at")
                if not isinstance(published_at, str):
                    raise ValueError("Published slots require a verified publication timestamp.")
                _utc_datetime(
                    datetime.fromisoformat(published_at.replace("Z", "+00:00")),
                    "Publication time",
                )
    return True


def confirm_slot_scheduled(manifest, slot_id, wordpress_post_id, confirmed_release_at):
    """Record a WordPress future-post confirmation only for its exact planned slot."""
    validate_release_calendar(manifest)
    if not isinstance(wordpress_post_id, int) or isinstance(wordpress_post_id, bool) or wordpress_post_id <= 0:
        raise ValueError("A positive confirmed WordPress post ID is required.")
    confirmed_time = _utc_datetime(confirmed_release_at, "Confirmed WordPress release")
    slot = next((item for item in manifest["slots"] if item["slot_id"] == slot_id), None)
    if slot is None:
        raise ValueError("Unknown release slot.")
    planned_time = _utc_datetime(
        datetime.fromisoformat(slot["release_at"].replace("Z", "+00:00")),
        "Planned release",
    )
    if confirmed_time != planned_time:
        raise ValueError("WordPress release time does not match the planned slot.")
    if slot["status"] == "scheduled":
        if slot["wordpress_post_id"] != wordpress_post_id:
            raise ValueError("Release slot is already assigned to a different WordPress post.")
        return manifest
    if slot["status"] != "pending":
        raise ValueError("A published slot cannot be scheduled again.")
    if any(
        item.get("wordpress_post_id") == wordpress_post_id
        for item in manifest["slots"]
    ):
        raise ValueError("WordPress post is already assigned to another release slot.")
    slot["wordpress_post_id"] = wordpress_post_id
    slot["status"] = "scheduled"
    validate_release_calendar(manifest)
    return manifest


def confirm_slot_published(manifest, slot_id, wordpress_post_id, observed_status, published_at):
    """Mark published only after a read-back explicitly reports WordPress status=publish."""
    validate_release_calendar(manifest)
    if observed_status != "publish":
        raise ValueError("Publication requires WordPress read-back status=publish.")
    published_time = _utc_datetime(published_at, "Observed publication time")
    slot = next((item for item in manifest["slots"] if item["slot_id"] == slot_id), None)
    if slot is None or slot["status"] != "scheduled":
        raise ValueError("Only a confirmed scheduled slot can become published.")
    if slot["wordpress_post_id"] != wordpress_post_id:
        raise ValueError("WordPress post ID does not match the scheduled slot.")
    planned_time = _utc_datetime(
        datetime.fromisoformat(slot["release_at"].replace("Z", "+00:00")),
        "Planned release",
    )
    if published_time < planned_time:
        raise ValueError("WordPress publication was observed before its scheduled release.")
    slot["status"] = "published"
    slot["published_at"] = published_time.isoformat().replace("+00:00", "Z")
    validate_release_calendar(manifest)
    return manifest
