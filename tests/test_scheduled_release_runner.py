import hashlib
import json
from datetime import datetime, timedelta, timezone

import pytest

from src import scheduled_release_runner as runner
from src.pipeline_contract import REQUIRED_GATES, aggregate_gate_results, build_pipeline_contract, make_gate_result


def _job(index):
    return {
        "topic_id": f"vendor-{index:03d}-pricing",
        "title": f"Vendor {index:03d} Pricing Guide",
        "research_prompt": f"Research the official pricing and usage terms for vendor {index:03d}.",
        "source_url": f"https://vendor{index:03d}.example/pricing",
        "approved_domains": [f"vendor{index:03d}.example"],
        "vendor_domains": [f"vendor{index:03d}.example"],
        "additional_source_urls": [],
        "primary_keyword": f"Vendor {index:03d} pricing",
        "word_target": 800,
    }


def _article(job):
    content = f"<p>Verified and reviewed pricing details for {job['topic_id']}.</p>"
    digest = hashlib.sha256(
        job["title"].encode("utf-8") + b"\0" + content.encode("utf-8")
    ).hexdigest()
    contract = build_pipeline_contract(job["title"], job["research_prompt"], job["word_target"])
    quality = {
        "passed": True,
        "errors": [],
        "warnings": [],
        "unsupported_numbers": [],
        "unsupported_claim_phrases": [],
        "missing_evidence_sections": [],
        "duplicate_article_ids": [],
        "article_sha256": digest,
        "pipeline_contract_id": contract["contract_id"],
        "gate_report": aggregate_gate_results(
            [make_gate_result(name, "PASS", required=True) for name in REQUIRED_GATES]
        ),
    }
    article_record = {"title": job["title"], "article": content}
    payload = {
        "topic_id": job["topic_id"],
        "title": job["title"],
        "article": article_record,
        "quality": quality,
        "pipeline_contract": contract,
        "approved_for_review": True,
        "article_sha256": digest,
    }
    return payload


def _set_live_environment(monkeypatch):
    # Keep scheduler behavior tests small; a dedicated test verifies the production 1000-idea gate.
    monkeypatch.setattr(runner, "MINIMUM_LIVE_QUEUE_IDEAS", 1)
    monkeypatch.setenv("AUTOMATION_ENABLED", "true")
    monkeypatch.setenv("ALLOW_WORDPRESS_SCHEDULING", "true")
    monkeypatch.setenv("SPL_SCHEDULED_RELEASE_CONFIRMATION", runner.SCHEDULE_APPROVAL_TOKEN)
    monkeypatch.setenv("GEMINI_API_KEY", "test-only-not-a-real-key")
    monkeypatch.setenv("WP_PRODUCTION_URL", "https://saaspricinglab.com")
    monkeypatch.setenv("WP_PRODUCTION_USERNAME", "saas_publisher")
    monkeypatch.setenv("WP_PRODUCTION_APP_PASSWORD", "test-only-not-a-real-password")
    # CI enables approved continuation at job scope; ordinary scheduler tests
    # must opt out unless they explicitly test the continuation path.
    monkeypatch.setenv("SPL_CONTINUATION_APPROVED", "false")
    monkeypatch.setenv("SPL_CONTINUATION_DEPTH", "0")
    for name in (
        "ALLOW_WORDPRESS_DRAFTS",
        "ALLOW_AUTOPUBLISH",
        "ALLOW_PRODUCTION_PUBLISHING",
        "ALLOW_AUTOUPDATE",
        "ALLOW_OUTREACH",
    ):
        monkeypatch.setenv(name, "false")


def _prepare_paths(monkeypatch, tmp_path, jobs):
    progress = tmp_path / "data" / "progress.json"
    ledger = tmp_path / "data" / "gemini_usage.json"
    progress.parent.mkdir(parents=True)
    progress.write_text('{"version":1,"topics":{}}', encoding="utf-8")
    ledger.write_text('{"version":1,"days":{},"months":{}}', encoding="utf-8")
    monkeypatch.setattr(runner, "PROGRESS_PATH", progress)
    monkeypatch.setattr(runner, "LEDGER_PATH", ledger)
    queue_path = tmp_path / "config" / "article_jobs.json"
    queue_path.parent.mkdir(parents=True, exist_ok=True)
    queue_path.write_text(json.dumps(jobs), encoding="utf-8")
    monkeypatch.setattr(runner, "QUEUE_PATH", queue_path)
    monkeypatch.setattr(runner.job_runner, "load_article_jobs", lambda: jobs)
    monkeypatch.setattr(runner.job_runner, "validate_queue_topic_distinctness", lambda selected: True)
    monkeypatch.setattr(runner, "run_diagnostics", lambda: {"healthy": True})
    return progress, ledger


