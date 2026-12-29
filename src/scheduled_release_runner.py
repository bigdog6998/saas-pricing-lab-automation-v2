"""Owner-approved 120-article generation and six-hour WordPress scheduler.

Preflight is read-only and free. A live run first generates or recovers all 120
quality-approved articles, persists the exact release calendar, then schedules
future WordPress posts. It never publishes immediately or weakens article gates.
"""
import argparse
import hashlib
import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import job_runner
from .article_pipeline import validate_quality_result
from .diagnostics import run_diagnostics
from .pipeline_contract import DEFAULT_WORD_TARGET, build_pipeline_contract
from .progress_store import get_topic_progress, load_progress
from .scheduled_release_calendar import (
    append_release_article,
    build_release_calendar,
    confirm_slot_scheduled,
    validate_release_calendar,
)
from .topic_manager import load_topics
from .scheduled_release_store import (
    DEFAULT_SCHEDULE_PATH,
    load_release_calendar,
    save_release_calendar,
)
from .wordpress_scheduled_production_client import WordPressScheduledProductionClient


TARGET_ARTICLES = 120
MAX_QUEUE_IDEAS = 1000
MINIMUM_LIVE_QUEUE_IDEAS = 1
MAX_GENERATION_RUNTIME_SECONDS = 19_800
MAX_CONTINUATION_DEPTH = 11
SCHEDULE_APPROVAL_TOKEN = "APPROVE_1000_IDEA_120_ARTICLE_RELEASE"
PROGRESS_PATH = Path("data/progress.json")
LEDGER_PATH = Path("data/gemini_usage.json")
QUEUE_PATH = Path("config/article_jobs.json")
REPORT_PATH = Path("artifacts/scheduled_release_report.json")


def _enabled(name):
    return os.getenv(name, "false").strip().lower() == "true"


def _validate_safety(require_live):
    forbidden = (
        "ALLOW_WORDPRESS_DRAFTS",
        "ALLOW_AUTOPUBLISH",
        "ALLOW_PRODUCTION_PUBLISHING",
        "ALLOW_AUTOUPDATE",
        "ALLOW_OUTREACH",
    )
    if any(_enabled(name) for name in forbidden):
        raise PermissionError("Drafting, immediate publishing, production publishing, updates, and outreach must remain disabled.")
    scheduling = _enabled("ALLOW_WORDPRESS_SCHEDULING")
    try:
        continuation_depth = int(os.getenv("SPL_CONTINUATION_DEPTH", "0"))
    except (TypeError, ValueError) as error:
        raise PermissionError("The automatic continuation depth is invalid.") from error
    if not 0 <= continuation_depth <= MAX_CONTINUATION_DEPTH:
        raise PermissionError("The automatic continuation depth is outside the allowed limit.")
    if require_live:
        if not _enabled("AUTOMATION_ENABLED") or not scheduling:
            raise PermissionError("Live article generation and future-post scheduling are not enabled for this run.")
        if os.getenv("SPL_SCHEDULED_RELEASE_CONFIRMATION") != SCHEDULE_APPROVAL_TOKEN:
            raise PermissionError("Exact owner approval for 120 live scheduled articles is required.")
        if not os.getenv("GEMINI_API_KEY"):
            raise PermissionError("The protected Gemini API key is unavailable.")
        required = ("WP_PRODUCTION_URL", "WP_PRODUCTION_USERNAME", "WP_PRODUCTION_APP_PASSWORD")
        if any(not os.getenv(name, "").strip() for name in required):
            raise PermissionError("Dedicated production WordPress credentials are unavailable.")
    elif scheduling:
        raise PermissionError("Read-only preflight cannot run with WordPress scheduling enabled.")


