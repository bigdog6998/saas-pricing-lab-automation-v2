from pathlib import Path


WORKFLOW = Path(".github/workflows/main.yml")


def test_restore_checks_completed_failed_runs_and_falls_back_to_older_artifacts():
    workflow = WORKFLOW.read_text(encoding="utf-8")

    assert 'actions/artifacts?name=progress-state&per_page=100' in workflow
    assert "gh api --paginate" in workflow
    assert "select(.expired == false)" in workflow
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
    assert workflow.count("if: always() && github.event_name != 'pull_request' && github.ref == 'refs/heads/main' && steps.verify_state.outputs.state_ready == 'true'") == 3
    backup = workflow.split("- name: Upload and independently verify Dropbox snapshot when connected", 1)[1].split("\n      - name:", 1)[0]
    assert "steps.verify_state.outputs.state_ready == 'true'" in backup


def test_shared_gemini_ledger_restore_uses_newest_main_workflow_artifact():
    workflow = WORKFLOW.read_text(encoding="utf-8")
    marker = "- name: Restore newest valid shared Gemini usage ledger"
    assert marker in workflow
    ledger_restore = workflow.split(marker, 1)[1].split("\n      - name:", 1)[0]

    assert 'actions/artifacts?name=gemini-usage-state&per_page=100' in ledger_restore
    assert "gh api --paginate" in ledger_restore
    assert "select(.expired == false)" in ledger_restore
    assert 'gh run download "$RUN_ID" --name gemini-usage-state' in ledger_restore
    assert "trying an older completed run" in ledger_restore



def test_research_cache_restore_uses_short_lived_validated_artifacts():
    workflow = WORKFLOW.read_text(encoding="utf-8")
    marker = "- name: Restore newest short-lived research cache"
    assert marker in workflow
    restore = workflow.split(marker, 1)[1].split("\\n      - name:", 1)[0]

    assert "if: github.event_name != 'pull_request' && github.ref == 'refs/heads/main'" in restore
    assert 'actions/artifacts?name=research-cache&per_page=100' in restore
    assert "gh api --paginate" in restore
    assert "select(.expired == false)" in restore
    assert 'gh run download "$RUN_ID" --name research-cache' in restore
    assert "trying an older snapshot" in restore
    assert r"[a-z0-9][a-z0-9-]{0,99}\\.json" in restore
    assert "path.is_symlink()" in restore
    assert "path.stat().st_size > 1_000_000" in restore
    assert 'record.get("topic_id") != path.stem' in restore
    assert "Full cache validation remains mandatory before reuse" in restore
    assert "No usable short-lived research cache artifact was found" in restore


def test_research_cache_is_saved_only_after_complete_state_verification():
    workflow = WORKFLOW.read_text(encoding="utf-8")
    marker = "- name: Save short-lived research cache"
    assert marker in workflow
    save = workflow.split(marker, 1)[1].split("\\n      - name:", 1)[0]

    assert "always()" in save
    assert "github.event_name != 'pull_request'" in save
    assert "github.ref == 'refs/heads/main'" in save
    assert "steps.verify_state.outputs.state_ready == 'true'" in save
    assert "name: research-cache" in save
    assert "path: data/research/" in save
    assert "retention-days: 2" in save
    assert "if-no-files-found: ignore" in save