def test_preflight_accepts_118_available_ideas_without_paid_calls_or_wordpress(monkeypatch, tmp_path):
    jobs = [_job(index) for index in range(118)]
    _prepare_paths(monkeypatch, tmp_path, jobs)
    monkeypatch.setenv("AUTOMATION_ENABLED", "false")
    monkeypatch.setenv("ALLOW_WORDPRESS_SCHEDULING", "false")
    calls = []
    monkeypatch.setattr(runner.job_runner, "run_configured_job", lambda **kwargs: calls.append(kwargs))
    result = runner.prepare_scheduled_release()
    assert result["queue_size"] == 118
    assert result["idea_shortfall"] == 2
    assert result["remaining_to_generate"] == 120
    assert result["paid_model_calls"] == 0
    assert result["wordpress_actions"] == 0
    assert calls == []


def test_preflight_reports_queue_without_paid_calls_or_wordpress_actions(monkeypatch, tmp_path):
    jobs = [_job(index) for index in range(120)]
    _prepare_paths(monkeypatch, tmp_path, jobs)
    monkeypatch.setenv("AUTOMATION_ENABLED", "false")
    monkeypatch.setenv("ALLOW_WORDPRESS_SCHEDULING", "false")
    calls = []
    monkeypatch.setattr(runner.job_runner, "run_configured_job", lambda **kwargs: calls.append(kwargs))
    result = runner.prepare_scheduled_release()
    assert result["queue_size"] == 120
    assert result["queue_capacity"] == 1000
    assert result["minimum_live_queue_ideas"] == 1
    assert result["live_queue_capacity_ready"] is True
    assert result["live_queue_capacity_shortfall"] == 0
    assert result["buffer_ideas"] == 0
    assert result["remaining_to_generate"] == 120
    assert result["paid_model_calls"] == 0
    assert result["wordpress_actions"] == 0
    assert calls == []


def test_live_scheduler_schedules_each_article_before_generating_the_next(monkeypatch, tmp_path):
    jobs = [_job(index) for index in range(120)]
    progress, _ = _prepare_paths(monkeypatch, tmp_path, jobs)
    _set_live_environment(monkeypatch)
    payloads = {job["topic_id"]: _article(job) for job in jobs}
    monkeypatch.setattr(
        runner.job_runner,
        "_job_inputs_match",
        lambda job, checkpoint: True,
    )
    monkeypatch.setattr(
        runner,
        "get_topic_progress",
        lambda topic_id, path: {
            "status": "completed",
            "checkpoint_data": {
                "article": payloads[topic_id]["article"],
                "quality": payloads[topic_id]["quality"],
            },
        },
    )
    generation_calls = []
    def generate(**kwargs):
        generation_calls.append(kwargs)
        return {
            "topic_id": jobs[len(generation_calls) - 1]["topic_id"],
            "status": "review_passed",
            "article_result": payloads[jobs[len(generation_calls) - 1]["topic_id"]],
        }
    monkeypatch.setattr(runner.job_runner, "run_configured_job", generate)

    class FakeClient:
        def __init__(self):
            self.calls = []
        def create_scheduled_post(self, topic_id, title, content, scheduled_at):
            assert scheduled_at > datetime.now(timezone.utc)
            self.calls.append((topic_id, title, content, scheduled_at))
            return {"post_id": 1000 + len(self.calls), "recovered": False}
    client = FakeClient()
    schedule_path = tmp_path / "data" / "scheduled_release_calendar.json"
    report_path = tmp_path / "artifacts" / "report.json"
    monkeypatch.setattr(runner, "REPORT_PATH", report_path)

    report = runner.run_scheduled_release(
        progress_path=progress,
        schedule_path=schedule_path,
        client_factory=lambda: client,
        now=datetime.now(timezone.utc).replace(microsecond=0),
    )

    assert len(generation_calls) == 120
    assert all(call["include_article_result"] is True for call in generation_calls)
    assert len(client.calls) == 120
    assert report["result"] == "scheduled"
    assert report["articles_passing_review"] == 120
    assert report["total_posts_scheduled"] == 120
    assert report["immediate_publications"] == 0
    assert report["release_interval_hours"] == 6
    assert report_path.is_file()


