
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

def test_workflow_requires_explicit_initialization_when_progress_is_missing():
    from pathlib import Path

    workflow = (
        Path(__file__).resolve().parents[1]
        / ".github" / "workflows" / "main.yml"
    ).read_text(encoding="utf-8")

    assert 'initialize_state:' in workflow
    assert 'INITIALIZE_STATE: ${{ inputs.initialize_state }}' in workflow
    assert 'No valid previous progress artifact was found' in workflow
    assert 'Refusing to initialize empty state automatically' in workflow


def test_smoke_test_restores_shared_gemini_ledger_from_all_completed_non_pr_runs():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / ".github" / "workflows"
    smoke_workflow = (root / "article-pipeline-smoke-test.yml").read_text(
        encoding="utf-8"
    )
    main_workflow = (root / "main.yml").read_text(encoding="utf-8")

    # Scheduled and push runs can advance the shared ledger. The smoke test
    # must not restrict recovery to workflow_dispatch events.
    all_completed_non_pr_runs = (
        '[.[] | select(.event != "pull_request") | .databaseId] | .[]'
    )
    assert all_completed_non_pr_runs in smoke_workflow
    assert all_completed_non_pr_runs in main_workflow
    assert 'select(.event == "workflow_dispatch")' not in smoke_workflow
    assert 'name: gemini-usage-state' in smoke_workflow
    assert 'group: gemini-global-usage-ledger' in smoke_workflow
