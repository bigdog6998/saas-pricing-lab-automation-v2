import json
from urllib.parse import urlsplit

import pytest

from src import job_runner


def pipeline_contract_inputs(job):
    contract = job_runner.build_pipeline_contract(
        job["title"], job["research_prompt"], job["word_target"]
    )
    return {
        "pipeline_contract_id": contract["contract_id"],
        "research_policy_id": contract["research_policy_id"],
        "editorial_policy_id": contract["editorial_policy_id"],
    }


def valid_job():
    return {
        "topic_id": "crm-pricing",
        "title": "CRM Pricing Guide",
        "research_prompt": "Research official CRM pricing and plan limitations.",
        "source_url": "https://example.com/pricing",
        "approved_domains": ["example.com"],
        "vendor_domains": ["example.com"],
        "primary_keyword": "CRM pricing",
        "word_target": 800,
    }


def test_article_queue_accepts_full_120_job_monthly_capacity():
    jobs = [
        {
            **valid_job(),
            "topic_id": f"crm-pricing-{index}",
            "title": f"CRM Vendor {index} Pricing Guide",
            "primary_keyword": f"CRM Vendor {index} pricing",
            "research_prompt": "Research official vendor pricing and product documentation. " * 25,
        }
        for index in range(120)
    ]
    raw = json.dumps(jobs)
    assert len(raw.encode("utf-8")) <= job_runner.MAX_QUEUE_JSON_BYTES
    assert len(job_runner.load_article_jobs(raw)) == 120


def test_article_queue_accepts_130_idea_buffer():
    jobs = [
        {
            **valid_job(),
            "topic_id": f"crm-pricing-{index}",
            "title": f"CRM Vendor {index} Pricing Guide",
            "primary_keyword": f"CRM Vendor {index} pricing",
        }
        for index in range(130)
    ]
    assert len(job_runner.load_article_jobs(json.dumps(jobs))) == 130


def passing_article():
    return {
        "topic_id": "crm-pricing",
        "approved_for_review": True,
        "published": False,
        "quality": {"passed": True},
        "article": {"title": "CRM Pricing Guide", "article": "# CRM Pricing Guide"},
    }


def test_automation_disabled_refuses_to_run(monkeypatch):
    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", False)
    with pytest.raises(PermissionError, match="disabled"):
        job_runner.run_configured_job(json.dumps(valid_job()))


def test_public_auto_publish_flag_fails_closed(monkeypatch):
    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", True)
    with pytest.raises(PermissionError, match="separate production publishing gate"):
        job_runner.run_configured_job(json.dumps(valid_job()))


@pytest.mark.parametrize(
    "job",
    [
        {},
        {**valid_job(), "unexpected": "value"},
        {**valid_job(), "topic_id": "../other-site"},
        {**valid_job(), "approved_domains": []},
        {**valid_job(), "word_target": True},
        {**valid_job(), "title": ""},
    ],
)
def test_invalid_job_is_rejected_before_pipeline(monkeypatch, job):
    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(
        job_runner,
        "create_article",
        lambda **kwargs: pytest.fail("Invalid jobs must not reach the pipeline."),
    )
    with pytest.raises(ValueError):
        job_runner.run_configured_job(json.dumps(job))


def test_generated_comparison_jobs_receive_full_queue_validation(monkeypatch):
    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOUPDATE", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_OUTREACH", False)
    monkeypatch.delenv("ARTICLE_JOBS_JSON", raising=False)
    monkeypatch.delenv("ARTICLE_JOB_JSON", raising=False)
    monkeypatch.setattr(job_runner, "load_article_jobs", lambda raw=None: [valid_job()])
    generated = {
        **valid_job(),
        "topic_id": "generated-comparison",
        "title": "Vendor A vs Vendor B Pricing",
        "approved_domains": [f"vendor{i}.example" for i in range(11)],
        "vendor_domains": [],
        "primary_keyword": "Vendor A vs Vendor B pricing",
        "additional_source_urls": ["https://vendor0.example/pricing"],
    }
    monkeypatch.setattr(
        job_runner,
        "discover_comparison_jobs",
        lambda jobs: [generated],
    )
    monkeypatch.setattr(
        job_runner,
        "create_article",
        lambda **kwargs: pytest.fail(
            "Generated jobs must pass the same schema validation as configured jobs."
        ),
    )

    with pytest.raises(ValueError, match="approved domains are invalid"):
        job_runner.run_configured_job()


def test_expanded_generated_queue_can_exceed_previous_job_limit(monkeypatch):
    # The fixture is a lightweight runner result, not a full publisher contract.
    # This test concerns one-job queue selection, not WordPress draft handoff.
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", False)
    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOUPDATE", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_OUTREACH", False)
    monkeypatch.delenv("ARTICLE_JOBS_JSON", raising=False)
    monkeypatch.delenv("ARTICLE_JOB_JSON", raising=False)
    monkeypatch.setattr(job_runner, "load_article_jobs", lambda raw=None: [valid_job()])
    generated = [
        {
            **valid_job(),
            "topic_id": f"generated-{index}",
            "title": f"Qzxalpha{index} Mnrbeta{index} Pricing Guide",
            "primary_keyword": f"Qzxalpha{index} Mnrbeta{index} pricing",
        }
        for index in range(121)
    ]
    monkeypatch.setattr(job_runner, "discover_comparison_jobs", lambda jobs: generated)
    calls = []
    monkeypatch.setattr(
        job_runner, "create_article",
        lambda **kwargs: calls.append(kwargs) or passing_article(),
    )

    result = job_runner.run_configured_job()

    assert result["status"] == "review_passed"
    assert len(calls) == 1