def test_quality_failure_is_skipped_and_119_passing_articles_are_scheduled(monkeypatch, tmp_path):
    jobs = [_job(index) for index in range(120)]
    progress, _ = _prepare_paths(monkeypatch, tmp_path, jobs)
    _set_live_environment(monkeypatch)
    payloads = {job["topic_id"]: _article(job) for job in jobs}
    monkeypatch.setattr(runner.job_runner, "_job_inputs_match", lambda job, checkpoint: True)
    monkeypatch.setattr(
        runner,
        "get_topic_progress",
        lambda topic_id, path: {
            "status": "completed",
            "checkpoint_data": {
                "article": payloads[topic_id]["article"],
                "quality": payloads[topic_id]["quality"],
            },
        },
    )
    calls_to_generate = []

    def generate(**kwargs):
        calls_to_generate.append(kwargs)
        topic_id = jobs[len(calls_to_generate) - 1]["topic_id"]
        if len(calls_to_generate) == 1:
            return {"topic_id": topic_id, "status": "review_failed"}
        return {"topic_id": topic_id, "status": "review_passed", "article_result": payloads[topic_id]}

    monkeypatch.setattr(runner.job_runner, "run_configured_job", generate)

    class FakeClient:
        def __init__(self):
            self.calls = []

        def create_scheduled_post(self, topic_id, title, content, scheduled_at):
            self.calls.append((topic_id, title, content, scheduled_at))
            return {"post_id": 500 + len(self.calls), "recovered": False}

    client = FakeClient()
    report_path = tmp_path / "artifacts" / "report.json"
    monkeypatch.setattr(runner, "REPORT_PATH", report_path)
    report = runner.run_scheduled_release(
        progress_path=progress,
        schedule_path=tmp_path / "calendar.json",
        client_factory=lambda: client,
        now=datetime.now(timezone.utc).replace(microsecond=0),
    )

    assert len(calls_to_generate) == 120
    assert len(client.calls) == 119
    assert report["result"] == "stopped_retryable_topics"
    assert report["articles_passing_review"] == 119
    assert report["articles_shortfall"] == 1
    assert report["wordpress_posts_scheduled_this_run"] == 119
    assert report["total_posts_scheduled"] == 119
    assert report["continuation_requested"] is False
    assert report_path.is_file()



def test_exhausted_queue_schedules_119_passing_articles_then_stops(monkeypatch, tmp_path):
    jobs = [_job(index) for index in range(1000)]
    progress_path, _ = _prepare_paths(monkeypatch, tmp_path, jobs)
    _set_live_environment(monkeypatch)
    completed_ids = [job["topic_id"] for job in jobs[:119]]
    records = {
        topic_id: {"status": "completed", "completed_steps": []}
        for topic_id in completed_ids
    }
    records.update({
        job["topic_id"]: {
            "status": "failed",
            "completed_steps": [],
            "checkpoint_data": {
                "failure": {"attempt_count": runner.job_runner.MAX_TOPIC_ATTEMPTS}
            },
        }
        for job in jobs[119:]
    })
    monkeypatch.setattr(
        runner,
        "_prepare_state",
        lambda target: {
            "queue_size": 1000,
            "already_reviewed": 119,
            "already_reviewed_topic_ids": completed_ids,
            "manual_review_topic_ids": [],
            "invalid_completed_topic_ids": [],
            "already_published_topic_ids": [],
            "quarantined_topic_ids": [],
        },
    )
    monkeypatch.setattr(
        runner,
        "load_progress",
        lambda *args, **kwargs: {"version": 1, "topics": records},
    )
    payloads = {job["topic_id"]: _article(job) for job in jobs[:119]}
    monkeypatch.setattr(runner, "load_topics", lambda: {"version": 1, "topics": {}})
    monkeypatch.setattr(runner.job_runner, "_job_inputs_match", lambda job, checkpoint: True)
    monkeypatch.setattr(
        runner,
        "get_topic_progress",
        lambda topic_id, path: {
            "status": "completed",
            "checkpoint_data": {
                "article": payloads[topic_id]["article"],
                "quality": payloads[topic_id]["quality"],
            },
        },
    )
    class FakeClient:
        def __init__(self):
            self.calls = []
        def create_scheduled_post(self, topic_id, title, content, scheduled_at):
            self.calls.append((topic_id, title, content, scheduled_at))
            return {"post_id": 7000 + len(self.calls), "recovered": False}
    client = FakeClient()
    monkeypatch.setattr(
        runner.job_runner,
        "run_configured_job",
        lambda **kwargs: {"status": "queue_empty"},
    )
    report_path = tmp_path / "artifacts" / "report.json"
    schedule_path = tmp_path / "calendar.json"
    monkeypatch.setattr(runner, "REPORT_PATH", report_path)

    report = runner.run_scheduled_release(
        progress_path=progress_path,
        schedule_path=schedule_path,
        client_factory=lambda: client,
    )

    assert report["result"] == "stopped_queue_exhausted"
    assert report["articles_passing_review"] == 119
    assert report["articles_shortfall"] == 1
    assert report["ideas_unattempted_total"] == 0
    assert report["ideas_remaining_unattempted"] == 0
    assert report["ideas_remaining_unattempted_ids"] == []
    assert report["ideas_retryable_failed_total"] == 0
    assert report["continuation_requested"] is False
    assert report["wordpress_posts_scheduled_this_run"] == 119
    assert report["total_posts_scheduled"] == 119
    assert schedule_path.is_file()
    assert report_path.is_file()




