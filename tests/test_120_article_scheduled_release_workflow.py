from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_120_article_workflow_dispatches_only_runner_authorized_bounded_continuations():
    workflow = (
        ROOT / ".github" / "workflows" / "120-article-scheduled-release.yml"
    ).read_text(encoding="utf-8")

    assert "permissions:" in workflow
    assert "actions: write" in workflow
    assert "CONTINUATION_DEPTH: ${{ inputs.continuation_depth || '0' }}" in workflow
    assert "report.get(\"continuation_requested\") is not True" in workflow
    assert "report.get(\"continuation_approved\") is not True" in workflow
    assert "report.get(\"result\") not in {\"stopped_runtime_limit\", \"stopped_retryable_topics\"}" in workflow
    assert "depth >= 11" in workflow
    assert "next_depth = depth + 1" in workflow
    assert '"120-article-scheduled-release.yml"' in workflow
    assert '"-f", "run_preflight_only=false"' in workflow
    assert '"-f", "confirm_paid_live_generation=true"' in workflow
    assert '"-f", "confirm_live_scheduling=true"' in workflow
    assert '"-f", f"continuation_depth={next_depth}"' in workflow


def test_120_article_continuation_runs_only_after_checkpoint_artifacts_are_uploaded():
    workflow = (
        ROOT / ".github" / "workflows" / "120-article-scheduled-release.yml"
    ).read_text(encoding="utf-8")

    assert workflow.index("Save verified progress and article checkpoints") < workflow.index(
        "Continue generation after a bounded checkpoint"
    )
    assert workflow.index("Save shared Gemini usage ledger") < workflow.index(
        "Continue generation after a bounded checkpoint"
    )
    assert workflow.index("Save scheduled release calendar and report") < workflow.index(
        "Continue generation after a bounded checkpoint"
    )
    assert "artifacts/scheduled_release_report.json" in workflow
    assert "if: success() && inputs.run_preflight_only == false" in workflow
