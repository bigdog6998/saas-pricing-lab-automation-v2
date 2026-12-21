import importlib

from src import config


SETTING_NAMES = [
    "AUTOMATION_ENABLED",
    "ALLOW_AUTOPUBLISH",
    "ALLOW_AUTOUPDATE",
    "ALLOW_OUTREACH",
    "ALLOW_WORDPRESS_DRAFTS",
]


def test_all_automation_permissions_are_disabled_by_default(monkeypatch):
    for name in SETTING_NAMES:
        monkeypatch.delenv(name, raising=False)

    importlib.reload(config)

    assert config.AUTOMATION_ENABLED is False
    assert config.ALLOW_AUTOPUBLISH is False
    assert config.ALLOW_AUTOUPDATE is False
    assert config.ALLOW_OUTREACH is False
    assert config.ALLOW_WORDPRESS_DRAFTS is False


def test_permissions_are_enabled_only_by_explicit_true(monkeypatch):
    for name in SETTING_NAMES:
        monkeypatch.setenv(name, "true")

    importlib.reload(config)

    assert config.AUTOMATION_ENABLED is True
    assert config.ALLOW_AUTOPUBLISH is True
    assert config.ALLOW_AUTOUPDATE is True
    assert config.ALLOW_OUTREACH is True
    assert config.ALLOW_WORDPRESS_DRAFTS is True


def test_non_true_values_do_not_enable_permissions(monkeypatch):
    for name in SETTING_NAMES:
        monkeypatch.setenv(name, "yes")

    importlib.reload(config)

    assert config.AUTOMATION_ENABLED is False
    assert config.ALLOW_AUTOPUBLISH is False
    assert config.ALLOW_AUTOUPDATE is False
    assert config.ALLOW_OUTREACH is False


def test_workflow_requires_explicit_initialization_or_verified_recovery_when_progress_is_missing():
    from pathlib import Path

    workflow = (
        Path(__file__).resolve().parents[1]
        / ".github" / "workflows" / "main.yml"
    ).read_text(encoding="utf-8")

    assert "initialize_state:" in workflow
    assert "INITIALIZE_STATE: ${{ inputs.initialize_state }}" in workflow
    assert 'actions/artifacts?name=progress-state&per_page=100' in workflow
    assert "gh api --paginate" in workflow
    assert "select(.expired == false)" in workflow
    assert "No valid GitHub progress artifact was found" in workflow
    assert "explicitly approved Dropbox restore" in workflow
    assert "complete-state diagnostics will still block an empty or incomplete run" in workflow
    assert "Neither the saved GitHub artifact nor the Dropbox snapshot supplied all required state files" in workflow
    assert "confirm_dropbox_restore" in workflow


def test_smoke_test_restores_newest_ledger_from_artifact_producer_workflows():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / ".github" / "workflows"
    smoke_workflow = (root / "article-pipeline-smoke-test.yml").read_text(
        encoding="utf-8"
    )
    main_workflow = (root / "main.yml").read_text(encoding="utf-8")

    # Both workflows discover saved ledgers by the unique artifact name,
    # rather than searching a bounded list of unrelated workflow runs.
    assert 'actions/artifacts?name=gemini-usage-state&per_page=100' in smoke_workflow
    assert 'actions/artifacts?name=gemini-usage-state&per_page=100' in main_workflow
    assert "gh api --paginate" in smoke_workflow
    assert "gh api --paginate" in main_workflow
    assert "select(.expired == false)" in smoke_workflow
    assert "select(.expired == false)" in main_workflow
    assert "unique_by(.databaseId)" in smoke_workflow
    assert 'name: gemini-usage-state' in smoke_workflow
    assert 'name: gemini-usage-state' in main_workflow
    assert "group: gemini-global-usage-ledger-v2" in smoke_workflow
    assert "'gemini-global-usage-ledger-v2'" in main_workflow