def test_incomplete_reviewed_article_checkpoint_fails_before_calendar_or_wordpress(monkeypatch, tmp_path):
    jobs = [_job(index) for index in range(1000)]
    progress_path, _ = _prepare_paths(monkeypatch, tmp_path, jobs)
    _set_live_environment(monkeypatch)
    completed_ids = [job["topic_id"] for job in jobs[:120]]
    monkeypatch.setattr(
        runner,
        "_prepare_state",
        lambda target: {
            "queue_size": 1000,
            "already_reviewed": 120,
            "already_reviewed_topic_ids": completed_ids,
            "manual_review_topic_ids": [],
            "invalid_completed_topic_ids": [],
            "already_published_topic_ids": [],
            "quarantined_topic_ids": [],
        },
    )
    monkeypatch.setattr(runner, "load_topics", lambda: {"version": 1, "topics": {}})
    monkeypatch.setattr(runner, "get_topic_progress", lambda topic_id, path: None)
    schedule_path = tmp_path / "calendar.json"

    with pytest.raises(RuntimeError, match="has not completed the article quality pipeline"):
        runner.run_scheduled_release(
            progress_path=progress_path,
            schedule_path=schedule_path,
            client_factory=lambda: pytest.fail("WordPress must not be contacted"),
        )

    assert not schedule_path.exists()



def test_130_ideas_allow_ten_failures_and_still_schedule_120_passes(monkeypatch, tmp_path):
    jobs = [_job(index) for index in range(130)]
    progress, _ = _prepare_paths(monkeypatch, tmp_path, jobs)
    _set_live_environment(monkeypatch)
    payloads = {job["topic_id"]: _article(job) for job in jobs}
    monkeypatch.setattr(runner.job_runner, "_job_inputs_match", lambda job, checkpoint: True)
    monkeypatch.setattr(
        runner,
        "get_topic_progress",
        lambda topic_id, path: {
            "status": "completed",
            "checkpoint_data": {
                "article": payloads[topic_id]["article"],
                "quality": payloads[topic_id]["quality"],
            },
        },
    )
    generation_calls = []
    def generate(**kwargs):
        generation_calls.append(kwargs)
        index = len(generation_calls) - 1
        topic_id = jobs[index]["topic_id"]
        saved = json.loads(progress.read_text(encoding="utf-8"))
        saved["topics"][topic_id] = {
            "status": "needs_review" if index < 10 else "completed",
            "completed_steps": [],
        }
        progress.write_text(json.dumps(saved), encoding="utf-8")
        if index < 10:
            return {"topic_id": topic_id, "status": "review_failed"}
        return {"topic_id": topic_id, "status": "review_passed", "article_result": payloads[topic_id]}

    monkeypatch.setattr(runner.job_runner, "run_configured_job", generate)

    class FakeClient:
        def __init__(self):
            self.calls = []
        def create_scheduled_post(self, topic_id, title, content, scheduled_at):
            self.calls.append((topic_id, title, content, scheduled_at))
            return {"post_id": 900 + len(self.calls), "recovered": False}

    client = FakeClient()
    monkeypatch.setattr(runner, "REPORT_PATH", tmp_path / "artifacts" / "report.json")
    report = runner.run_scheduled_release(
        progress_path=progress,
        schedule_path=tmp_path / "calendar.json",
        client_factory=lambda: client,
        now=datetime.now(timezone.utc).replace(microsecond=0),
    )
    assert len(generation_calls) == 130
    assert len(client.calls) == 120
    assert report["articles_passing_review"] == 120
    assert report["articles_shortfall"] == 0
    assert report["articles_skipped"] == 10
    assert report["total_posts_scheduled"] == 120