def _prepare_state(target=TARGET_ARTICLES):
    if (
        not isinstance(target, int)
        or isinstance(target, bool)
        or not 1 <= target <= TARGET_ARTICLES
    ):
        raise ValueError("The scheduled release target must be between 1 and 120 articles.")
    if not PROGRESS_PATH.is_file() or not LEDGER_PATH.is_file():
        raise RuntimeError("Restored progress and Gemini usage history are required; refusing to initialize or reset state.")
    if not QUEUE_PATH.is_file():
        raise RuntimeError("The configured article queue is unavailable.")
    diagnostics = run_diagnostics()
    if not isinstance(diagnostics, dict) or diagnostics.get("healthy") is not True:
        raise RuntimeError("Restored project state failed diagnostics.")
    jobs = job_runner.load_article_jobs()
    if not 1 <= len(jobs) <= MAX_QUEUE_IDEAS:
        raise RuntimeError(
            f"The validated idea queue must contain between 1 and {MAX_QUEUE_IDEAS} jobs; found {len(jobs)}."
        )
    job_runner.validate_queue_topic_distinctness(jobs)
    progress = load_progress(
        PROGRESS_PATH, include_content=True, recover_invalid_topics=True
    )
    completed = 0
    already_reviewed_topic_ids = []
    manual_review_topic_ids = []
    invalid_completed_topic_ids = []
    already_published_topic_ids = []
    for job in jobs:
        record = progress["topics"].get(job["topic_id"])
        if not isinstance(record, dict):
            continue
        checkpoint = record.get("checkpoint_data", {})
        if not isinstance(checkpoint, dict):
            continue
        inputs_match = job_runner._job_inputs_match(job, checkpoint)
        if record.get("status") == "published":
            already_published_topic_ids.append(job["topic_id"])
            continue
        if record.get("status") == "needs_review" and inputs_match:
            manual_review_topic_ids.append(job["topic_id"])
            continue
        if record.get("status") != "completed" or not inputs_match:
            continue

        article_record = checkpoint.get("article")
        quality = checkpoint.get("quality")
        if (
            not isinstance(article_record, dict)
            or article_record.get("title") != job["title"]
            or not isinstance(article_record.get("article"), str)
            or not isinstance(quality, dict)
            or quality.get("passed") is not True
        ):
            invalid_completed_topic_ids.append(job["topic_id"])
            continue

        contract = build_pipeline_contract(
            job["title"],
            job["research_prompt"],
            job.get("word_target", DEFAULT_WORD_TARGET),
        )
        digest = hashlib.sha256(
            article_record["title"].encode("utf-8")
            + b"\0"
            + article_record["article"].encode("utf-8")
        ).hexdigest()
        try:
            validate_quality_result(
                quality,
                expected_contract_id=contract["contract_id"],
                expected_article_sha256=digest,
            )
        except (TypeError, ValueError, KeyError):
            invalid_completed_topic_ids.append(job["topic_id"])
            continue
        completed += 1
        already_reviewed_topic_ids.append(job["topic_id"])
    return {
        "queue_size": len(jobs),
        "queue_capacity": MAX_QUEUE_IDEAS,
        "minimum_live_queue_ideas": MINIMUM_LIVE_QUEUE_IDEAS,
        "live_queue_capacity_ready": len(jobs) >= MINIMUM_LIVE_QUEUE_IDEAS,
        "live_queue_capacity_shortfall": max(0, MINIMUM_LIVE_QUEUE_IDEAS - len(jobs)),
        "expected_passing_articles_at_25_percent": int(len(jobs) * 0.25),
        "target_articles": target,
        "already_reviewed": min(completed, target),
        "already_reviewed_topic_ids": sorted(already_reviewed_topic_ids),
        "manual_review_topic_ids": sorted(manual_review_topic_ids),
        "invalid_completed_topic_ids": sorted(invalid_completed_topic_ids),
        "already_published_topic_ids": sorted(already_published_topic_ids),
        "remaining_to_generate": max(0, target - completed),
        "idea_shortfall": max(0, target - len(jobs)),
        "buffer_ideas": max(0, len(jobs) - target),
        "diagnostics_healthy": True,
        "quarantined_topic_ids": sorted(progress.get("invalid_topics", {})),
        "quarantined_topic_count": len(progress.get("invalid_topics", {})),
        "wordpress_actions": 0,
        "paid_model_calls": 0,
    }