def test_scheduler_handoff_returns_exact_pipeline_result_without_wordpress_writes(monkeypatch):
    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOUPDATE", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_OUTREACH", False)
    article = passing_article()
    monkeypatch.setattr(job_runner, "create_article", lambda **kwargs: article)
    monkeypatch.setattr(
        job_runner, "create_wordpress_draft",
        lambda *args, **kwargs: pytest.fail("Scheduler handoff must not write to WordPress."),
    )
    result = job_runner.run_configured_job(
        json.dumps(valid_job()),
        include_article_result=True,
    )
    assert result["status"] == "review_passed"
    assert result["article_result"] is article
    assert result["draft_created"] is False
    assert result["published"] is False


def test_scheduler_handoff_refuses_wordpress_draft_or_publish_gates(monkeypatch):
    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", True)
    with pytest.raises(PermissionError, match="WordPress draft and publishing gates"):
        job_runner.run_configured_job(
            json.dumps(valid_job()),
            include_article_result=True,
        )


def test_completed_job_checkpoint_is_invalidated_when_pipeline_contract_changes():
    job = valid_job()
    checkpoint = {
        "pipeline_inputs": {
            "title": job["title"],
            "research_prompt": job["research_prompt"],
            "source_url": job["source_url"],
            "additional_source_urls": [],
            "approved_domains": sorted(job_runner.expand_approved_domains(["example.com"])),
            "vendor_domains": ["example.com"],
            "source_role_version": job_runner.SOURCE_ROLE_VERSION,
            "discovery_policy_version": job_runner.DISCOVERY_POLICY_VERSION,
            "primary_keyword": job["primary_keyword"],
            "word_target": job["word_target"],
            **pipeline_contract_inputs(job),
        }
    }

    assert job_runner._job_inputs_match(job, checkpoint) is True
    checkpoint["pipeline_inputs"].pop("pipeline_contract_id")
    assert job_runner._job_inputs_match(job, checkpoint) is False


def test_job_json_rejects_nonstandard_nan_value():
    raw = json.dumps(valid_job()).replace(
        '"word_target": 800',
        '"word_target": NaN',
    )
    with pytest.raises(ValueError, match="not valid JSON"):
        job_runner.load_article_job(raw)


def test_job_json_size_is_bounded():
    with pytest.raises(ValueError, match="exceeds the allowed size"):
        job_runner.load_article_job(" " * (job_runner.MAX_JOB_JSON_BYTES + 1))


def test_valid_job_runs_one_article_without_creating_a_draft(monkeypatch, tmp_path):
    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", False)
    calls = []

    def fake_create_article(**kwargs):
        calls.append(kwargs)
        return passing_article()

    monkeypatch.setattr(job_runner, "create_article", fake_create_article)
    monkeypatch.setattr(
        job_runner,
        "create_wordpress_draft",
        lambda *args, **kwargs: pytest.fail("Draft creation is disabled."),
    )

    result = job_runner.run_configured_job(
        json.dumps(valid_job()),
        progress_path=tmp_path / "progress.json",
    )

    assert len(calls) == 1
    assert calls[0]["topic_id"] == "crm-pricing"
    assert calls[0]["progress_path"] == tmp_path / "progress.json"
    assert result == {
        "topic_id": "crm-pricing",
        "status": "review_passed",
        "draft_created": False,
        "published": False,
    }


def test_failed_quality_review_never_creates_a_wordpress_draft(monkeypatch):
    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", True)
    article = passing_article()
    article["approved_for_review"] = False
    monkeypatch.setattr(job_runner, "create_article", lambda **kwargs: article)
    monkeypatch.setattr(
        job_runner,
        "create_wordpress_draft",
        lambda *args, **kwargs: pytest.fail("Failed articles must not be drafted."),
    )

    result = job_runner.run_configured_job(json.dumps(valid_job()))
    assert result["status"] == "review_failed"
    assert result["draft_created"] is False
    assert result["published"] is False


def test_passing_article_can_only_be_handed_off_as_a_wordpress_draft(monkeypatch):
    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", True)
    monkeypatch.setattr(job_runner, "create_article", lambda **kwargs: passing_article())
    calls = []

    def fake_create_draft(*args, **kwargs):
        calls.append((args, kwargs))
        return {"post_id": 456, "slug": "spl-crm-pricing", "status": "draft"}

    monkeypatch.setattr(job_runner, "create_wordpress_draft", fake_create_draft)
    result = job_runner.run_configured_job(json.dumps(valid_job()), client="fake-client")

    assert len(calls) == 1
    assert calls[0][0][0] == "crm-pricing"
    assert calls[0][1]["client"] == "fake-client"
    assert result == {
        "topic_id": "crm-pricing",
        "status": "draft_created",
        "draft_created": True,
        "wordpress_post_id": 456,
        "published": False,
    }