def test_short_queue_schedules_each_passing_article_then_reports_shortfall(monkeypatch, tmp_path):
    jobs = [_job(index) for index in range(118)]
    progress, _ = _prepare_paths(monkeypatch, tmp_path, jobs)
    _set_live_environment(monkeypatch)
    payloads = {job["topic_id"]: _article(job) for job in jobs}
    monkeypatch.setattr(runner.job_runner, "_job_inputs_match", lambda job, checkpoint: True)
    monkeypatch.setattr(
        runner,
        "get_topic_progress",
        lambda topic_id, path: {
            "status": "completed",
            "checkpoint_data": {
                "article": payloads[topic_id]["article"],
                "quality": payloads[topic_id]["quality"],
            },
        },
    )
    calls = []
    def generate(**kwargs):
        calls.append(kwargs)
        index = len(calls) - 1
        topic_id = jobs[index]["topic_id"]
        saved = json.loads(progress.read_text(encoding="utf-8"))
        saved["topics"][topic_id] = {"status": "completed", "completed_steps": []}
        progress.write_text(json.dumps(saved), encoding="utf-8")
        return {"topic_id": topic_id, "status": "review_passed", "article_result": payloads[topic_id]}

    monkeypatch.setattr(runner.job_runner, "run_configured_job", generate)

    class FakeClient:
        def __init__(self):
            self.calls = []
        def create_scheduled_post(self, topic_id, title, content, scheduled_at):
            self.calls.append(topic_id)
            return {"post_id": 1200 + len(self.calls), "recovered": False}

    client = FakeClient()
    monkeypatch.setattr(runner, "REPORT_PATH", tmp_path / "artifacts" / "report.json")
    report = runner.run_scheduled_release(
        progress_path=progress,
        schedule_path=tmp_path / "calendar.json",
        client_factory=lambda: client,
        now=datetime.now(timezone.utc).replace(microsecond=0),
    )
    assert len(calls) == 118
    assert len(client.calls) == 118
    assert report["articles_passing_review"] == 118
    assert report["articles_shortfall"] == 2
    assert report["wordpress_posts_scheduled_this_run"] == 118
    assert report["total_posts_scheduled"] == 118
    assert report["continuation_requested"] is False
    assert report["result"] == "stopped_queue_exhausted"
    assert (tmp_path / "calendar.json").is_file()


def test_live_run_requires_exact_approval_and_separate_scheduling_gate(monkeypatch):
    _set_live_environment(monkeypatch)
    monkeypatch.setenv("SPL_SCHEDULED_RELEASE_CONFIRMATION", "yes")
    with pytest.raises(PermissionError, match="Exact owner approval"):
        runner._validate_safety(require_live=True)
    monkeypatch.setenv("SPL_SCHEDULED_RELEASE_CONFIRMATION", runner.SCHEDULE_APPROVAL_TOKEN)
    monkeypatch.setenv("ALLOW_AUTOPUBLISH", "true")
    with pytest.raises(PermissionError, match="must remain disabled"):
        runner._validate_safety(require_live=True)

def test_130_idea_queue_stops_after_120_passes_and_leaves_ten_backups_unattempted(monkeypatch, tmp_path):
    jobs = [_job(index) for index in range(130)]
    progress, _ = _prepare_paths(monkeypatch, tmp_path, jobs)
    _set_live_environment(monkeypatch)
    payloads = {job["topic_id"]: _article(job) for job in jobs}
    monkeypatch.setattr(runner.job_runner, "_job_inputs_match", lambda job, checkpoint: True)

    def load_completed(topic_id, path):
        index = int(topic_id.split("-")[1])
        if index >= 120:
            pytest.fail("The ten unused backup ideas must not be inspected.")
        return {
            "status": "completed",
            "checkpoint_data": {
                "article": payloads[topic_id]["article"],
                "quality": payloads[topic_id]["quality"],
            },
        }

    monkeypatch.setattr(runner, "get_topic_progress", load_completed)
    calls = []

    def generate(**kwargs):
        calls.append(kwargs)
        job = jobs[len(calls) - 1]
        saved = json.loads(progress.read_text(encoding="utf-8"))
        saved["topics"][job["topic_id"]] = {"status": "completed", "completed_steps": []}
        progress.write_text(json.dumps(saved), encoding="utf-8")
        return {
            "topic_id": job["topic_id"],
            "status": "review_passed",
            "article_result": payloads[job["topic_id"]],
        }

    monkeypatch.setattr(runner.job_runner, "run_configured_job", generate)

    class FakeClient:
        def __init__(self):
            self.calls = []

        def create_scheduled_post(self, topic_id, title, content, scheduled_at):
            self.calls.append(topic_id)
            return {"post_id": 2000 + len(self.calls), "recovered": False}

    client = FakeClient()
    monkeypatch.setattr(runner, "REPORT_PATH", tmp_path / "artifacts" / "report.json")
    report = runner.run_scheduled_release(
        progress_path=progress,
        schedule_path=tmp_path / "calendar.json",
        client_factory=lambda: client,
        now=datetime.now(timezone.utc).replace(microsecond=0),
    )

    assert len(calls) == 120
    assert len(client.calls) == 120
    assert report["articles_passing_review"] == 120
    assert report["ideas_remaining_unattempted"] == 10
    assert report["ideas_attempted_this_run"] == 120
    assert report["ideas_remaining_unattempted_ids"] == [
        job["topic_id"] for job in jobs[120:]
    ]

