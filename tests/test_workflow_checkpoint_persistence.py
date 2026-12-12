from pathlib import Path


WORKFLOW = Path(".github/workflows/main.yml")


def test_restore_checks_completed_failed_runs_and_falls_back_to_older_artifacts():
    workflow = WORKFLOW.read_text(encoding="utf-8")

    assert "--status completed" in workflow
    assert "--status success" not in workflow
    assert 'select(.event != "pull_request")' in workflow
    assert 'gh run download "$CANDIDATE_RUN_ID"' in workflow
    assert "trying an older completed run" in workflow
    assert "run_diagnostics" in workflow


def test_verified_checkpoint_is_backed_up_after_pipeline_failure():
    workflow = WORKFLOW.read_text(encoding="utf-8")

    assert 'id: verify_state' in workflow
    assert 'echo "state_ready=true" >> "$GITHUB_OUTPUT"' in workflow
    assert "if: always() && github.event_name != 'pull_request' && steps.verify_state.outputs.state_ready == 'true'" in workflow
    assert "Save progress even when article processing fails" in workflow
    assert "Save shared Gemini usage ledger" in workflow
    assert workflow.count("if: always() && github.event_name != 'pull_request' && steps.verify_state.outputs.state_ready == 'true'") == 3
