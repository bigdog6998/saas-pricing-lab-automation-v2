"""Deterministic failure-mode backtests for monthly article capacity.

All pipeline work is replaced with local fixtures. These tests make no network,
Gemini, WordPress, or publishing calls.
"""
import json

from src import job_runner
from src.progress_store import load_progress, save_progress
from src.topic_queue_replenishment import replenish_queue
from scripts.apply_topic_queue_replenishment import _retain_unfinished_jobs


def _job(index):
    return {
        "topic_id": f"vendor-{index:03d}-pricing",
        "title": f"Vendor {index:03d} Pricing Guide",
        "research_prompt": "Use official vendor pricing and product documentation.",
        "source_url": "https://example.com/pricing",
        "approved_domains": ["example.com"],
        "vendor_domains": ["example.com"],
        "primary_keyword": f"Vendor {index:03d} pricing",
        "word_target": 800,
    }


def _pipeline_inputs(job):
    contract = job_runner.build_pipeline_contract(
        job["title"], job["research_prompt"], job["word_target"]
    )
    return {
        "title": job["title"],
        "research_prompt": job["research_prompt"],
        "source_url": job["source_url"],
        "additional_source_urls": job.get("additional_source_urls", []),
        "approved_domains": sorted(
            job_runner.expand_approved_domains(job["approved_domains"])
        ),
        "vendor_domains": sorted(job.get("vendor_domains", [])),
        "source_role_version": job_runner.SOURCE_ROLE_VERSION,
        "discovery_policy_version": job_runner.DISCOVERY_POLICY_VERSION,
        "primary_keyword": job["primary_keyword"],
        "word_target": job["word_target"],
        "pipeline_contract_id": contract["contract_id"],
        "research_policy_id": contract["research_policy_id"],
        "editorial_policy_id": contract["editorial_policy_id"],
    }


def _passing_article():
    return {
        "topic_id": "fixture-topic",
        "approved_for_review": True,
        "published": False,
        "quality": {"passed": True},
        "article": {"title": "Fixture Article", "article": "# Fixture Article"},
    }


def _safe_runner(monkeypatch):
    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_PRODUCTION_PUBLISHING", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOUPDATE", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_OUTREACH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", False)
    monkeypatch.setattr(
        job_runner,
        "create_wordpress_draft",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("Offline backtests must never create WordPress drafts.")
        ),
    )
    monkeypatch.setattr(
        job_runner,
        "create_wordpress_published_post",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("Offline backtests must never publish.")
        ),
    )


def test_30_day_backtest_reports_low_supply_without_fabricating_jobs(
    monkeypatch, tmp_path
):
    _safe_runner(monkeypatch)
    progress_path = tmp_path / "low-supply-progress.json"
    jobs = [_job(index) for index in range(1, 9)]
    calls = []

    def fake_create_article(**kwargs):
        topic_id = kwargs["topic_id"]
        calls.append(topic_id)
        save_progress(
            topic_id,
            ["quality_check"],
            status="completed",
            checkpoint_data={"pipeline_inputs": _pipeline_inputs(kwargs)},
            path=kwargs["progress_path"],
        )
        return _passing_article()

    monkeypatch.setattr(job_runner, "create_article", fake_create_article)

    completed = 0
    empty = 0
    held = 0
    for _day in range(30):
        for _slot in range(4):
            result = job_runner.run_configured_job(
                json.dumps(jobs), progress_path=progress_path
            )
            if result["status"] == "review_passed":
                completed += 1
            elif result["status"] == "queue_empty":
                empty += 1
            else:
                held += 1

    progress = load_progress(progress_path, include_content=False)
    assert completed == 8
    assert empty == 112
    assert held == 0
    assert len(calls) == len(set(calls)) == 8
    assert len(progress["topics"]) == 8
    assert all(
        record["status"] == "completed"
        for record in progress["topics"].values()
    )
    assert all(
        result is False
        for result in (
            job_runner.config.ALLOW_WORDPRESS_DRAFTS,
            job_runner.config.ALLOW_AUTOPUBLISH,
        )
    )


def test_transient_failed_checkpoint_is_retried_and_can_recover(
    monkeypatch, tmp_path
):
    _safe_runner(monkeypatch)
    progress_path = tmp_path / "retry-recovery-progress.json"
    job = _job(1)
    save_progress(
        job["topic_id"],
        [],
        status="failed",
        checkpoint_data={
            "failure": {"attempt_count": 1},
            "pipeline_inputs": _pipeline_inputs(job),
        },
        path=progress_path,
    )
    calls = []

    def fake_create_article(**kwargs):
        calls.append(kwargs["topic_id"])
        save_progress(
            kwargs["topic_id"],
            ["quality_check"],
            status="completed",
            checkpoint_data={"pipeline_inputs": _pipeline_inputs(kwargs)},
            path=kwargs["progress_path"],
        )
        return _passing_article()

    monkeypatch.setattr(job_runner, "create_article", fake_create_article)

    result = job_runner.run_configured_job(
        json.dumps([job]), progress_path=progress_path
    )

    assert result["status"] == "review_passed"
    assert result["topic_id"] == job["topic_id"]
    assert calls == [job["topic_id"]]
    saved = load_progress(progress_path, include_content=False)
    assert saved["topics"][job["topic_id"]]["status"] == "completed"
    assert result["draft_created"] is False
    assert result["published"] is False