def test_preflight_counts_only_completed_articles_with_verified_content_and_quality(monkeypatch, tmp_path):
    jobs = [_job(0), _job(1)]
    _prepare_paths(monkeypatch, tmp_path, jobs)
    valid_payload = _article(jobs[0])
    invalid_payload = _article(jobs[1])
    invalid_payload["quality"] = {**invalid_payload["quality"], "passed": False}

    def saved_record(job, payload):
        contract = build_pipeline_contract(
            job["title"], job["research_prompt"], job["word_target"]
        )
        pipeline_inputs = {
            "title": job["title"],
            "research_prompt": job["research_prompt"],
            "source_url": job["source_url"],
            "additional_source_urls": job["additional_source_urls"],
            "approved_domains": sorted(
                runner.job_runner.expand_approved_domains(job["approved_domains"])
            ),
            "vendor_domains": sorted(
                runner.job_runner.normalize_approved_domains(job["vendor_domains"])
            ),
            "source_role_version": runner.job_runner.SOURCE_ROLE_VERSION,
            "discovery_policy_version": runner.job_runner.DISCOVERY_POLICY_VERSION,
            "primary_keyword": job["primary_keyword"],
            "word_target": job["word_target"],
            "pipeline_contract_id": contract["contract_id"],
            "research_policy_id": contract["research_policy_id"],
            "editorial_policy_id": contract["editorial_policy_id"],
        }
        return {
            "status": "completed",
            "checkpoint_data": {
                "pipeline_inputs": pipeline_inputs,
                "article": payload["article"],
                "quality": payload["quality"],
            },
        }

    monkeypatch.setattr(
        runner,
        "load_progress",
        lambda *args, **kwargs: {
            "version": 1,
            "topics": {
                jobs[0]["topic_id"]: saved_record(jobs[0], valid_payload),
                jobs[1]["topic_id"]: saved_record(jobs[1], invalid_payload),
            },
        },
    )
    result = runner._prepare_state(runner.TARGET_ARTICLES)
    assert result["already_reviewed"] == 1
    assert result["already_reviewed_topic_ids"] == [jobs[0]["topic_id"]]
    assert result["invalid_completed_topic_ids"] == [jobs[1]["topic_id"]]



@pytest.mark.parametrize("depth,expected", [(0, True), (runner.MAX_CONTINUATION_DEPTH, False)])
def test_runtime_limit_returns_checkpoint_and_only_authorizes_bounded_continuation(
    monkeypatch, tmp_path, depth, expected
):
    jobs = [_job(0)]
    progress, _ = _prepare_paths(monkeypatch, tmp_path, jobs)
    _set_live_environment(monkeypatch)
    monkeypatch.setenv("SPL_CONTINUATION_APPROVED", "true")
    monkeypatch.setenv("SPL_CONTINUATION_DEPTH", str(depth))
    monkeypatch.setenv("GITHUB_RUN_ID", "987654")
    ticks = iter([100.0, 101.0])
    monkeypatch.setattr(runner.time, "monotonic", lambda: next(ticks))
    monkeypatch.setattr(runner, "MAX_GENERATION_RUNTIME_SECONDS", 0.5)
    monkeypatch.setattr(runner, "REPORT_PATH", tmp_path / "artifacts" / "report.json")
    generated = []
    monkeypatch.setattr(
        runner.job_runner, "run_configured_job",
        lambda **kwargs: generated.append(kwargs),
    )

    report = runner.run_scheduled_release(
        progress_path=progress,
        schedule_path=tmp_path / "calendar.json",
        client_factory=lambda: pytest.fail("WordPress must not be contacted before generation completes"),
    )

    assert report["result"] == "stopped_runtime_limit"
    assert report["stop_reason"] == "overall_generation_deadline_reached"
    assert report["continuation_requested"] is expected
    assert report["continuation_approved"] is True
    assert report["continuation_depth"] == depth
    assert report["continuation_source_run_id"] == "987654"
    assert report["articles_passing_review"] == 0
    assert report["wordpress_posts_scheduled_this_run"] == 0
    assert generated == []
    persisted = json.loads((tmp_path / "artifacts" / "report.json").read_text(encoding="utf-8"))
    assert persisted == report


