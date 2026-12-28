import json

import pytest

from src import live_backtest


def _job(index):
    return {
        "topic_id": f"vendor-{index:03d}-pricing",
        "title": f"Vendor {index:03d} Pricing Guide",
        "research_prompt": "Use the official vendor pricing page and verified evidence.",
        "source_url": "https://example.com/pricing",
        "approved_domains": ["example.com"],
        "vendor_domains": ["example.com"],
        "primary_keyword": f"Vendor {index:03d} pricing",
        "word_target": 800,
    }


def _prepare_local_state(monkeypatch, tmp_path, jobs):
    progress = tmp_path / "progress.json"
    ledger = tmp_path / "gemini_usage.json"
    queue = tmp_path / "article_jobs.json"
    progress.write_text('{"version":1,"topics":{}}', encoding="utf-8")
    ledger.write_text('{"version":1,"days":{},"months":{}}', encoding="utf-8")
    queue.write_text("[]", encoding="utf-8")
    monkeypatch.setattr(live_backtest, "PROGRESS_PATH", progress)
    monkeypatch.setattr(live_backtest, "LEDGER_PATH", ledger)
    monkeypatch.setattr(live_backtest, "QUEUE_PATH", queue)
    monkeypatch.setattr(live_backtest, "run_diagnostics", lambda: {"healthy": True})
    monkeypatch.setattr(live_backtest.job_runner, "load_article_jobs", lambda: jobs)
    monkeypatch.setattr(live_backtest.job_runner, "validate_queue_topic_distinctness", lambda selected: None)
    monkeypatch.setattr(
        live_backtest,
        "load_progress",
        lambda *args, **kwargs: {"version": 1, "topics": {}},
    )


def _approve_live_run(monkeypatch):
    monkeypatch.setenv("AUTOMATION_ENABLED", "true")
    monkeypatch.setenv("SPL_LIVE_BACKTEST_CONFIRMATION", live_backtest.APPROVAL_TOKEN)
    monkeypatch.setenv("GEMINI_API_KEY", "test-only-not-a-real-key")
    for name in (
        "ALLOW_WORDPRESS_DRAFTS",
        "ALLOW_AUTOPUBLISH",
        "ALLOW_PRODUCTION_PUBLISHING",
        "ALLOW_AUTOUPDATE",
        "ALLOW_OUTREACH",
    ):
        monkeypatch.setenv(name, "false")


def test_preflight_refuses_to_spend_when_fewer_than_120_validated_jobs_exist(monkeypatch, tmp_path):
    jobs = [_job(index) for index in range(87)]
    _prepare_local_state(monkeypatch, tmp_path, jobs)
    monkeypatch.setenv("AUTOMATION_ENABLED", "false")
    calls = []
    monkeypatch.setattr(live_backtest.job_runner, "run_configured_job", lambda **kwargs: calls.append(kwargs))

    with pytest.raises(RuntimeError, match="Only 87 validated queue jobs"):
        live_backtest.prepare_backtest(120)

    assert calls == []




def test_preflight_rejects_topic_overlap_before_any_paid_job_call(monkeypatch, tmp_path):
    jobs = [_job(index) for index in range(120)]
    _prepare_local_state(monkeypatch, tmp_path, jobs)
    calls = []

    def reject_overlap(selected):
        calls.append(selected)
        raise ValueError("Article queue contains overlapping topic intents.")

    monkeypatch.setattr(live_backtest.job_runner, "validate_queue_topic_distinctness", reject_overlap)
    with pytest.raises(ValueError, match="overlapping topic intents"):
        live_backtest.prepare_backtest(120)

    assert len(calls) == 1
    assert len(calls[0]) == 120


