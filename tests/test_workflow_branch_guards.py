from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _step_block(workflow: str, step_name: str) -> str:
    marker = f"      - name: {step_name}"
    start = workflow.find(marker)
    assert start >= 0, f"Missing workflow step: {step_name}"
    end = workflow.find("\n      - name:", start + len(marker))
    return workflow[start:] if end < 0 else workflow[start:end]


def test_shared_state_and_dropbox_steps_are_main_branch_only():
    workflow = (ROOT / ".github" / "workflows" / "main.yml").read_text(
        encoding="utf-8"
    )
    protected_steps = (
        "Restore newest valid progress artifact",
        "Restore newest Dropbox snapshot when connected",
        "Restore newest valid shared Gemini usage ledger",
        "Verify complete restored state",
        "Prepare content storage",
        "Upload and independently verify Dropbox snapshot when connected",
        "Save progress even when article processing fails",
        "Save shared Gemini usage ledger",
    )
    for name in protected_steps:
        block = _step_block(workflow, name)
        condition = next(
            (line.strip() for line in block.splitlines() if line.strip().startswith("if:")),
            "",
        )
        assert "github.ref == 'refs/heads/main'" in condition, (
            f"{name} must be restricted to the main branch"
        )


def test_manual_empty_state_baseline_is_main_branch_only():
    workflow = (
        ROOT / ".github" / "workflows" / "initialize-empty-state-dropbox-baseline.yml"
    ).read_text(encoding="utf-8")
    assert "if: github.ref == 'refs/heads/main' && inputs.confirm_empty_history == true" in workflow


def test_manual_dropbox_verification_uses_the_dispatched_revision():
    workflow = (
        ROOT / ".github" / "workflows" / "dropbox-backup-verification.yml"
    ).read_text(encoding="utf-8")
    assert "ref: ${{ github.sha }}" in workflow
    assert "ref: d1748afc66e3043a6f8558f0c2e3dd7b4d2c3c66" not in workflow
