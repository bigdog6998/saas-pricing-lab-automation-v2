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
    build_release_calendar,
    confirm_slot_scheduled,
    validate_release_calendar,
)
from .scheduled_release_store import (
    DEFAULT_SCHEDULE_PATH,
    load_release_calendar,
    save_release_calendar,
)
from .wordpress_scheduled_production_client import WordPressScheduledProductionClient


TARGET_ARTICLES = 120
MAX_GENERATION_RUNTIME_SECONDS = 19_800
SCHEDULE_APPROVAL_TOKEN = "APPROVE_120_LIVE_SCHEDULED_ARTICLES"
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
    if target != TARGET_ARTICLES:
        raise ValueError("The scheduled release is fixed at exactly 120 articles.")
    if not PROGRESS_PATH.is_file() or not LEDGER_PATH.is_file():
        raise RuntimeError("Restored progress and Gemini usage history are required; refusing to initialize or reset state.")
    if not QUEUE_PATH.is_file():
        raise RuntimeError("The configured article queue is unavailable.")
    diagnostics = run_diagnostics()
    if not isinstance(diagnostics, dict) or diagnostics.get("healthy") is not True:
        raise RuntimeError("Restored project state failed diagnostics.")
    jobs = job_runner.load_article_jobs()
    if len(jobs) != target:
        raise RuntimeError(f"Exactly {target} validated queue jobs are required; found {len(jobs)}.")
    job_runner.validate_queue_topic_distinctness(jobs)
    progress = load_progress(PROGRESS_PATH, include_content=False)
    completed = 0
    for job in jobs:
        record = progress["topics"].get(job["topic_id"])
        if not isinstance(record, dict) or record.get("status") != "completed":
            continue
        checkpoint = record.get("checkpoint_data", {})
        if isinstance(checkpoint, dict) and job_runner._job_inputs_match(job, checkpoint):
            quality = checkpoint.get("quality")
            if isinstance(quality, dict) and quality.get("passed") is True:
                completed += 1
    return {
        "queue_size": len(jobs),
        "target_articles": target,
        "already_reviewed": completed,
        "remaining_to_generate": target - completed,
        "diagnostics_healthy": True,
        "wordpress_actions": 0,
        "paid_model_calls": 0,
    }


def prepare_scheduled_release(target=TARGET_ARTICLES):
    """Read-only preflight; performs no Gemini or WordPress requests."""
    _validate_safety(require_live=False)
    return _prepare_state(target)


def _collect_reviewed_articles(jobs, progress_path=PROGRESS_PATH):
    articles = []
    for job in jobs:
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
    if len(articles) != TARGET_ARTICLES or len({item["topic_id"] for item in articles}) != TARGET_ARTICLES:
        raise RuntimeError("Exactly 120 distinct, quality-approved articles are required before scheduling.")
    return articles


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
    jobs = job_runner.load_article_jobs()
    raw_jobs = json.dumps(jobs, ensure_ascii=False)

    # Complete all article work before the first WordPress request. Any review
    # failure or runtime limit stops the run; no partial calendar is scheduled.
    generation_started = time.monotonic()
    for _ in range(TARGET_ARTICLES):
        if time.monotonic() - generation_started >= MAX_GENERATION_RUNTIME_SECONDS:
            raise RuntimeError("The 5.5-hour article-generation limit was reached; no WordPress posts were scheduled. Saved progress can be resumed in a later approved run.")
        result = job_runner.run_configured_job(
            raw_job=raw_jobs,
            progress_path=progress_path,
            include_article_result=True,
        )
        status = result.get("status") if isinstance(result, dict) else None
        if status == "queue_empty":
            break
        if status == "queue_needs_review":
            raise RuntimeError("The queue contains topics requiring manual review; no WordPress posts were scheduled.")
        if status == "review_failed":
            raise RuntimeError(f"Topic {result.get('topic_id')} failed article quality review; no WordPress posts were scheduled.")
        if status != "review_passed":
            raise RuntimeError("Article generation did not return a passing review result; no WordPress posts were scheduled.")
        article_result = result.get("article_result")
        if (
            not isinstance(article_result, dict)
            or article_result.get("approved_for_review") is not True
            or not isinstance(article_result.get("quality"), dict)
            or article_result["quality"].get("passed") is not True
        ):
            raise RuntimeError("The exact reviewed article handoff is missing or failed; no WordPress posts were scheduled.")

    articles = _collect_reviewed_articles(jobs, progress_path)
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
    for slot in manifest["slots"]:
        if slot["status"] == "scheduled":
            continue
        article = by_topic[slot["topic_id"]]
        release_at = datetime.fromisoformat(slot["release_at"].replace("Z", "+00:00"))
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
        scheduled_now += 1
        recovered += int(result.get("recovered") is True)

    report = {
        "result": "scheduled" if all(slot["status"] == "scheduled" for slot in manifest["slots"]) else "incomplete",
        "target_articles": TARGET_ARTICLES,
        "articles_passing_review": len(articles),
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
    if report["result"] != "scheduled":
        raise RuntimeError("The 120-post future schedule did not complete.")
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