def test_live_backtest_runs_120_opportunities_in_order_and_never_enables_website_actions(monkeypatch, tmp_path):
    jobs = [_job(index) for index in range(120)]
    _prepare_local_state(monkeypatch, tmp_path, jobs)
    _approve_live_run(monkeypatch)
    calls = []
    monkeypatch.setattr(
        live_backtest.job_runner,
        "run_configured_job",
        lambda raw_job, progress_path: (
            calls.append(json.loads(raw_job)) or {
                "topic_id": jobs[len(calls) - 1]["topic_id"],
                "status": "review_passed",
                "draft_created": False,
                "published": False,
            }
        ),
    )
    reports = []
    monkeypatch.setattr(live_backtest, "_write_report", reports.append)

    report = live_backtest.run_backtest(max_runtime_seconds=19_800)

    assert len(calls) == 120
    assert report["opportunities_attempted"] == 120
    assert report["review_passed"] == 120
    assert report["unique_topics_attempted"] == 120
    assert report["result"] == "complete"
    assert report["wordpress_drafts_created"] == 0
    assert report["public_posts_published"] == 0
    assert report["wordpress_requests"] == 0
    assert report["six_hour_schedule_changed"] is False
    assert reports == [report]


def test_backtest_records_review_failures_instead_of_counting_them_as_passes(monkeypatch, tmp_path):
    jobs = [_job(index) for index in range(120)]
    _prepare_local_state(monkeypatch, tmp_path, jobs)
    _approve_live_run(monkeypatch)
    index = {"value": 0}

    def run_one(**kwargs):
        index["value"] += 1
        status = "review_failed" if index["value"] == 3 else "review_passed"
        return {"topic_id": jobs[index["value"] - 1]["topic_id"], "status": status}

    monkeypatch.setattr(live_backtest.job_runner, "run_configured_job", run_one)
    monkeypatch.setattr(live_backtest, "_write_report", lambda report: None)

    report = live_backtest.run_backtest(max_runtime_seconds=19_800)

    assert report["opportunities_attempted"] == 120
    assert report["review_passed"] == 119
    assert report["review_failed"] == 1
    assert report["result"] == "complete"


def test_live_run_requires_exact_confirmation_and_rejects_any_wordpress_permission(monkeypatch):
    _approve_live_run(monkeypatch)
    monkeypatch.setenv("SPL_LIVE_BACKTEST_CONFIRMATION", "yes")
    with pytest.raises(PermissionError, match="Explicit approval"):
        live_backtest._validate_safety(require_live=True)

    monkeypatch.setenv("SPL_LIVE_BACKTEST_CONFIRMATION", live_backtest.APPROVAL_TOKEN)
    monkeypatch.setenv("ALLOW_WORDPRESS_DRAFTS", "true")
    with pytest.raises(PermissionError, match="Website actions must remain disabled"):
        live_backtest._validate_safety(require_live=True)





def test_report_writer_uses_the_actual_manual_review_counter(monkeypatch, tmp_path):
    report_path = tmp_path / "report.json"
    summary_path = tmp_path / "summary.md"
    monkeypatch.setattr(live_backtest, "REPORT_PATH", report_path)
    monkeypatch.setattr(live_backtest, "SUMMARY_PATH", summary_path)

    report = {
        "result": "complete",
        "target_opportunities": 120,
        "opportunities_attempted": 120,
        "review_passed": 118,
        "review_failed": 1,
        "queue_needs_review": 1,
        "queue_empty": 0,
        "exceptions": 0,
        "unique_topics_attempted": 120,
        "elapsed_seconds": 1800,
    }

    live_backtest._write_report(report)

    assert "Opportunities requiring manual review: 1" in summary_path.read_text(encoding="utf-8")
    assert '"queue_needs_review": 1' in report_path.read_text(encoding="utf-8")


def test_fixed_backtest_parameters_cannot_be_changed():
    live_backtest._validate_parameters(30, 4, 120, 19_800)
    with pytest.raises(ValueError, match="fixed to 30 days"):
        live_backtest._validate_parameters(7, 4, 28, 19_800)
    with pytest.raises(ValueError, match="runtime"):
        live_backtest._validate_parameters(30, 4, 120, 20_000)