def test_job_queue_selects_first_unfinished_topic_and_processes_only_one(
    monkeypatch, tmp_path
):
    from src.progress_store import save_progress

    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOUPDATE", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_OUTREACH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", False)

    path = tmp_path / "progress.json"
    first_job = {**valid_job(), "topic_id": "first-topic"}
    save_progress(
        "first-topic",
        ["quality_check"],
        status="completed",
        checkpoint_data={
            "pipeline_inputs": {
                "title": first_job["title"],
                "research_prompt": first_job["research_prompt"],
                "source_url": first_job["source_url"],
                "additional_source_urls": first_job.get("additional_source_urls", []),
                "approved_domains": sorted(job_runner.expand_approved_domains(["example.com"])),
                "vendor_domains": ["example.com"],
                "source_role_version": job_runner.SOURCE_ROLE_VERSION,
                "discovery_policy_version": job_runner.DISCOVERY_POLICY_VERSION,
                "primary_keyword": first_job["primary_keyword"],
                "word_target": first_job["word_target"],
                **pipeline_contract_inputs(first_job),
            }
        },
        path=path,
    )
    jobs = [
        first_job,
        {**valid_job(), "topic_id": "second-topic", "title": "Second CRM Pricing Guide"},
        {**valid_job(), "topic_id": "third-topic", "title": "Third CRM Pricing Guide"},
    ]
    calls = []
    monkeypatch.setattr(
        job_runner,
        "create_article",
        lambda **kwargs: calls.append(kwargs) or passing_article(),
    )

    result = job_runner.run_configured_job(json.dumps(jobs), progress_path=path)

    assert result["topic_id"] == "second-topic"
    assert len(calls) == 1
    assert calls[0]["topic_id"] == "second-topic"


def test_30_day_four_opportunity_backtest_processes_120_distinct_jobs_once(
    monkeypatch, tmp_path
):
    from src.progress_store import save_progress

    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOUPDATE", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_OUTREACH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", False)

    path = tmp_path / "monthly-backtest-progress.json"
    jobs = [
        {
            **valid_job(),
            "topic_id": f"vendor-{index:04d}-pricing",
            "title": f"Vendor {index:04d} Pricing Guide",
            "primary_keyword": f"Vendor {index:04d} pricing",
        }
        for index in range(1, 121)
    ]
    processed = []

    def fake_create_article(**kwargs):
        job = kwargs
        topic_id = job["topic_id"]
        processed.append(topic_id)
        pipeline_inputs = {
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
            **pipeline_contract_inputs(job),
        }
        save_progress(
            topic_id,
            ["quality_check"],
            status="completed",
            checkpoint_data={"pipeline_inputs": pipeline_inputs},
            path=kwargs["progress_path"],
        )
        return passing_article()

    monkeypatch.setattr(job_runner, "create_article", fake_create_article)
    raw_queue = json.dumps(jobs)

    # 30 days × four six-hour opportunities = 120 single-job invocations.
    for _day in range(30):
        for _slot in range(4):
            result = job_runner.run_configured_job(raw_queue, progress_path=path)
            assert result["status"] == "review_passed"
            assert result["draft_created"] is False
            assert result["published"] is False

    assert len(processed) == 120
    assert len(set(processed)) == 120
    assert processed == [job["topic_id"] for job in jobs]

    empty = job_runner.run_configured_job(raw_queue, progress_path=path)
    assert empty["status"] == "queue_empty"
    assert len(processed) == 120


def test_completed_queue_returns_empty_without_running_pipeline(
    monkeypatch, tmp_path
):
    from src.progress_store import save_progress

    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOUPDATE", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_OUTREACH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", False)
    path = tmp_path / "progress.json"
    job = valid_job()
    save_progress(
        "crm-pricing",
        ["quality_check"],
        status="completed",
        checkpoint_data={
            "pipeline_inputs": {
                "title": job["title"],
                "research_prompt": job["research_prompt"],
                "source_url": job["source_url"],
                "additional_source_urls": job.get("additional_source_urls", []),
                "approved_domains": sorted(job_runner.expand_approved_domains(["example.com"])),
                "vendor_domains": ["example.com"],
                "source_role_version": job_runner.SOURCE_ROLE_VERSION,
                "discovery_policy_version": job_runner.DISCOVERY_POLICY_VERSION,
                "primary_keyword": job["primary_keyword"],
                "word_target": job["word_target"],
                **pipeline_contract_inputs(job),
            }
        },
        path=path,
    )
    monkeypatch.setattr(
        job_runner,
        "create_article",
        lambda **kwargs: pytest.fail("Completed queue should not run again."),
    )

    result = job_runner.run_configured_job(
        json.dumps([job]),
        progress_path=path,
    )
    assert result["status"] == "queue_empty"
    assert result["published"] is False


def test_job_queue_rejects_duplicate_topic_ids():
    jobs = [valid_job(), {**valid_job(), "title": "A different title"}]
    with pytest.raises(ValueError, match="duplicate topic IDs"):
        job_runner.load_article_jobs(json.dumps(jobs))


def test_update_and_outreach_flags_fail_closed(monkeypatch):
    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOUPDATE", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_OUTREACH", False)
    with pytest.raises(PermissionError, match="not implemented"):
        job_runner.run_configured_job(json.dumps(valid_job()))



