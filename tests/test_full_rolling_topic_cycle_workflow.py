from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_topic_fill_runs_continuously_with_one_minute_batch_cooldown():
    workflow = (
        ROOT / ".github" / "workflows" / "full-rolling-topic-cycle.yml"
    ).read_text(encoding="utf-8")

    assert "workflow_dispatch:" in workflow
    assert "schedule:" in workflow
    assert '- cron: "*/5 * * * *"' in workflow
    assert "timeout-minutes: 350" in workflow
    assert "DEADLINE" in workflow
    assert 'if [ "$INITIAL_COUNT" -ge "$VALIDATED_IDEA_TARGET" ]; then' in workflow
    assert "while [ \"$(date +%s)\" -lt \"$DEADLINE\" ]; do" in workflow
    assert "for PASS in 1 2 3 4; do" in workflow
    assert "python -m scripts.discover_topic_ideas" in workflow
    assert "python -m scripts.verify_topic_ideas" in workflow
    assert "sleep 60" in workflow
    assert 'VALIDATED_IDEA_TARGET: "1000"' in workflow
    assert 'accepted = {"validated", "queued", "completed"}' in workflow


def test_continuous_fill_persists_progress_after_each_batch():
    workflow = (
        ROOT / ".github" / "workflows" / "full-rolling-topic-cycle.yml"
    ).read_text(encoding="utf-8")

    assert "git add data/topic_ideas.json data/topic_idea_audit.json data/topic_idea_discovery_state.json" in workflow
    assert "git push origin HEAD:main" in workflow
    assert "Persist continuous validated topic-idea fill batch" in workflow
    assert "scheduled continuation will resume" in workflow


def test_continuous_fill_never_writes_article_queue_or_publishes():
    workflow = (
        ROOT / ".github" / "workflows" / "full-rolling-topic-cycle.yml"
    ).read_text(encoding="utf-8")

    assert "git add config/article_jobs.json" not in workflow
    assert "cp config/article_jobs.json" not in workflow
    assert "scripts.apply_topic_queue_replenishment" not in workflow
    assert "TOPIC_QUEUE_AUTO_REPLENISH_ENABLED" not in workflow
    assert "paid_model_calls\": 0" in workflow
    assert "article_queue_written\": False" in workflow
    assert "wordpress_actions\": 0" in workflow
    assert "WordPress" in workflow


def test_verification_scheduler_keeps_existing_evidence_and_retry_protections():
    source = (ROOT / "scripts" / "verify_topic_ideas.py").read_text(
        encoding="utf-8"
    )

    assert "FAILED_RETRY_AFTER = timedelta(days=7)" in source
    assert "VALIDATED_RECHECK_AFTER = timedelta(days=30)" in source
    assert '"proposed": 0, "needs_sources": 1, "held": 2, "validated": 3' in source
    assert '"ideas_skipped_recent_reverifications"' in source