def test_preflight_accepts_up_to_1000_ideas_without_paid_calls_or_wordpress(monkeypatch, tmp_path):
    jobs = [_job(index) for index in range(1000)]
    _prepare_paths(monkeypatch, tmp_path, jobs)
    monkeypatch.setenv("AUTOMATION_ENABLED", "false")
    monkeypatch.setenv("ALLOW_WORDPRESS_SCHEDULING", "false")
    result = runner.prepare_scheduled_release()
    assert result["queue_size"] == 1000
    assert result["queue_capacity"] == 1000
    assert result["minimum_live_queue_ideas"] == 1
    assert result["live_queue_capacity_ready"] is True
    assert result["live_queue_capacity_shortfall"] == 0
    assert result["idea_shortfall"] == 0
    assert result["paid_model_calls"] == 0
    assert result["wordpress_actions"] == 0


def test_preflight_rejects_idea_queue_over_1000(monkeypatch, tmp_path):
    jobs = [_job(index) for index in range(1051)]
    _prepare_paths(monkeypatch, tmp_path, jobs)
    monkeypatch.setenv("AUTOMATION_ENABLED", "false")
    monkeypatch.setenv("ALLOW_WORDPRESS_SCHEDULING", "false")
    with pytest.raises(RuntimeError, match="between 1 and 1000"):
        runner.prepare_scheduled_release()


def test_live_generation_can_start_with_a_queue_smaller_than_1000(monkeypatch, tmp_path):
    jobs = [_job(index) for index in range(130)]
    progress, _ = _prepare_paths(monkeypatch, tmp_path, jobs)
    _set_live_environment(monkeypatch)
    generation_calls = []
    monkeypatch.setattr(
        runner.job_runner,
        "run_configured_job",
        lambda **kwargs: generation_calls.append(kwargs) or {"status": "queue_empty"},
    )

    report = runner.run_scheduled_release(
        progress_path=progress,
        schedule_path=tmp_path / "calendar.json",
        client_factory=lambda: pytest.fail("No article passed; WordPress must not be contacted"),
    )

    assert len(generation_calls) == 1
    assert report["preflight"]["queue_size"] == 130
    assert report["result"] == "stopped_retryable_topics"
    assert not (tmp_path / "calendar.json").exists()



def test_progress_accounting_reports_cumulative_attempts_failures_and_unused_ideas(tmp_path):
    jobs = [_job(index) for index in range(8)]
    progress_path = tmp_path / "progress.json"
    records = {
        jobs[0]["topic_id"]: {"status": "completed", "completed_steps": []},
        jobs[1]["topic_id"]: {
            "status": "failed", "completed_steps": [],
            "checkpoint_data": {"failure": {"attempt_count": 1}},
        },
        jobs[2]["topic_id"]: {"status": "needs_review", "completed_steps": []},
        jobs[3]["topic_id"]: {"status": "in_progress", "completed_steps": []},
        jobs[4]["topic_id"]: {"status": "published", "article_id": "post-5", "completed_steps": []},
        jobs[6]["topic_id"]: {
            "status": "failed", "completed_steps": [],
            "checkpoint_data": {"failure": {"attempt_count": runner.job_runner.MAX_TOPIC_ATTEMPTS}},
        },
    }
    progress_path.write_text(
        json.dumps({
            "version": 1,
            "topics": records,
            "invalid_topics": {jobs[5]["topic_id"]: {"damaged": True}},
        }),
        encoding="utf-8",
    )

    report = runner._progress_accounting(jobs, progress_path, articles_passing_review=1)

    assert report["ideas_attempted_total"] == 6
    assert report["ideas_failed_total"] == 3
    assert report["ideas_retryable_failed_total"] == 1
    assert report["ideas_retryable_failed_topic_ids"] == [jobs[1]["topic_id"]]
    assert report["ideas_in_progress_total"] == 1
    assert report["ideas_published_total"] == 1
    assert report["ideas_quarantined_total"] == 1
    assert report["ideas_unattempted_total"] == 1
    assert report["ideas_unattempted_topic_ids"] == [jobs[7]["topic_id"]]
    assert report["pipeline_successful_topics_total"] == 2
    assert report["observed_pass_rate"] == round(2 / 6, 4)