def prepare_scheduled_release(target=TARGET_ARTICLES):
    """Read-only preflight; performs no Gemini or WordPress requests."""
    _validate_safety(require_live=False)
    return _prepare_state(target)


def _progress_accounting(jobs, progress_path, articles_passing_review):
    """Return cumulative queue accounting across all resumed workflow segments."""
    progress = load_progress(
        progress_path, include_content=False, recover_invalid_topics=True
    )
    records = progress.get("topics", {})
    queue_ids = {job["topic_id"] for job in jobs}
    status_by_topic = {
        topic_id: record.get("status")
        for topic_id, record in records.items()
        if topic_id in queue_ids and isinstance(record, dict)
    }
    attempted_statuses = {"in_progress", "completed", "failed", "needs_review", "published"}
    attempted_ids = {
        topic_id for topic_id, status in status_by_topic.items()
        if status in attempted_statuses
    }
    failed_ids = {
        topic_id for topic_id, status in status_by_topic.items()
        if status in {"failed", "needs_review"}
    }
    retryable_failed_ids = set()
    for topic_id in failed_ids:
        if status_by_topic[topic_id] != "failed":
            continue
        record = records.get(topic_id, {})
        checkpoint = record.get("checkpoint_data", {}) if isinstance(record, dict) else {}
        failure = checkpoint.get("failure", {}) if isinstance(checkpoint, dict) else {}
        attempts = failure.get("attempt_count", 0) if isinstance(failure, dict) else 0
        if (
            isinstance(attempts, int)
            and not isinstance(attempts, bool)
            and 0 <= attempts < job_runner.MAX_TOPIC_ATTEMPTS
        ):
            retryable_failed_ids.add(topic_id)
    in_progress_ids = {
        topic_id for topic_id, status in status_by_topic.items()
        if status == "in_progress"
    }
    published_ids = {
        topic_id for topic_id, status in status_by_topic.items()
        if status == "published"
    }
    quarantined_ids = queue_ids.intersection(progress.get("invalid_topics", {}))
    accounted_ids = attempted_ids | quarantined_ids
    unused_ids = queue_ids - accounted_ids
    successful_total = articles_passing_review + len(published_ids)
    pass_rate = (
        round(successful_total / len(attempted_ids), 4)
        if attempted_ids else None
    )
    return {
        "ideas_accounted_total": len(accounted_ids),
        "ideas_attempted_total": len(attempted_ids),
        "ideas_attempted_topic_ids": sorted(attempted_ids),
        "ideas_failed_total": len(failed_ids),
        "ideas_failed_topic_ids": sorted(failed_ids),
        "ideas_retryable_failed_total": len(retryable_failed_ids),
        "ideas_retryable_failed_topic_ids": sorted(retryable_failed_ids),
        "ideas_in_progress_total": len(in_progress_ids),
        "ideas_in_progress_topic_ids": sorted(in_progress_ids),
        "ideas_published_total": len(published_ids),
        "ideas_published_topic_ids": sorted(published_ids),
        "ideas_quarantined_total": len(quarantined_ids),
        "ideas_quarantined_topic_ids": sorted(quarantined_ids),
        "ideas_unattempted_total": len(unused_ids),
        "ideas_unattempted_topic_ids": sorted(unused_ids),
        "pipeline_successful_topics_total": successful_total,
        "observed_pass_rate": pass_rate,
        "observed_pass_rate_basis": "completed quality-passing articles plus previously published topics divided by topics with saved progress status",
    }


