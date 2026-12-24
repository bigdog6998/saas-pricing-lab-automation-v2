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


def test_shared_gemini_restore_uses_newest_main_workflow_artifact():
    workflow = WORKFLOW.read_text(encoding="utf-8")
    marker = "- name: Restore newest valid shared Gemini usage ledger"
    assert marker in workflow
    restore = workflow.split(marker, 1)[1].split("\n      - name:", 1)[0]

    assert 'actions/artifacts?name=gemini-usage-state&per_page=100' in restore
    assert "gh api --paginate" in restore
    assert "select(.expired == false)" in restore
    assert 'gh run download "$RUN_ID" --name gemini-usage-state' in restore
    assert "trying an older completed run" in restore



def test_research_cache_restore_uses_short_lived_validated_artifacts():
    workflow = WORKFLOW.read_text(encoding="utf-8")
    marker = "- name: Restore newest short-lived research cache"
    restore = workflow.split(marker, 1)[1].split("\n      - name:", 1)[0]

    assert "if: github.event_name != 'pull_request' && github.ref == 'refs/heads/main'" in restore
    assert 'actions/artifacts?name=research-cache&per_page=100' in restore
    assert "gh api --paginate" in restore
    assert "select(.expired == false)" in restore
    assert 'gh run download "$RUN_ID" --name research-cache' in restore
    assert "trying an older snapshot" in restore
    assert 'python -m src.research_cache_artifact restore "$RESTORE_DIR" data/research' in restore
    helper = Path("src/research_cache_artifact.py").read_text(encoding="utf-8")
    assert "Full application cache validation remains mandatory before reuse." in helper

def test_research_cache_is_saved_only_after_complete_state_verification():
    workflow = WORKFLOW.read_text(encoding="utf-8")
    marker = "- name: Save short-lived research cache"
    assert marker in workflow
    save = workflow.split(marker, 1)[1].split("\n      - name:", 1)[0]

    assert "always()" in save
    assert "github.event_name != 'pull_request'" in save
    assert "github.ref == 'refs/heads/main'" in save
    assert "steps.verify_state.outputs.state_ready == 'true'" in save
    assert "name: research-cache" in save
    assert "path: data/research/" in save
    assert "retention-days: 2" in save
    assert "if-no-files-found: ignore" in save


def test_isolated_smoke_test_can_preserve_only_checkout_local_research_cache():
    smoke_workflow = Path(".github/workflows/article-pipeline-smoke-test.yml").read_text(encoding="utf-8")
    smoke_script = Path("src/article_pipeline_smoke_test.py").read_text(encoding="utf-8")

    assert "SPL_SMOKE_RESEARCH_CACHE_DIR: ${{ github.workspace }}/data/research" in smoke_workflow
    assert "name: research-cache" in smoke_workflow
    assert "retention-days: 2" in smoke_workflow
    assert "if: always() && github.ref == 'refs/heads/main'" in smoke_workflow
    assert "path: data/research/" in smoke_workflow
    assert "cache_dir.relative_to(Path.cwd().resolve())" in smoke_script
    assert "Smoke research cache directory must remain inside the disposable checkout." in smoke_script
    assert "cache_dir = root / \"research-cache\"" in smoke_script