def test_failed_topics_are_skipped_without_automatic_retry_when_queue_exhausted(
    monkeypatch, tmp_path
):
    jobs = [_job(0), _job(1)]
    progress, _ = _prepare_paths(monkeypatch, tmp_path, jobs)
    _set_live_environment(monkeypatch)
    monkeypatch.setenv("SPL_CONTINUATION_APPROVED", "true")
    monkeypatch.setenv("SPL_CONTINUATION_DEPTH", "0")
    monkeypatch.setenv("GITHUB_RUN_ID", "987655")
    monkeypatch.setattr(runner, "REPORT_PATH", tmp_path / "artifacts" / "report.json")
    calls = []

    def fail_one_topic(**kwargs):
        topic_id = jobs[len(calls)]["topic_id"]
        calls.append(topic_id)
        saved = json.loads(progress.read_text(encoding="utf-8"))
        saved["topics"][topic_id] = {
            "status": "failed",
            "completed_steps": [],
        }
        progress.write_text(json.dumps(saved), encoding="utf-8")
        return {
            "topic_id": topic_id,
            "status": "article_failed",
            "failure_reason": "test_source_failure",
        }

    monkeypatch.setattr(runner.job_runner, "run_configured_job", fail_one_topic)

    report = runner.run_scheduled_release(
        progress_path=progress,
        schedule_path=tmp_path / "calendar.json",
        client_factory=lambda: pytest.fail("WordPress must wait until generation is complete"),
    )

    assert calls == [job["topic_id"] for job in jobs]
    assert report["result"] == "stopped_queue_exhausted"
    assert report["stop_reason"] == "no_eligible_ideas_remaining"
    assert report["continuation_requested"] is False
    assert report["ideas_unattempted_total"] == 0
    assert report["ideas_retryable_failed_total"] == 2
    assert report["articles_passing_review"] == 0
    assert report["wordpress_posts_scheduled_this_run"] == 0


def test_one_article_test_selects_an_unused_idea_and_schedules_it_immediately(monkeypatch, tmp_path):
    jobs = [_job(index) for index in range(3)]
    progress, _ = _prepare_paths(monkeypatch, tmp_path, jobs)
    _set_live_environment(monkeypatch)
    progress.write_text(json.dumps({
        "version": 1,
        "topics": {jobs[0]["topic_id"]: {"status": "in_progress", "completed_steps": []}},
    }), encoding="utf-8")
    monkeypatch.setattr(
        runner,
        "_prepare_state",
        lambda target: {
            "queue_size": 3,
            "already_reviewed": 0,
            "already_reviewed_topic_ids": [],
            "manual_review_topic_ids": [],
            "invalid_completed_topic_ids": [],
            "already_published_topic_ids": [],
            "quarantined_topic_ids": [],
        },
    )
    monkeypatch.setattr(
        runner,
        "load_topics",
        lambda: {"version": 1, "topics": {jobs[1]["topic_id"]: {"title": jobs[1]["title"], "status": "new"}}},
    )
    payload = _article(jobs[2])
    monkeypatch.setattr(runner.job_runner, "_job_inputs_match", lambda job, checkpoint: True)
    monkeypatch.setattr(
        runner,
        "get_topic_progress",
        lambda topic_id, path: {
            "status": "completed",
            "checkpoint_data": {
                "article": payload["article"],
                "quality": payload["quality"],
            },
        } if topic_id == jobs[2]["topic_id"] else None,
    )

    selected_raw_jobs = []
    def generate(**kwargs):
        selected = json.loads(kwargs["raw_job"])
        selected_raw_jobs.extend(selected)
        saved = json.loads(progress.read_text(encoding="utf-8"))
        saved["topics"][jobs[2]["topic_id"]] = {"status": "completed", "completed_steps": []}
        progress.write_text(json.dumps(saved), encoding="utf-8")
        return {
            "topic_id": jobs[2]["topic_id"],
            "status": "review_passed",
            "article_result": payload,
        }
    monkeypatch.setattr(runner.job_runner, "run_configured_job", generate)

    class FakeClient:
        def __init__(self):
            self.calls = []
        def create_scheduled_post(self, topic_id, title, content, scheduled_at):
            self.calls.append((topic_id, title, content, scheduled_at))
            return {"post_id": 8001, "recovered": False}
    client = FakeClient()
    monkeypatch.setattr(runner, "REPORT_PATH", tmp_path / "artifacts" / "report.json")

    report = runner.run_scheduled_release(
        progress_path=progress,
        schedule_path=tmp_path / "calendar.json",
        client_factory=lambda: client,
        now=datetime.now(timezone.utc).replace(microsecond=0),
        target_articles=1,
        test_one_unused_idea=True,
    )

    assert [job["topic_id"] for job in selected_raw_jobs] == [jobs[2]["topic_id"]]
    assert len(client.calls) == 1
    assert client.calls[0][0] == jobs[2]["topic_id"]
    assert report["result"] == "scheduled"
    assert report["target_articles"] == 1
    assert report["total_posts_scheduled"] == 1

    resumed = runner.run_scheduled_release(
        progress_path=progress,
        schedule_path=tmp_path / "calendar.json",
        client_factory=lambda: client,
        now=datetime.now(timezone.utc).replace(microsecond=0),
        target_articles=1,
        test_one_unused_idea=True,
    )
    assert resumed["result"] == "scheduled"
    assert resumed["total_posts_scheduled"] == 1
    assert len(client.calls) == 1