def _collect_reviewed_articles(jobs, progress_path=PROGRESS_PATH, skipped_topic_ids=None):
    articles = []
    skipped = set(skipped_topic_ids or ())
    for job in jobs:
        if len(articles) >= TARGET_ARTICLES:
            break
        if job["topic_id"] in skipped:
            continue
        record = get_topic_progress(job["topic_id"], progress_path)
        if not isinstance(record, dict) or record.get("status") != "completed":
            raise RuntimeError(f"Topic {job['topic_id']} has not completed the article quality pipeline.")
        checkpoint = record.get("checkpoint_data")
        if not isinstance(checkpoint, dict) or not job_runner._job_inputs_match(job, checkpoint):
            raise RuntimeError(f"Topic {job['topic_id']} does not match the current approved queue inputs.")
        article_record = checkpoint.get("article")
        quality = checkpoint.get("quality")
        if (
            not isinstance(article_record, dict)
            or article_record.get("title") != job["title"]
            or not isinstance(article_record.get("article"), str)
            or not isinstance(quality, dict)
            or quality.get("passed") is not True
        ):
            raise RuntimeError(f"Topic {job['topic_id']} is missing its approved article or passing quality report.")
        contract = build_pipeline_contract(
            job["title"],
            job["research_prompt"],
            job.get("word_target", DEFAULT_WORD_TARGET),
        )
        digest = hashlib.sha256(
            article_record["title"].encode("utf-8")
            + b"\0"
            + article_record["article"].encode("utf-8")
        ).hexdigest()
        validate_quality_result(
            quality,
            expected_contract_id=contract["contract_id"],
            expected_article_sha256=digest,
        )
        articles.append({
            "topic_id": job["topic_id"],
            "title": article_record["title"],
            "article": article_record,
            "quality": quality,
            "pipeline_contract": contract,
            "approved_for_review": True,
            "article_sha256": digest,
        })
    if len({item["topic_id"] for item in articles}) != len(articles):
        raise RuntimeError("Reviewed articles contain duplicate topic IDs.")
    # Keep the 120-article release cap even when the idea queue has 1000 entries.
    return articles[:TARGET_ARTICLES]


def _load_or_create_calendar(articles, schedule_path=DEFAULT_SCHEDULE_PATH, now=None):
    existing = load_release_calendar(schedule_path)
    if existing is not None:
        validate_release_calendar(existing)
        expected = {item["topic_id"]: item["article_sha256"] for item in articles}
        actual = {slot["topic_id"]: slot["article_sha256"] for slot in existing["slots"]}
        if expected != actual:
            raise RuntimeError("An existing release calendar does not match the exact 120 approved articles; refusing to replace it.")
        return existing
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None or current.utcoffset().total_seconds() != 0:
        raise ValueError("Scheduler clock must provide an aware UTC datetime.")
    start_at = current.replace(microsecond=0) + timedelta(hours=6)
    manifest = build_release_calendar(articles, start_at)
    return save_release_calendar(manifest, schedule_path, expected_revision=0)