def test_failed_topic_is_retried_without_an_attempt_ceiling(
    monkeypatch, tmp_path
):
    from src.progress_store import save_progress

    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOUPDATE", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_OUTREACH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", False)

    path = tmp_path / "progress.json"
    first_job = {**valid_job(), "topic_id": "first-topic"}
    save_progress(
        "first-topic",
        [],
        status="failed",
        checkpoint_data={
            "failure": {"attempt_count": 300},
            "pipeline_inputs": {
                "title": first_job["title"],
                "research_prompt": first_job["research_prompt"],
                "source_url": first_job["source_url"],
                "additional_source_urls": first_job.get("additional_source_urls", []),
                "approved_domains": sorted(job_runner.expand_approved_domains(["example.com"])),
                "vendor_domains": ["example.com"],
                "source_role_version": job_runner.SOURCE_ROLE_VERSION,
                "discovery_policy_version": job_runner.DISCOVERY_POLICY_VERSION,
                "primary_keyword": first_job["primary_keyword"],
                "word_target": first_job["word_target"],
                **pipeline_contract_inputs(first_job),
            },
        },
        path=path,
    )
    jobs = [
        first_job,
        {**valid_job(), "topic_id": "second-topic", "title": "Second CRM Pricing Guide"},
    ]
    calls = []
    monkeypatch.setattr(
        job_runner,
        "create_article",
        lambda **kwargs: calls.append(kwargs) or passing_article(),
    )

    result = job_runner.run_configured_job(json.dumps(jobs), progress_path=path)

    assert result["topic_id"] == "second-topic"
    assert len(calls) == 1
    assert calls[0]["topic_id"] == "second-topic"


def test_previously_failed_job_at_attempt_ceiling_is_held_for_review(monkeypatch, tmp_path):
    from src.progress_store import save_progress

    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOUPDATE", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_OUTREACH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", False)

    path = tmp_path / "progress.json"
    job = valid_job()
    save_progress(
        "crm-pricing", [], status="failed",
        checkpoint_data={
            "failure": {"attempt_count": 300},
            "pipeline_inputs": {
                "title": job["title"],
                "research_prompt": job["research_prompt"],
                "source_url": job["source_url"],
                "additional_source_urls": job.get("additional_source_urls", []),
                "approved_domains": sorted(job_runner.expand_approved_domains(["example.com"])),
                "vendor_domains": ["example.com"],
                "source_role_version": job_runner.SOURCE_ROLE_VERSION,
                "discovery_policy_version": job_runner.DISCOVERY_POLICY_VERSION,
                "primary_keyword": job["primary_keyword"],
                "word_target": job["word_target"],
                **pipeline_contract_inputs(job),
            },
        },
        path=path,
    )
    calls = []
    monkeypatch.setattr(
        job_runner, "create_article",
        lambda **kwargs: calls.append(kwargs) or passing_article(),
    )
    result = job_runner.run_configured_job(json.dumps([job]), progress_path=path)
    assert result["status"] == "queue_needs_review"
    assert result["exhausted_topics"] == ["crm-pricing"]
    assert calls == []
    assert result["published"] is False



@pytest.mark.parametrize(
    "failure_record",
    [
        {},
        {"attempt_count": 0},
        {"attempt_count": -1},
        {"attempt_count": True},
        {"attempt_count": "3"},
    ],
)
def test_failed_job_with_invalid_retry_counter_is_held_for_review(
    monkeypatch,
    tmp_path,
    failure_record,
):
    from src.progress_store import save_progress

    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOUPDATE", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_OUTREACH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", False)

    job = valid_job()
    path = tmp_path / "progress.json"
    save_progress(
        job["topic_id"],
        [],
        status="failed",
        checkpoint_data={
            "failure": failure_record,
            "pipeline_inputs": {
                "title": job["title"],
                "research_prompt": job["research_prompt"],
                "source_url": job["source_url"],
                "additional_source_urls": job.get("additional_source_urls", []),
                "approved_domains": sorted(
                    job_runner.expand_approved_domains(["example.com"])
                ),
                "vendor_domains": ["example.com"],
                "source_role_version": job_runner.SOURCE_ROLE_VERSION,
                "discovery_policy_version": job_runner.DISCOVERY_POLICY_VERSION,
                "primary_keyword": job["primary_keyword"],
                "word_target": job["word_target"],
                **pipeline_contract_inputs(job),
            },
        },
        path=path,
    )
    monkeypatch.setattr(
        job_runner,
        "create_article",
        lambda **kwargs: pytest.fail(
            "An invalid retry counter must not permit an automatic retry."
        ),
    )

    result = job_runner.run_configured_job(json.dumps([job]), progress_path=path)
    assert result["status"] == "queue_needs_review"
    assert result["exhausted_topics"] == [job["topic_id"]]
    assert result["published"] is False


