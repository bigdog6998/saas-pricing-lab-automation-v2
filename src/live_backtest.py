"""Owner-approved live 30-day article backtest runner.

The runner executes the real one-job article pipeline sequentially, with the
normal progress checkpoints and shared Gemini usage ledger. It never creates
WordPress drafts or publishes. A failed opportunity is recorded and the next
scheduled opportunity is still evaluated; the normal checkpoint logic decides
whether a later opportunity may retry that topic.
"""
import argparse
import json
import os
import time
from pathlib import Path

from . import job_runner
from .diagnostics import run_diagnostics
from .progress_store import load_progress


APPROVAL_TOKEN = "APPROVE_30_DAY_120_LIVE_ARTICLE_OPPORTUNITIES"
PROGRESS_PATH = Path("data/progress.json")
LEDGER_PATH = Path("data/gemini_usage.json")
QUEUE_PATH = Path("config/article_jobs.json")
REPORT_PATH = Path("artifacts/live_backtest_report.json")
SUMMARY_PATH = Path("artifacts/live_backtest_summary.md")


def _validate_parameters(days, opportunities_per_day, target, max_runtime_seconds):
    values = (days, opportunities_per_day, target, max_runtime_seconds)
    if any(not isinstance(value, int) or isinstance(value, bool) for value in values):
        raise ValueError("Backtest parameters must be integers.")
    if days != 30 or opportunities_per_day != 4 or target != 120:
        raise ValueError("This workflow is fixed to 30 days and four opportunities per day (120 total).")
    if not 60 <= max_runtime_seconds <= 19_800:
        raise ValueError("The live backtest runtime must be between 60 and 19,800 seconds.")


def _validate_safety(require_live):
    expected_false = (
        "ALLOW_WORDPRESS_DRAFTS",
        "ALLOW_AUTOPUBLISH",
        "ALLOW_PRODUCTION_PUBLISHING",
        "ALLOW_AUTOUPDATE",
        "ALLOW_OUTREACH",
    )
    enabled = [name for name in expected_false if os.getenv(name, "false").strip().lower() == "true"]
    if enabled:
        raise PermissionError("Website actions must remain disabled for the live backtest.")
    if require_live:
        if os.getenv("AUTOMATION_ENABLED", "false").strip().lower() != "true":
            raise PermissionError("The isolated live backtest runner is not enabled.")
        if os.getenv("SPL_LIVE_BACKTEST_CONFIRMATION") != APPROVAL_TOKEN:
            raise PermissionError("Explicit approval for the 30-day live backtest is required.")
        if not os.getenv("GEMINI_API_KEY"):
            raise PermissionError("The protected Gemini API key is unavailable.")


def prepare_backtest(target=120):
    """Validate the queue, restored progress, diagnostics, and usage ledger before any paid call."""
    _validate_safety(require_live=False)
    if not PROGRESS_PATH.is_file() or not LEDGER_PATH.is_file():
        raise RuntimeError("Restored progress and Gemini usage history are both required; refusing to initialize or reset state.")
    if not QUEUE_PATH.is_file():
        raise RuntimeError("The configured article queue is unavailable.")
    diagnostics = run_diagnostics()
    if not diagnostics.get("healthy"):
        raise RuntimeError("Restored project state failed diagnostics.")
    jobs = job_runner.load_article_jobs()
    if len(jobs) < target:
        raise RuntimeError(
            f"Only {len(jobs)} validated queue jobs are available; {target} are required. "
            "No paid model calls were made."
        )
    # Validate the exact 120-job sample before any Gemini reservation or research.
    # The normal job runner repeats this check, but preflight must fail early.
    job_runner.validate_queue_topic_distinctness(jobs[:target])
    progress = load_progress(PROGRESS_PATH, include_content=False)
    pending = [
        job for job in jobs[:target]
        if job["topic_id"] not in progress["topics"]
        or progress["topics"][job["topic_id"]].get("status") not in {"completed", "published"}
    ]
    return {
        "queue_size": len(jobs),
        "target_opportunities": target,
        "already_completed_or_published": target - len(pending),
        "pending_topics": len(pending),
        "diagnostics_healthy": True,
        "wordpress_actions_enabled": False,
    }