def run_scheduled_release(
    progress_path=PROGRESS_PATH,
    schedule_path=DEFAULT_SCHEDULE_PATH,
    client_factory=None,
    now=None,
):
    """Generate/recover 120 reviewed articles, then create 120 future WordPress posts."""
    _validate_safety(require_live=True)
    preflight = _prepare_state(TARGET_ARTICLES)
    if preflight["queue_size"] < MINIMUM_LIVE_QUEUE_IDEAS:
        raise RuntimeError(
            f"Live generation is blocked until at least {MINIMUM_LIVE_QUEUE_IDEAS} distinct, validated ideas are queued; "
            f"the current queue has {preflight['queue_size']} ideas. This guard prevents spending on a queue "
            "that is too small to reasonably target 120 passing articles at the observed pass rate."
        )
    jobs = job_runner.load_article_jobs()
    raw_jobs = json.dumps(jobs, ensure_ascii=False)

    # Complete article work before the first WordPress request. Skip isolated
    # article failures, but keep safety, state, and infrastructure errors fatal.
    generation_started = time.monotonic()
    known_topic_ids = {job["topic_id"] for job in jobs}
    skipped_topics = {
        topic_id: "quarantined_progress_record"
        for topic_id in preflight.get("quarantined_topic_ids", [])
        if topic_id in known_topic_ids
    }
    skipped_topics.update({
        topic_id: "held_for_manual_review"
        for topic_id in preflight.get("manual_review_topic_ids", [])
        if topic_id in known_topic_ids
    })
    skipped_topics.update({
        topic_id: "completed_checkpoint_failed_quality"
        for topic_id in preflight.get("invalid_completed_topic_ids", [])
        if topic_id in known_topic_ids
    })
    skipped_topics.update({
        topic_id: "already_published_not_rescheduled"
        for topic_id in preflight.get("already_published_topic_ids", [])
        if topic_id in known_topic_ids
    })
    passing_count = preflight["already_reviewed"]
    attempted_topic_ids = set()
    already_reviewed_ids = set(preflight.get("already_reviewed_topic_ids", []))

    def save_generation_checkpoint(result_state="generation_in_progress", stop_reason=None):
        accounted = (
            attempted_topic_ids
            | set(skipped_topics)
            | already_reviewed_ids
        )
        snapshot = {
            "result": result_state,
            "target_articles": TARGET_ARTICLES,
            "idea_queue_size": len(jobs),
            "articles_passing_review": passing_count,
            "articles_shortfall": max(0, TARGET_ARTICLES - passing_count),
            "articles_skipped": len(skipped_topics),
            "skipped_topics": [
                {"topic_id": topic_id, "reason": reason}
                for topic_id, reason in sorted(skipped_topics.items())
            ],
            "ideas_attempted_this_run": len(attempted_topic_ids),
            "ideas_attempted_topic_ids": sorted(attempted_topic_ids),
            "ideas_remaining_unattempted": max(0, len(jobs) - len(accounted)),
            "ideas_remaining_unattempted_ids": sorted(known_topic_ids - accounted),
            "wordpress_posts_scheduled_this_run": 0,
            "total_posts_scheduled": 0,
            "release_interval_hours": 6,
            "release_window_days": 30,
            "preflight": preflight,
            "continuation_depth": int(os.getenv("SPL_CONTINUATION_DEPTH", "0")),
            "continuation_source_run_id": os.getenv("GITHUB_RUN_ID"),
            "continuation_approved": _enabled("SPL_CONTINUATION_APPROVED"),
            "continuation_requested": False,
            "continuation_max_depth": MAX_CONTINUATION_DEPTH,
        }
        if result_state != "generation_in_progress":
            accounting = _progress_accounting(jobs, progress_path, passing_count)
            snapshot.update(accounting)
            snapshot["ideas_remaining_unattempted"] = accounting["ideas_unattempted_total"]
            snapshot["ideas_remaining_unattempted_ids"] = accounting["ideas_unattempted_topic_ids"]
            snapshot["continuation_requested"] = (
                result_state in {"stopped_runtime_limit", "stopped_retryable_topics"}
                and passing_count < TARGET_ARTICLES
                and _enabled("SPL_CONTINUATION_APPROVED")
                and int(os.getenv("SPL_CONTINUATION_DEPTH", "0")) < MAX_CONTINUATION_DEPTH
                and (
                    accounting["ideas_unattempted_total"] > 0
                    or accounting["ideas_retryable_failed_total"] > 0
                    or accounting["ideas_in_progress_total"] > 0
                )
            )
        if stop_reason:
            snapshot["stop_reason"] = stop_reason
        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        REPORT_PATH.write_text(
            json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return snapshot

    save_generation_checkpoint()
    for _ in range(len(jobs)):
        if passing_count >= TARGET_ARTICLES:
            break
        remaining_generation_seconds = (
            MAX_GENERATION_RUNTIME_SECONDS
            - (time.monotonic() - generation_started)
        )
        if remaining_generation_seconds <= 0:
            return save_generation_checkpoint(
                "stopped_runtime_limit", "overall_generation_deadline_reached"
            )
        article_timeout_seconds = min(
            job_runner.MAX_ARTICLE_PROCESSING_SECONDS,
            remaining_generation_seconds,
        )
        try:
            result = job_runner.run_configured_job(
                raw_job=raw_jobs,
                progress_path=progress_path,
                include_article_result=True,
                skip_topic_ids=set(skipped_topics) | attempted_topic_ids,
                persist_article_failures=True,
                article_timeout_seconds=article_timeout_seconds,
            )
        except Exception as error:
            save_generation_checkpoint("stopped_global_error", type(error).__name__)
            raise
        status = result.get("status") if isinstance(result, dict) else None
        result_topic_id = result.get("topic_id") if isinstance(result, dict) else None
        if isinstance(result_topic_id, str) and result_topic_id in known_topic_ids:
            attempted_topic_ids.add(result_topic_id)
        if status == "queue_empty":
            save_generation_checkpoint()
            break
        if status == "queue_needs_review":
            manual_ids = result.get("manual_review_topics", [])
            exhausted_ids = result.get("exhausted_topics", [])
            quarantined_ids = result.get("quarantined_topics", [])
            held_ids = manual_ids + exhausted_ids + quarantined_ids
            if (
                not held_ids
                or any(topic_id not in known_topic_ids for topic_id in held_ids)
                or len(held_ids) != len(set(held_ids))
            ):
                raise RuntimeError("The queue returned an invalid manual-review handoff; stopping safely.")
            for topic_id in manual_ids:
                skipped_topics[topic_id] = "held_for_manual_review"
            for topic_id in exhausted_ids:
                skipped_topics[topic_id] = "maximum_topic_attempts_reached"
            for topic_id in quarantined_ids:
                skipped_topics[topic_id] = "quarantined_progress_record"
            save_generation_checkpoint()
            continue
        if status in {"review_failed", "article_failed"}:
            topic_id = result.get("topic_id")
            if not isinstance(topic_id, str) or not topic_id:
                raise RuntimeError("A failed article did not identify its topic; stopping safely.")
            if topic_id not in known_topic_ids:
                raise RuntimeError("A failed article referenced a topic outside the approved queue.")
            skipped_topics[topic_id] = result.get("failure_reason") or "quality_review_failed"
            save_generation_checkpoint()
            continue
        if status != "review_passed":
            raise RuntimeError("Article generation returned an unexpected status; stopping safely.")
        article_result = result.get("article_result")
        if (
            not isinstance(article_result, dict)
            or article_result.get("approved_for_review") is not True
            or not isinstance(article_result.get("quality"), dict)
            or article_result["quality"].get("passed") is not True
        ):
            topic_id = result.get("topic_id")
            if not isinstance(topic_id, str) or not topic_id:
                raise RuntimeError("An invalid article handoff did not identify its topic; stopping safely.")
            if topic_id not in known_topic_ids:
                raise RuntimeError("An invalid article handoff referenced a topic outside the approved queue.")
            skipped_topics[topic_id] = "invalid_review_handoff"
            save_generation_checkpoint()
            continue
        passing_count += 1
        save_generation_checkpoint()

    if passing_count < TARGET_ARTICLES:
        accounting = _progress_accounting(jobs, progress_path, passing_count)
        if (
            accounting["ideas_unattempted_total"] > 0
            or accounting["ideas_retryable_failed_total"] > 0
            or accounting["ideas_in_progress_total"] > 0
        ):
            return save_generation_checkpoint(
                "stopped_retryable_topics", "retryable_topics_remain"
            )

    if (
        passing_count < TARGET_ARTICLES
        and time.monotonic() - generation_started >= MAX_GENERATION_RUNTIME_SECONDS
    ):
        return save_generation_checkpoint(
            "stopped_runtime_limit", "overall_generation_deadline_reached"
        )

    # Never create a partial release calendar. The live release contract is
    # exactly 120 independently reviewed articles, even when every idea has
    # been attempted or exhausted and no continuation is possible.
    if passing_count < TARGET_ARTICLES:
        return save_generation_checkpoint(
            "stopped_queue_exhausted", "no_eligible_ideas_remaining"
        )

    articles = _collect_reviewed_articles(jobs, progress_path, skipped_topics)
    if len(articles) != TARGET_ARTICLES:
        raise RuntimeError(
            "The reviewed-article handoff did not contain exactly 120 approved articles; refusing to create a partial release calendar."
        )
    if not articles:
        report = {
            "result": "completed_no_approved_articles",
            "target_articles": TARGET_ARTICLES,
            "idea_queue_size": len(jobs),
            "articles_passing_review": 0,
            "articles_shortfall": TARGET_ARTICLES,
            "articles_skipped": len(skipped_topics),
            "skipped_topics": [{"topic_id": topic_id, "reason": reason} for topic_id, reason in sorted(skipped_topics.items())],
            "ideas_attempted_this_run": len(attempted_topic_ids),
            "ideas_attempted_topic_ids": sorted(attempted_topic_ids),
            "ideas_remaining_unattempted": max(
                0,
                len(jobs) - len(attempted_topic_ids | set(skipped_topics) | already_reviewed_ids),
            ),
            "ideas_remaining_unattempted_ids": sorted(
                known_topic_ids - attempted_topic_ids - set(skipped_topics) - already_reviewed_ids
            ),
            "wordpress_posts_scheduled_this_run": 0,
            "existing_posts_recovered": 0,
            "total_posts_scheduled": 0,
            "release_interval_hours": 6,
            "release_window_days": 30,
            "wordpress_status": "future",
            "immediate_publications": 0,
            "preflight": preflight,
            "calendar_revision": None,
        }
        report.update(_progress_accounting(jobs, progress_path, 0))
        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return report
    manifest = _load_or_create_calendar(articles, schedule_path, now=now)
    by_topic = {item["topic_id"]: item for item in articles}

    if client_factory is None:
        client_factory = lambda: WordPressScheduledProductionClient(
            os.environ["WP_PRODUCTION_URL"],
            os.environ["WP_PRODUCTION_USERNAME"],
            os.environ["WP_PRODUCTION_APP_PASSWORD"],
        )
    client = client_factory()
    scheduled_now = 0
    recovered = 0
    progress_accounting = _progress_accounting(
        jobs, progress_path, len(articles)
    )

    def save_schedule_checkpoint(result_state="wordpress_scheduling_in_progress", stop_reason=None):
        accounted = (
            attempted_topic_ids
            | set(skipped_topics)
            | already_reviewed_ids
        )
        snapshot = {
            "result": result_state,
            "target_articles": TARGET_ARTICLES,
            "idea_queue_size": len(jobs),
            "articles_passing_review": len(articles),
            "articles_shortfall": max(0, TARGET_ARTICLES - len(articles)),
            "articles_skipped": len(skipped_topics),
            "skipped_topics": [
                {"topic_id": topic_id, "reason": reason}
                for topic_id, reason in sorted(skipped_topics.items())
            ],
            "ideas_attempted_this_run": len(attempted_topic_ids),
            "ideas_attempted_topic_ids": sorted(attempted_topic_ids),
            "ideas_remaining_unattempted": max(0, len(jobs) - len(accounted)),
            "ideas_remaining_unattempted_ids": sorted(known_topic_ids - accounted),
            "wordpress_posts_scheduled_this_run": scheduled_now,
            "existing_posts_recovered": recovered,
            "total_posts_scheduled": sum(
                slot_item["status"] == "scheduled"
                for slot_item in manifest["slots"]
            ),
            "release_interval_hours": 6,
            "release_window_days": 30,
            "first_release_at": manifest["starts_at"],
            "last_release_at": manifest["slots"][-1]["release_at"],
            "wordpress_status": "future",
            "immediate_publications": 0,
            "preflight": preflight,
            "calendar_revision": manifest["revision"],
        }
        snapshot.update(progress_accounting)
        if stop_reason:
            snapshot["stop_reason"] = stop_reason
        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        REPORT_PATH.write_text(
            json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    save_schedule_checkpoint()
    for slot in manifest["slots"]:
        if slot["status"] == "scheduled":
            continue
        article = by_topic[slot["topic_id"]]
        release_at = datetime.fromisoformat(slot["release_at"].replace("Z", "+00:00"))
        try:
            result = client.create_scheduled_post(
                slot["topic_id"],
                article["title"],
                article["article"]["article"],
                release_at,
            )
            confirm_slot_scheduled(
                manifest,
                slot["slot_id"],
                result["post_id"],
                release_at,
            )
            manifest = save_release_calendar(
                manifest,
                schedule_path,
                expected_revision=manifest["revision"],
            )
        except Exception as error:
            save_schedule_checkpoint("stopped_wordpress_error", type(error).__name__)
            raise
        scheduled_now += 1
        recovered += int(result.get("recovered") is True)
        save_schedule_checkpoint()

    report = {
        "result": ("scheduled" if len(articles) == TARGET_ARTICLES else "scheduled_with_skips") if all(slot["status"] == "scheduled" for slot in manifest["slots"]) else "incomplete",
        "target_articles": TARGET_ARTICLES,
        "idea_queue_size": len(jobs),
        "articles_passing_review": len(articles),
        "articles_shortfall": max(0, TARGET_ARTICLES - len(articles)),
        "articles_skipped": len(skipped_topics),
        "skipped_topics": [{"topic_id": topic_id, "reason": reason} for topic_id, reason in sorted(skipped_topics.items())],
        "ideas_attempted_this_run": len(attempted_topic_ids),
        "ideas_attempted_topic_ids": sorted(attempted_topic_ids),
        "ideas_remaining_unattempted": max(
            0,
            len(jobs) - len(attempted_topic_ids | set(skipped_topics) | already_reviewed_ids),
        ),
        "ideas_remaining_unattempted_ids": sorted(
            known_topic_ids - attempted_topic_ids - set(skipped_topics) - already_reviewed_ids
        ),
        "wordpress_posts_scheduled_this_run": scheduled_now,
        "existing_posts_recovered": recovered,
        "total_posts_scheduled": sum(slot["status"] == "scheduled" for slot in manifest["slots"]),
        "release_interval_hours": 6,
        "release_window_days": 30,
        "first_release_at": manifest["starts_at"],
        "last_release_at": manifest["slots"][-1]["release_at"],
        "wordpress_status": "future",
        "immediate_publications": 0,
        "preflight": preflight,
        "calendar_revision": manifest["revision"],
    }
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if report["result"] not in {"scheduled", "scheduled_with_skips"}:
        raise RuntimeError("The approved future-post schedule did not complete.")
    return report


def main():
    parser = argparse.ArgumentParser(description="Prepare or run the 120-article six-hour scheduled release.")
    parser.add_argument("--preflight-only", action="store_true", help="Validate restored state and the 120-job queue without paid calls or WordPress requests.")
    parser.add_argument("--run", action="store_true", help="Generate/recover 120 approved articles and schedule them as future WordPress posts.")
    args = parser.parse_args()
    if args.preflight_only == args.run:
        parser.error("Choose exactly one of --preflight-only or --run.")
    result = prepare_scheduled_release() if args.preflight_only else run_scheduled_release()
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