def test_needs_review_topic_is_held_until_inputs_change(monkeypatch, tmp_path):
    from src.progress_store import save_progress

    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOUPDATE", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_OUTREACH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", False)
    path = tmp_path / "progress.json"
    job = valid_job()
    save_progress(
        job["topic_id"],
        ["quality_check"],
        status="needs_review",
        checkpoint_data={
            "pipeline_inputs": {
                "title": job["title"],
                "research_prompt": job["research_prompt"],
                "source_url": job["source_url"],
                "additional_source_urls": job.get("additional_source_urls", []),
                "approved_domains": sorted(job_runner.expand_approved_domains(["example.com"])),
                "vendor_domains": ["example.com"],
                "source_role_version": job_runner.SOURCE_ROLE_VERSION,
                "discovery_policy_version": job_runner.DISCOVERY_POLICY_VERSION,
                "primary_keyword": job["primary_keyword"],
                "word_target": job["word_target"],
                **pipeline_contract_inputs(job),
            }
        },
        path=path,
    )
    monkeypatch.setattr(
        job_runner,
        "create_article",
        lambda **kwargs: pytest.fail("Unchanged review failures must be held."),
    )

    result = job_runner.run_configured_job(json.dumps([job]), progress_path=path)
    assert result["status"] == "queue_needs_review"
    assert result["manual_review_topics"] == ["crm-pricing"]


def test_changed_job_inputs_allow_a_needs_review_topic_to_be_retried(
    monkeypatch, tmp_path
):
    from src.progress_store import save_progress

    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOUPDATE", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_OUTREACH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", False)
    path = tmp_path / "progress.json"
    old_job = valid_job()
    save_progress(
        old_job["topic_id"],
        ["quality_check"],
        status="needs_review",
        checkpoint_data={
            "pipeline_inputs": {
                "title": old_job["title"],
                "research_prompt": old_job["research_prompt"],
                "source_url": old_job["source_url"],
                "additional_source_urls": old_job.get("additional_source_urls", []),
                "approved_domains": sorted(job_runner.expand_approved_domains(["example.com"])),
                "vendor_domains": ["example.com"],
                "source_role_version": job_runner.SOURCE_ROLE_VERSION,
                "discovery_policy_version": job_runner.DISCOVERY_POLICY_VERSION,
                "primary_keyword": old_job["primary_keyword"],
                "word_target": old_job["word_target"],
                **pipeline_contract_inputs(old_job),
            }
        },
        path=path,
    )
    revised_job = {**old_job, "title": "Revised CRM Pricing Guide"}
    calls = []
    monkeypatch.setattr(
        job_runner,
        "create_article",
        lambda **kwargs: calls.append(kwargs) or passing_article(),
    )

    result = job_runner.run_configured_job(
        json.dumps([revised_job]),
        progress_path=path,
    )
    assert result["status"] == "review_passed"
    assert calls[0]["title"] == "Revised CRM Pricing Guide"



def test_default_curated_queue_loads_unique_official_source_jobs(monkeypatch):
    monkeypatch.delenv("ARTICLE_JOBS_JSON", raising=False)
    monkeypatch.delenv("ARTICLE_JOB_JSON", raising=False)

    jobs = job_runner.load_article_jobs()

    assert len(jobs) >= 19
    assert len({job["topic_id"] for job in jobs}) == len(jobs)
    for job in jobs:
        for source_url in [job["source_url"]] + job.get("additional_source_urls", []):
            host = urlsplit(source_url).hostname
            assert host
            assert any(
                host == domain or host.endswith("." + domain)
                for domain in job["approved_domains"]
            )

    assert {
        job["topic_id"] for job in jobs
        if job.get("additional_source_urls")
    } >= {"clickup-ai-credits", "atlassian-usage-based-pricing"}



def test_default_runner_adds_discovered_comparison_candidates(
    monkeypatch, tmp_path
):
    from src.progress_store import save_progress

    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOUPDATE", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_OUTREACH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", False)
    monkeypatch.delenv("ARTICLE_JOBS_JSON", raising=False)
    monkeypatch.delenv("ARTICLE_JOB_JSON", raising=False)

    existing = valid_job()
    discovered = {
        **valid_job(),
        "topic_id": "discovered-comparison",
        "title": "Product A vs Product B Pricing Comparison",
        "source_url": "https://example.com/pricing",
        "additional_source_urls": ["https://example.com/features"],
    }
    path = tmp_path / "progress.json"
    save_progress(
        existing["topic_id"],
        ["quality_check"],
        status="completed",
        checkpoint_data={
            "pipeline_inputs": {
                "title": existing["title"],
                "research_prompt": existing["research_prompt"],
                "source_url": existing["source_url"],
                "additional_source_urls": [],
                "approved_domains": sorted(job_runner.expand_approved_domains(["example.com"])),
                "vendor_domains": ["example.com"],
                "source_role_version": job_runner.SOURCE_ROLE_VERSION,
                "discovery_policy_version": job_runner.DISCOVERY_POLICY_VERSION,
                "primary_keyword": existing["primary_keyword"],
                "word_target": existing["word_target"],
                **pipeline_contract_inputs(existing),
            }
        },
        path=path,
    )
    monkeypatch.setattr(job_runner, "load_article_jobs", lambda raw=None: [existing])
    monkeypatch.setattr(
        job_runner,
        "discover_comparison_jobs",
        lambda jobs: [discovered],
    )
    calls = []
    monkeypatch.setattr(
        job_runner,
        "create_article",
        lambda **kwargs: calls.append(kwargs) or passing_article(),
    )

    result = job_runner.run_configured_job(progress_path=path)

    assert result["topic_id"] == "discovered-comparison"
    assert calls[0]["additional_source_urls"] == ["https://example.com/features"]