def _simulate_90_day_queue_supply(
    schedule_weekdays, additions_per_run=9, initial_queue_size=66
):
    queue = [_job(index) for index in range(1, initial_queue_size + 1)]
    progress = {"version": 1, "topics": {}}
    topics = {"version": 1, "topics": {}}
    next_candidate = initial_queue_size + 1
    processed = []
    queue_empty = 0
    max_queue_size = len(queue)
    additions = 0

    for day in range(90):
        if day % 7 in schedule_weekdays:
            queue, _retired = _retain_unfinished_jobs(
                queue, progress, allow_wordpress_drafts=False
            )
            candidates = [
                _job(index)
                for index in range(
                    next_candidate, next_candidate + additions_per_run
                )
            ]
            next_candidate += additions_per_run
            proposal = replenish_queue(
                current_jobs=queue,
                candidate_jobs=candidates,
                topics=topics,
                progress=progress,
                target_size=120,
            )
            queue = proposal["jobs"]
            additions += len(proposal["added"])
            max_queue_size = max(max_queue_size, len(queue))

        for slot in range(4):
            next_job = next(
                (
                    job for job in queue
                    if job["topic_id"] not in progress["topics"]
                ),
                None,
            )
            if next_job is None:
                queue_empty += 1
                continue
            topic_id = next_job["topic_id"]
            progress["topics"][topic_id] = {
                "status": "published",
                "article_id": f"offline-post-{day:03d}-{slot}",
            }
            processed.append(topic_id)

    return {
        "processed": processed,
        "queue_empty": queue_empty,
        "queue_count": len(queue),
        "max_queue_size": max_queue_size,
        "additions": additions,
    }


def test_90_day_backtest_four_times_weekly_replenishment_sustains_four_per_day():
    four_times_weekly = _simulate_90_day_queue_supply({0, 2, 4, 5})
    once_weekly = _simulate_90_day_queue_supply({0})

    assert len(four_times_weekly["processed"]) == 360
    assert len(set(four_times_weekly["processed"])) == 360
    assert four_times_weekly["queue_empty"] == 0
    assert four_times_weekly["max_queue_size"] <= 120
    assert four_times_weekly["queue_count"] <= 120
    assert four_times_weekly["additions"] > 0

    assert len(once_weekly["processed"]) < 360
    assert once_weekly["queue_empty"] > 0
    assert once_weekly["max_queue_size"] <= 120



def test_90_day_backtest_daily_five_additions_sustain_four_articles_per_day():
    # Four entries in the measured 87-job queue fail the current primary-keyword
    # gate. Start from 83 eligible jobs rather than counting those four. Daily replenishment remains capped at 120.
    daily_five = _simulate_90_day_queue_supply(
        set(range(7)), additions_per_run=5, initial_queue_size=83
    )

    assert len(daily_five["processed"]) == 360
    assert len(set(daily_five["processed"])) == 360
    assert daily_five["queue_empty"] == 0
    assert daily_five["max_queue_size"] <= 120
    assert daily_five["queue_count"] > 0
    assert daily_five["additions"] > 0



def test_90_day_backtest_daily_four_is_break_even_and_three_or_two_exhaust_supply():
    # Four additions/day exactly replace four daily article opportunities.
    # Lower yields consume the revalidated 83-job reserve and must report gaps.
    daily_four = _simulate_90_day_queue_supply(
        set(range(7)), additions_per_run=4, initial_queue_size=83
    )
    daily_three = _simulate_90_day_queue_supply(
        set(range(7)), additions_per_run=3, initial_queue_size=83
    )
    daily_two = _simulate_90_day_queue_supply(
        set(range(7)), additions_per_run=2, initial_queue_size=83
    )

    assert len(daily_four["processed"]) == 360
    assert daily_four["queue_empty"] == 0
    # The simulator retains the four jobs consumed after the final daily
    # replenishment until the next run prunes completed jobs.
    assert daily_four["queue_count"] == 87

    assert len(daily_three["processed"]) == 353
    assert daily_three["queue_empty"] == 7
    assert daily_three["max_queue_size"] <= 120

    assert len(daily_two["processed"]) == 263
    assert daily_two["queue_empty"] == 97
    assert daily_two["max_queue_size"] <= 120


def test_90_day_backtest_uses_observed_seven_additions_per_run_and_stresses_lower_yield():
    # The earlier best measured cycle added seven jobs. The latest cycle added
    # five jobs and left 87 in the queue; at that rate, four weekly runs do not
    # cover the 28 articles consumed each week.
    observed_yield = _simulate_90_day_queue_supply(
        {0, 2, 4, 5}, additions_per_run=7, initial_queue_size=82
    )
    lower_yield = _simulate_90_day_queue_supply(
        {0, 2, 4, 5}, additions_per_run=5, initial_queue_size=87
    )

    assert len(observed_yield["processed"]) == 360
    assert len(set(observed_yield["processed"])) == 360
    assert observed_yield["queue_empty"] == 0
    assert observed_yield["max_queue_size"] <= 120
    assert observed_yield["queue_count"] > 0

    assert len(lower_yield["processed"]) < 360
    assert lower_yield["queue_empty"] > 0
    assert lower_yield["max_queue_size"] <= 120
