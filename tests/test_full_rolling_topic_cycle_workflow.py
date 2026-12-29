from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_full_topic_cycle_is_daily_keyless_bounded_and_review_only():
    workflow = (
        ROOT / ".github" / "workflows" / "full-rolling-topic-cycle.yml"
    ).read_text(encoding="utf-8")

    assert "workflow_dispatch:" in workflow
    assert "schedule:" not in workflow
    assert "Successful runs chain the next cycle after a 60-second pause" in workflow
    assert "timeout-minutes: 90" in workflow
    assert "actions: write" in workflow
    assert "time.sleep(60)" in workflow
    # The command is intentionally split across shell/Python source lines.
    assert '"gh", "workflow", "run", "full-rolling-topic-cycle.yml", "--ref", "main"' in workflow
    assert "validated >= 1000" in workflow
    assert "subprocess.run(" in workflow
    assert "Continue after a one-minute pause until 1,000 ideas are validated" in workflow
    assert workflow.index("Upload cycle report") < workflow.index("Fail if a pipeline stage failed") < workflow.index("Continue after a one-minute pause")
    # Discovery retains eight search passes; verification is one bounded batch.
    assert workflow.count("for pass in 1 2 3 4 5 6 7 8; do") == 1
    assert workflow.count("python -m scripts.verify_topic_ideas") == 1
    assert "Verify up to 50 official vendor sources" in workflow
    assert 'summary["passes_completed"] = 1' in workflow
    assert "free_vendor_source_repair" not in workflow
    assert "python -m scripts.discover_topic_ideas" in workflow
    assert "python -m scripts.verify_topic_ideas" in workflow
    assert "python -m scripts.prepare_topic_queue_proposal" in workflow
    assert 'TOPIC_QUEUE_AUTO_REPLENISH_ENABLED: "true"' in workflow
    assert 'ALLOW_WORDPRESS_DRAFTS: "false"' in workflow
    assert "scripts.apply_topic_queue_replenishment --apply" in workflow
    assert "python -m scripts.apply_topic_queue_replenishment --apply" in workflow
    assert "config/article_jobs.json" in workflow
    assert "- Article jobs executed: 0" in workflow
    assert 'summary["paid_model_calls"] = 0' in workflow
    assert 'summary["wordpress_actions"] = 0' in workflow
    assert "- WordPress or publishing actions: 0" in workflow
    assert "git add data/topic_ideas.json data/topic_idea_audit.json data/topic_idea_discovery_state.json" in workflow
    assert "config/article_jobs.json" in workflow
    assert "SIX_HOUR_AUTOMATION_ENABLED" not in workflow
    assert "GEMINI_API_KEY" not in workflow
    assert "WP_APP_PASSWORD" not in workflow


def test_verification_scheduler_has_separate_failed_and_successful_cooldowns():
    source = (ROOT / "scripts" / "verify_topic_ideas.py").read_text(
        encoding="utf-8"
    )

    assert "FAILED_RETRY_AFTER = timedelta(days=7)" in source
    assert "TRANSIENT_RETRY_AFTER = timedelta(hours=6)" in source
    assert "_last_idea_retryability(audit_log)" in source
    assert "VALIDATED_RECHECK_AFTER = timedelta(days=30)" in source
    assert '"proposed": 0, "needs_sources": 1, "held": 2, "validated": 3' in source
    assert '"ideas_skipped_recent_reverifications"' in source


def test_topic_cycle_tolerates_partial_pass_failures_but_not_total_outage():
    workflow = (
        ROOT / ".github" / "workflows" / "full-rolling-topic-cycle.yml"
    ).read_text(encoding="utf-8")

    # Each phase counts successful passes. Partial provider/search outages are
    # warnings; zero successful passes remains a hard failure.
    assert workflow.count("successful=0") == 1
    assert workflow.count('if [ "$successful" -eq 0 ]; then') == 1
    assert workflow.count('echo "::warning::One or more passes failed') == 2
    assert workflow.count('echo "::error::All four passes failed') == 0
    assert workflow.count('echo "::error::All eight passes failed') == 1
    assert "Verification checked zero ideas" in workflow
    assert workflow.count("exit 0") >= 1


def test_active_queue_replenishment_is_automatic_and_keeps_jobs_unexecuted():
    workflow = (ROOT / ".github" / "workflows" / "full-rolling-topic-cycle.yml").read_text(encoding="utf-8")
    script = (ROOT / "scripts" / "apply_topic_queue_replenishment.py").read_text(encoding="utf-8")
    assert 'TOPIC_QUEUE_AUTO_REPLENISH_ENABLED: "true"' in workflow
    assert 'ALLOW_WORDPRESS_DRAFTS: "false"' in workflow
    assert "TOPIC_QUEUE_AUTO_REPLENISH_ENABLED=true" in script
    assert 'article_jobs_executed": 0' in script
    assert 'wordpress_actions": 0' in script
    assert 'paid_model_calls": 0' in script


def test_cycle_summary_uses_actual_queue_replenishment_report():
    workflow = (ROOT / ".github" / "workflows" / "full-rolling-topic-cycle.yml").read_text(encoding="utf-8")
    assert 'queue_replenishment = read_json("artifacts/topic_queue_replenishment.json")' in workflow
    assert "active_queue_written" in workflow
    assert "proposed_retired_topic_ids" in workflow


def test_replenishment_keeps_wordpress_drafts_disabled():
    workflow = (ROOT / ".github" / "workflows" / "full-rolling-topic-cycle.yml").read_text(encoding="utf-8")
    assert 'ALLOW_WORDPRESS_DRAFTS: "false"' in workflow



def test_failed_cycle_guard_runs_before_auto_continuation():
    workflow = (ROOT / ".github" / "workflows" / "full-rolling-topic-cycle.yml").read_text(encoding="utf-8")
    failure_guard = workflow.index("Fail if a pipeline stage failed")
    continuation = workflow.index("Continue after a one-minute pause until 1,000 ideas are validated")
    assert failure_guard < continuation
    assert "if: success()" in workflow[continuation:continuation + 160]