def test_job_keeps_approved_independent_domains_separate_from_vendor_domains():
    job = valid_job()
    job["approved_domains"] = ["example.com", "independent.example"]
    job["vendor_domains"] = ["example.com"]
    validated = job_runner.validate_article_job(job)
    assert validated["vendor_domains"] == ["example.com"]
    assert "independent.example" in validated["approved_domains"]


def test_job_rejects_vendor_domains_outside_the_approved_allowlist():
    job = valid_job()
    job["vendor_domains"] = ["other.example"]
    with pytest.raises(ValueError, match="Vendor domains must also be approved"):
        job_runner.validate_article_job(job)


def test_market_research_job_can_have_no_vendor_domain():
    job = valid_job()
    job["approved_domains"] = ["example.com", "independent.example"]
    job["vendor_domains"] = []
    validated = job_runner.validate_article_job(job)
    assert validated["vendor_domains"] == []


def test_default_word_target_is_only_an_editorial_estimate():
    job = valid_job()
    job.pop("word_target")
    validated = job_runner.validate_article_job(job)
    assert validated["word_target"] == 2200


def test_job_accepts_a_topic_specific_editorial_target():
    job = {**valid_job(), "word_target": 900}
    validated = job_runner.validate_article_job(job)
    assert validated["word_target"] == 900


def test_curated_production_queue_uses_editorial_word_targets():
    jobs = job_runner.load_article_jobs(
        json.dumps([
            {
                **valid_job(),
                "word_target": 2200,
            }
        ])
    )
    assert jobs[0]["word_target"] == 2200


def test_custom_job_word_target_must_match_editorial_range():
    for target in (0, 4001):
        with pytest.raises(ValueError, match="no greater than 4000"):
            job_runner.validate_article_job({**valid_job(), "word_target": target})


def test_custom_job_word_target_defaults_to_twenty_two_hundred():
    job = valid_job()
    job.pop("word_target")
    validated = job_runner.validate_article_job(job)
    assert validated["word_target"] == 2200


def test_queue_topic_distinctness_rejects_same_subject_before_pipeline():
    jobs = [
        {
            **valid_job(),
            "topic_id": "hubspot-pricing",
            "title": "HubSpot Pricing: Plans, Costs, and Included Features",
        },
        {
            **valid_job(),
            "topic_id": "hubspot-plan-comparison",
            "title": "HubSpot Pricing Plans and Feature Differences",
        },
    ]

    with pytest.raises(ValueError, match="topic overlaps"):
        job_runner.validate_queue_topic_distinctness(jobs)


def test_queue_topic_distinctness_ignores_generic_vendor_pricing_templates():
    jobs = [
        {
            **valid_job(),
            "topic_id": "zoho-crm-pricing",
            "title": "Zoho CRM Pricing: Free Plan, Paid Tiers, and Feature Limits",
        },
        {
            **valid_job(),
            "topic_id": "clickup-pricing",
            "title": "ClickUp Pricing: Free Plan, Paid Tiers, and Limits",
        },
        {
            **valid_job(),
            "topic_id": "mailchimp-pricing",
            "title": "Mailchimp Pricing: Plans, Contact Limits, and Email Costs",
        },
        {
            **valid_job(),
            "topic_id": "semrush-pricing",
            "title": "Semrush Pricing: SEO Plans, Usage Limits, and Toolkit Costs",
        },
    ]

    assert job_runner.validate_queue_topic_distinctness(jobs) is True


def test_active_curated_topic_queue_passes_subject_overlap_gate():
    jobs = job_runner.load_article_jobs()
    assert len(jobs) >= 1
    assert job_runner.validate_queue_topic_distinctness(jobs) is True



def test_approved_domains_do_not_become_vendor_identity_by_default():
    job = valid_job()
    job.pop("vendor_domains")
    job["approved_domains"] = ["example.com", "independent.example"]
    validated = job_runner.validate_article_job(job)
    assert validated["vendor_domains"] == []
    assert "independent.example" in validated["approved_domains"]


def test_production_publishing_gate_cannot_be_enabled_alone(monkeypatch):
    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_PRODUCTION_PUBLISHING", True)
    with pytest.raises(PermissionError, match="cannot be enabled without ALLOW_AUTOPUBLISH"):
        job_runner.run_configured_job(json.dumps(valid_job()))