def _write_report(report):
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = [
        "# Live 30-day article backtest",
        f"- Result: {report['result']}",
        f"- Scheduled opportunities: {report['target_opportunities']}",
        f"- Opportunities attempted: {report['opportunities_attempted']}",
        f"- Articles passing review: {report['review_passed']}",
        f"- Articles failing review: {report['review_failed']}",
        f"- Opportunities requiring manual review: {report['queue_needs_review']}",
        f"- Empty queue opportunities: {report['queue_empty']}",
        f"- Exceptions: {report['exceptions']}",
        f"- Unique topics attempted: {report['unique_topics_attempted']}",
        f"- Elapsed seconds: {report['elapsed_seconds']}",
        "- WordPress drafts created: 0",
        "- Public posts published: 0",
        "- WordPress requests: 0",
        "- Six-hour schedule changed: no",
        "",
        "A complete result requires all 120 opportunities to be attempted. Review failures are reported, not silently counted as passes.",
    ]
    SUMMARY_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_backtest(days=30, opportunities_per_day=4, target=120, max_runtime_seconds=19_800):
    _validate_parameters(days, opportunities_per_day, target, max_runtime_seconds)
    _validate_safety(require_live=True)
    preflight = prepare_backtest(target=target)
    jobs = job_runner.load_article_jobs()[:target]
    started = time.monotonic()
    events = []
    counts = {
        "review_passed": 0,
        "review_failed": 0,
        "queue_needs_review": 0,
        "queue_empty": 0,
        "exceptions": 0,
    }
    stopped_for_time = False

    for day in range(1, days + 1):
        for slot in range(1, opportunities_per_day + 1):
            if time.monotonic() - started >= max_runtime_seconds:
                stopped_for_time = True
                break
            event = {"day": day, "slot": slot}
            try:
                result = job_runner.run_configured_job(
                    raw_job=json.dumps(jobs, ensure_ascii=False),
                    progress_path=PROGRESS_PATH,
                )
                status = result.get("status", "unknown")
                event["status"] = status
                event["topic_id"] = result.get("topic_id")
                if status in counts:
                    counts[status] += 1
                else:
                    counts["exceptions"] += 1
                    event["status"] = "unexpected_result"
            except Exception as error:  # continue the simulated schedule; checkpoints remain authoritative
                counts["exceptions"] += 1
                event["status"] = "exception"
                event["error_type"] = type(error).__name__
            events.append(event)
            if event["status"] in {"queue_empty", "queue_needs_review"}:
                remaining = target - len(events)
                if event["status"] == "queue_empty":
                    counts["queue_empty"] += remaining
                else:
                    counts["queue_needs_review"] += remaining
                break
        if stopped_for_time or (events and events[-1]["status"] in {"queue_empty", "queue_needs_review"}):
            break

    elapsed = int(time.monotonic() - started)
    attempted_topics = [event["topic_id"] for event in events if event.get("topic_id")]
    unique_topics = len(set(attempted_topics))
    attempted = len(events)
    complete = attempted == target
    report = {
        "schema_version": 1,
        "result": "complete" if complete else "incomplete",
        "days": days,
        "opportunities_per_day": opportunities_per_day,
        "target_opportunities": target,
        "opportunities_attempted": attempted,
        **counts,
        "unique_topics_attempted": unique_topics,
        "elapsed_seconds": elapsed,
        "stopped_for_runtime": stopped_for_time,
        "preflight": preflight,
        "events": events,
        "wordpress_drafts_created": 0,
        "public_posts_published": 0,
        "wordpress_requests": 0,
        "six_hour_schedule_changed": False,
    }
    _write_report(report)
    print(json.dumps({key: value for key, value in report.items() if key != "events"}, ensure_ascii=False, indent=2))
    if not complete:
        raise RuntimeError("The live backtest did not complete all 120 opportunities; its checkpoint and report artifacts must be retained.")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preflight-only", action="store_true")
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--opportunities-per-day", type=int, default=4)
    parser.add_argument("--target-opportunities", type=int, default=120)
    parser.add_argument("--max-runtime-seconds", type=int, default=19_800)
    args = parser.parse_args()
    if args.preflight_only:
        _validate_parameters(args.days, args.opportunities_per_day, args.target_opportunities, args.max_runtime_seconds)
        result = prepare_backtest(args.target_opportunities)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    run_backtest(args.days, args.opportunities_per_day, args.target_opportunities, args.max_runtime_seconds)


if __name__ == "__main__":
    main()
