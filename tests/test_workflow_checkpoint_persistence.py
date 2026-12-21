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
    assert "if: always() && github.event_name != 'pull_request' && github.ref == 'refs/heads/main' && steps.verify_state.outputs.state_ready == 'true'" in workflow
    assert "Save progress even when article processing fails" in workflow
    assert "Save shared Gemini usage ledger" in workflow
    assert workflow.count("if: always() && github.event_name != 'pull_request' && github.ref == 'refs/heads/main' && steps.verify_state.outputs.state_ready == 'true'") == 2
    backup = workflow.split("- name: Upload and independently verify Dropbox snapshot when connected", 1)[1].split("\n      - name:", 1)[0]
    assert "steps.verify_state.outputs.state_ready == 'true'" in backup


def test_shared_gemini_ledger_restore_uses_newest_main_workflow_artifact():
    workflow = WORKFLOW.read_text(encoding="utf-8")
    marker = "- name: Restore newest valid shared Gemini usage ledger"
    assert marker in workflow
    ledger_restore = workflow.split(marker, 1)[1].split("\n      - name:", 1)[0]

    assert "--workflow main.yml" in ledger_restore
    assert "--branch main" in ledger_restore
    assert "--status completed" in ledger_restore
    assert 'select(.event != "pull_request")' in ledger_restore
    assert 'select(.event == "workflow_dispatch")' not in ledger_restore
    assert 'gh run download "$RUN_ID" --name gemini-usage-state' in ledger_restore
    assert "trying an older completed run" in ledger_restore