def test_runner_hands_reviewed_article_to_live_publisher_only_with_both_gates(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_PRODUCTION_PUBLISHING", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOUPDATE", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_OUTREACH", False)

    article = passing_article()
    monkeypatch.setattr(job_runner, "create_article", lambda **kwargs: article)
    calls = []

    def fake_live_publisher(topic_id, article_result, progress_path=None):
        calls.append((topic_id, article_result, progress_path))
        return {"post_id": 789, "slug": "spl-crm-pricing", "status": "publish"}

    monkeypatch.setattr(
        job_runner, "create_wordpress_published_post", fake_live_publisher
    )
    progress_path = tmp_path / "progress.json"

    result = job_runner.run_configured_job(
        json.dumps(valid_job()), progress_path=progress_path
    )

    assert calls == [("crm-pricing", article, progress_path)]
    assert result == {
        "topic_id": "crm-pricing",
        "status": "published",
        "draft_created": False,
        "published": True,
        "wordpress_post_id": 789,
    }


def test_comparison_topic_does_not_conflict_with_standalone_vendor_pricing():
    jobs = [
        {
            **valid_job(),
            "topic_id": "salesforce-sales-pricing",
            "title": "Salesforce Sales Pricing: Plans and Costs",
            "primary_keyword": "Salesforce sales pricing",
        },
        {
            **valid_job(),
            "topic_id": "hubspot-vs-salesforce-sales-pricing",
            "title": "HubSpot vs Salesforce Sales: Pricing and Plan Comparison",
            "primary_keyword": "HubSpot vs Salesforce sales pricing",
        },
        {
            **valid_job(),
            "topic_id": "zoho-crm-pricing",
            "title": "Zoho CRM Pricing: Free Plan and Paid Tiers",
            "primary_keyword": "Zoho CRM pricing",
        },
        {
            **valid_job(),
            "topic_id": "zoho-vs-pipedrive-pricing",
            "title": "Zoho CRM vs Pipedrive: Pricing and Plan Comparison",
            "primary_keyword": "Zoho CRM vs Pipedrive pricing",
        },
    ]

    assert job_runner.validate_queue_topic_distinctness(jobs) is True


def test_duplicate_comparison_keywords_are_still_rejected():
    jobs = [
        {
            **valid_job(),
            "topic_id": "hubspot-vs-salesforce-a",
            "title": "HubSpot vs Salesforce Pricing Comparison",
            "primary_keyword": "HubSpot vs Salesforce pricing",
        },
        {
            **valid_job(),
            "topic_id": "hubspot-vs-salesforce-b",
            "title": "HubSpot vs Salesforce Plans and Pricing",
            "primary_keyword": "HubSpot vs Salesforce pricing",
        },
    ]

    with pytest.raises(ValueError, match="topic overlaps"):
        job_runner.validate_queue_topic_distinctness(jobs)



def test_scheduler_can_exclude_failed_topics_for_the_current_batch(monkeypatch):
    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOUPDATE", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_OUTREACH", False)
    first = valid_job()
    second = {
        **valid_job(),
        "topic_id": "second-crm-pricing",
        "title": "Project Management Software Pricing Guide",
        "primary_keyword": "Project management software pricing",
    }
    calls = []
    monkeypatch.setattr(job_runner, "create_article", lambda **kwargs: calls.append(kwargs) or passing_article())
    result = job_runner.run_configured_job(
        json.dumps([first, second]),
        skip_topic_ids={first["topic_id"]},
    )
    assert result["topic_id"] == second["topic_id"]
    assert calls[0]["topic_id"] == second["topic_id"]


def test_oversized_article_checkpoint_is_returned_as_an_isolated_article_failure(monkeypatch):
    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOUPDATE", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_OUTREACH", False)
    def fail_oversized(**kwargs):
        raise ValueError("Article content record exceeds the allowed size.")
    monkeypatch.setattr(job_runner, "create_article", fail_oversized)
    result = job_runner.run_configured_job(json.dumps(valid_job()))
    assert result == {
        "topic_id": "crm-pricing",
        "status": "article_failed",
        "failure_reason": "article_checkpoint_too_large",
        "draft_created": False,
        "published": False,
    }



def test_insufficient_research_evidence_is_an_isolated_article_failure(monkeypatch):
    from src.research_pipeline import InsufficientResearchEvidenceError

    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOUPDATE", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_OUTREACH", False)

    def fail_research(**kwargs):
        raise InsufficientResearchEvidenceError({"summary": "Fetched 0/1 required sources."})

    monkeypatch.setattr(job_runner, "create_article", fail_research)
    result = job_runner.run_configured_job(json.dumps(valid_job()))
    assert result == {
        "topic_id": "crm-pricing",
        "status": "article_failed",
        "failure_reason": "insufficient_research_evidence",
        "draft_created": False,
        "published": False,
    }


def test_any_article_processing_value_error_is_an_isolated_failure(monkeypatch):
    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOUPDATE", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_OUTREACH", False)
    monkeypatch.setattr(
        job_runner,
        "create_article",
        lambda **kwargs: (_ for _ in ()).throw(ValueError("article-specific malformed output")),
    )
    result = job_runner.run_configured_job(json.dumps(valid_job()))
    assert result["topic_id"] == "crm-pricing"
    assert result["status"] == "article_failed"
    assert result["failure_reason"] == "article_processing_value_error"


def test_unexpected_article_processing_exception_is_an_isolated_failure(monkeypatch):
    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOUPDATE", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_OUTREACH", False)
    monkeypatch.setattr(
        job_runner,
        "create_article",
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("temporary source failure")),
    )
    result = job_runner.run_configured_job(json.dumps(valid_job()))
    assert result["topic_id"] == "crm-pricing"
    assert result["status"] == "article_failed"
    assert result["failure_reason"] == "article_processing_error"
    assert result["failure_type"] == "RuntimeError"

def test_gemini_budget_failure_stops_run_instead_of_skipping_topic(monkeypatch):
    from src.ai_controls import GeminiBudgetExceeded

    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOUPDATE", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_OUTREACH", False)
    monkeypatch.setattr(
        job_runner, "create_article",
        lambda **kwargs: (_ for _ in ()).throw(GeminiBudgetExceeded("ledger unavailable")),
    )
    with pytest.raises(GeminiBudgetExceeded):
        job_runner.run_configured_job(json.dumps(valid_job()))


def test_article_deadline_is_reported_as_a_topic_failure_and_can_continue(monkeypatch):
    import time

    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOUPDATE", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_OUTREACH", False)
    monkeypatch.setattr(job_runner, "MAX_ARTICLE_PROCESSING_SECONDS", 0.01)

    def slow_article(**kwargs):
        time.sleep(0.02)
        return passing_article()

    monkeypatch.setattr(job_runner, "create_article", slow_article)
    result = job_runner.run_configured_job(json.dumps(valid_job()))
    assert result["status"] == "article_failed"
    assert result["failure_reason"] == "article_processing_timeout"

def test_topic_at_maximum_attempt_count_is_held_for_manual_review(monkeypatch, tmp_path):
    from src.progress_store import save_progress

    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOUPDATE", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_OUTREACH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", False)

    job = valid_job()
    path = tmp_path / "progress.json"
    save_progress(
        job["topic_id"],
        [],
        status="failed",
        checkpoint_data={
            "failure": {"attempt_count": job_runner.MAX_TOPIC_ATTEMPTS},
            "pipeline_inputs": {
                "title": job["title"],
                "research_prompt": job["research_prompt"],
                "source_url": job["source_url"],
                "additional_source_urls": job.get("additional_source_urls", []),
                "approved_domains": sorted(
                    job_runner.expand_approved_domains(job["approved_domains"])
                ),
                "vendor_domains": sorted(job["vendor_domains"]),
                "source_role_version": job_runner.SOURCE_ROLE_VERSION,
                "discovery_policy_version": job_runner.DISCOVERY_POLICY_VERSION,
                "primary_keyword": job["primary_keyword"],
                "word_target": job["word_target"],
                **pipeline_contract_inputs(job),
            },
        },
        path=path,
    )
    monkeypatch.setattr(
        job_runner,
        "create_article",
        lambda **kwargs: pytest.fail("A topic at its attempt limit must not retry."),
    )

    result = job_runner.run_configured_job(
        json.dumps([job]), progress_path=path
    )
    assert result["status"] == "queue_needs_review"
    assert result["exhausted_topics"] == [job["topic_id"]]
 
def test_corrupted_global_progress_format_stops_instead_of_skipping_topic(monkeypatch):
    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOUPDATE", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_OUTREACH", False)
    monkeypatch.setattr(
        job_runner,
        "create_article",
        lambda **kwargs: (_ for _ in ()).throw(
            ValueError("Saved progress has an invalid format.")
        ),
    )
    with pytest.raises(ValueError, match="Saved progress has an invalid format"):
        job_runner.run_configured_job(json.dumps(valid_job()))

def test_scheduler_persists_each_failed_attempt_and_holds_after_three(monkeypatch, tmp_path):
    from src.progress_store import get_topic_progress

    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOUPDATE", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_OUTREACH", False)
    job = valid_job()
    path = tmp_path / "progress.json"

    def fail_topic(**kwargs):
        raise RuntimeError("topic-specific research failure")

    monkeypatch.setattr(job_runner, "create_article", fail_topic)
    for expected_attempt in (1, 2, 3):
        result = job_runner.run_configured_job(
            json.dumps([job]),
            progress_path=path,
            persist_article_failures=True,
        )
        assert result["status"] == "article_failed"
        saved = get_topic_progress(job["topic_id"], path)
        assert saved["status"] == "failed"
        assert saved["checkpoint_data"]["failure"]["attempt_count"] == expected_attempt

    held = job_runner.run_configured_job(
        json.dumps([job]),
        progress_path=path,
        persist_article_failures=True,
    )
    assert held["status"] == "queue_needs_review"
    assert held["exhausted_topics"] == [job["topic_id"]]

def test_live_wordpress_inventory_failure_stops_the_whole_run(monkeypatch):
    from src.wordpress_inventory import WordPressInventoryError

    monkeypatch.setattr(job_runner.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_WORDPRESS_DRAFTS", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_AUTOUPDATE", False)
    monkeypatch.setattr(job_runner.config, "ALLOW_OUTREACH", False)
    monkeypatch.setattr(
        job_runner,
        "create_article",
        lambda **kwargs: (_ for _ in ()).throw(
            WordPressInventoryError("public site inventory unavailable")
        ),
    )
    with pytest.raises(WordPressInventoryError):
        job_runner.run_configured_job(json.dumps(valid_job()))



def test_article_queue_accepts_550_idea_capacity():
    jobs = [
        {
            **valid_job(),
            "topic_id": f"crm-pricing-{index}",
            "title": f"CRM Vendor {index} Pricing Guide",
            "primary_keyword": f"CRM Vendor {index} pricing",
            "research_prompt": "Research official vendor pricing and product documentation. " * 25,
        }
        for index in range(550)
    ]
    raw = json.dumps(jobs)
    assert len(raw.encode("utf-8")) <= job_runner.MAX_QUEUE_JSON_BYTES
    assert len(job_runner.load_article_jobs(raw)) == 550
