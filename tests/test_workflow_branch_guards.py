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



def test_six_hour_schedule_is_present_but_disabled_by_default():
    workflow = (ROOT / ".github" / "workflows" / "main.yml").read_text(
        encoding="utf-8"
    )
    assert 'cron: "0 */6 * * *"' in workflow
    assert "  check:\n    if:" in workflow
    assert "    # Keep each six-hour slot bounded; a timed-out run resumes from saved checkpoints.\n    timeout-minutes: 330" in workflow
    runner_step = _step_block(workflow, "Run safe starter")
    assert "timeout-minutes: 300" in runner_step
    assert "recovery/artifact steps" in runner_step
    assert "vars.SIX_HOUR_AUTOMATION_ENABLED == 'true'" in workflow
    assert "if: (github.event_name != 'schedule' ||" in workflow


def test_article_processing_requires_explicit_manual_or_scheduled_activation():
    workflow = (ROOT / ".github" / "workflows" / "main.yml").read_text(
        encoding="utf-8"
    )
    assert "inputs.confirm_automation_run == true" in workflow
    assert "github.ref == 'refs/heads/main'" in workflow
    assert "confirm_staging_draft:" in workflow
    assert "inputs.confirm_staging_draft == true" in workflow
    assert "CONFIRM_STAGING_DRAFT:" in workflow
    assert "A one-time staging draft requires an explicitly approved article-processing run" in workflow
    assert "A staging-only draft run cannot also approve public production publishing." in workflow
    assert "INITIALIZE_STATE" in workflow
    assert "INITIALIZE_GEMINI_BUDGET" in workflow
    assert "State/budget initialization must be a separate manual run" in workflow


def test_runner_secrets_are_not_exposed_to_pull_request_jobs():
    workflow = (ROOT / ".github" / "workflows" / "main.yml").read_text(
        encoding="utf-8"
    )
    for secret_name in ("GEMINI_API_KEY", "WP_USER", "WP_APP_PASSWORD"):
        assert (
            f"secrets.{secret_name} || ''" in workflow
            or f"secrets.{secret_name}" in workflow
        )
        line = next(
            line for line in workflow.splitlines()
            if f"secrets.{secret_name}" in line
        )
        assert (
            "github.event_name != 'pull_request'" in line
            or (
                "github.event_name == 'schedule'" in line
                and "github.event_name == 'workflow_dispatch'" in line
                and "github.ref == 'refs/heads/main'" in line
            )
        )


def test_review_package_never_follows_tracked_symlink_paths():
    workflow = (
        ROOT / ".github" / "workflows" / "build-review-package.yml"
    ).read_text(encoding="utf-8")
    assert 'workspace_root="$(realpath -e -- "$GITHUB_WORKSPACE")"' in workflow
    assert 'if [ -L "$file" ] || [ ! -f "$file" ]; then continue; fi' in workflow
    assert 'resolved_file="$(realpath -e -- "$file")"' in workflow
    assert 'if [ "$resolved_file" != "$workspace_root/$file" ]; then' in workflow


def test_manual_initialization_cannot_be_combined_with_dropbox_recovery_or_backup():
    workflow = (ROOT / ".github" / "workflows" / "main.yml").read_text(
        encoding="utf-8"
    )
    validation = _step_block(workflow, "Validate manual activation inputs")
    assert "CONFIRM_DROPBOX_RESTORE:" in validation
    assert "CONFIRM_DROPBOX_BACKUP:" in validation
    assert "State or Gemini-ledger initialization must be a separate run" in validation
    assert '[ "$CONFIRM_DROPBOX_RESTORE" = "true" ]' in validation
    assert '[ "$CONFIRM_DROPBOX_BACKUP" = "true" ]' in validation


def test_public_publishing_requires_a_separate_manual_confirmation_and_both_opt_in_variables():
    workflow = (ROOT / ".github" / "workflows" / "main.yml").read_text(
        encoding="utf-8"
    )
    assert "confirm_production_publish:" in workflow
    production_input = workflow.split("      confirm_production_publish:", 1)[1].split(
        "      confirm_dropbox_restore:", 1
    )[0]
    assert "required: false" in production_input
    assert "default: false" in production_input

    gate_lines = [
        line for line in workflow.splitlines()
        if line.strip().startswith(("ALLOW_AUTOPUBLISH:", "ALLOW_PRODUCTION_PUBLISHING:"))
    ]
    assert len(gate_lines) == 2
    for line in gate_lines:
        assert "github.event_name == 'workflow_dispatch'" in line
        assert "inputs.confirm_automation_run == true" in line
        assert "inputs.confirm_production_publish == true" in line
        assert "vars.ALLOW_AUTOPUBLISH == 'true'" in line
        assert "vars.ALLOW_PRODUCTION_PUBLISHING == 'true'" in line
        assert "github.ref == 'refs/heads/main'" in line
        assert "github.event_name == 'schedule'" not in line

    validation = _step_block(workflow, "Validate manual activation inputs")
    assert "CONFIRM_PRODUCTION_PUBLISH:" in validation
    assert "Production publishing approval requires a separately approved article-processing run" in validation

    production_credentials = (
        "WP_PRODUCTION_URL",
        "WP_PRODUCTION_USERNAME",
        "WP_PRODUCTION_APP_PASSWORD",
    )
    job_setup = workflow.split("  check:", 1)[1].split("    steps:", 1)[0]
    for name in production_credentials:
        line = next(
            line for line in job_setup.splitlines()
            if line.strip().startswith(f"{name}:")
        )
        assert "inputs.confirm_production_publish == true" in line
        assert "inputs.confirm_automation_run == true" in line
        assert "github.event_name == 'workflow_dispatch'" in line
        assert "github.event_name == 'schedule'" not in line
        assert "vars.ALLOW_AUTOPUBLISH == 'true'" in line
        assert "vars.ALLOW_PRODUCTION_PUBLISHING == 'true'" in line

    assert 'ALLOW_AUTOUPDATE: "false"' in workflow
    assert 'ALLOW_OUTREACH: "false"' in workflow
    assert 'WP_URL: "https://staging.saaspricinglab.com"' in workflow
    assert 'WP_INVENTORY_URL: "https://saaspricinglab.com"' in workflow

    validation = _step_block(
        workflow, "Validate article-runner credentials and permissions"
    )
    assert "Public publishing requires both production opt-in variables to be true together." in validation
    assert "https://saaspricinglab.com" in validation
    assert "saas_publisher" in validation


def test_manual_gemini_connection_check_isolated_from_article_processing():
    workflow = (ROOT / ".github" / "workflows" / "main.yml").read_text(
        encoding="utf-8"
    )
    assert "test_gemini_connection:" in workflow
    assert "inputs.test_gemini_connection == true" in workflow
    assert "python -m src.gemini_connection_test" in workflow
    assert "The Gemini connection test must be a separate run" in workflow
    block = _step_block(
        workflow, "Test Gemini API connection without website actions"
    )
    assert "github.ref == 'refs/heads/main'" in block
    assert "steps.verify_state.outputs.state_ready == 'true'" in block
    assert 'ALLOW_AUTOUPDATE: "false"' in workflow
    assert 'ALLOW_OUTREACH: "false"' in workflow
    assert "vars.ALLOW_AUTOPUBLISH == 'true'" in workflow
    assert "vars.ALLOW_PRODUCTION_PUBLISHING == 'true'" in workflow


def test_smoke_workflow_runs_offline_tests_before_any_gemini_request():
    workflow = (
        ROOT / ".github" / "workflows" / "article-pipeline-smoke-test.yml"
    ).read_text(encoding="utf-8")
    offline = _step_block(
        workflow, "Run offline safety tests before live smoke test"
    )
    assert 'GEMINI_API_KEY: ""' in offline
    assert "GEMINI_USAGE_PATH: ${{ runner.temp }}/offline-gemini-usage.json" in offline
    assert "python -m pytest -q" in offline
    offline_position = workflow.index(
        "Run offline safety tests before live smoke test"
    )
    pytest_position = workflow.index("python -m pytest -q", offline_position)
    restore_position = workflow.index("Restore prior Gemini usage ledger", pytest_position)
    smoke_position = workflow.index("Run isolated article pipeline test", restore_position)
    assert offline_position < pytest_position < restore_position < smoke_position



def test_main_workflow_credentials_are_scoped_to_authorized_steps_only():
    workflow = (ROOT / ".github" / "workflows" / "main.yml").read_text(
        encoding="utf-8"
    )
    job_setup = workflow.split("    steps:\n", 1)[0]
    for secret_name in ("GEMINI_API_KEY", "WP_USER", "WP_APP_PASSWORD"):
        assert f"secrets.{secret_name}" not in job_setup

    install = _step_block(workflow, "Install dependencies")
    assert "secrets." not in install

    for step_name in (
        "Validate article-runner credentials and permissions",
        "Run safe starter",
    ):
        block = _step_block(workflow, step_name)
        assert "secrets.GEMINI_API_KEY" in block
        assert "secrets.WP_USER" in block
        assert "secrets.WP_APP_PASSWORD" in block

    for step_name in (
        "Test Gemini API connection without website actions",
        "Run lightweight Gemini evidence diagnostic without website actions",
    ):
        assert "secrets.GEMINI_API_KEY" in _step_block(workflow, step_name)


def test_wordpress_credentials_are_scoped_to_the_exact_operation_step():
    cases = {
        ".github/workflows/wordpress-page-builder.yml": (
            "Create or update the eight staging pages as drafts"
        ),
        ".github/workflows/wordpress-privacy-slug-repair.yml": (
            "Repair only verified staging page ID 35"
        ),
        ".github/workflows/wordpress-readonly-diagnostic.yml": (
            "Inspect staging account and page lookup responses (GET only)"
        ),
    }
    for relative_path, step_name in cases.items():
        workflow = (ROOT / relative_path).read_text(encoding="utf-8")
        job_setup = workflow.split("    steps:\n", 1)[0]
        assert "secrets.WP_USER" not in job_setup
        assert "secrets.WP_APP_PASSWORD" not in job_setup
        operation = _step_block(workflow, step_name)
        assert "secrets.WP_USER" in operation
        assert "secrets.WP_APP_PASSWORD" in operation


def test_smoke_workflow_scopes_gemini_secret_to_live_api_step_only():
    workflow = (
        ROOT / ".github" / "workflows" / "article-pipeline-smoke-test.yml"
    ).read_text(encoding="utf-8")
    live_step = _step_block(workflow, "Run isolated article pipeline test")
    assert "GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}" in live_step
    job_block = workflow.split("jobs:\n", 1)[1]
    assert "GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}" not in job_block.split(
        "      - name: Run isolated article pipeline test", 1
    )[0]
    offline_step = _step_block(
        workflow, "Run offline safety tests before live smoke test"
    )
    assert 'GEMINI_API_KEY: ""' in offline_step


def test_dropbox_oauth_workflow_never_follows_authenticated_redirects():
    workflow = (
        ROOT / ".github" / "workflows" / "dropbox-oauth-setup.yml"
    ).read_text(encoding="utf-8")

    assert (
        "requests.request(method, api + path, headers=headers, timeout=20, "
        "allow_redirects=False, **kwargs)"
    ) in workflow
    assert (
        "timeout=20,\n"
        "                  allow_redirects=False,\n"
        "              )"
    ) in workflow
    assert (
        "timeout=20,\n"
        "                      allow_redirects=False,\n"
        "                  )"
    ) in workflow



def test_dropbox_oauth_cleanup_runs_after_success_failure_or_cancellation():
    workflow = (
        ROOT / ".github" / "workflows" / "dropbox-oauth-setup.yml"
    ).read_text(encoding="utf-8")
    cleanup = _step_block(workflow, "Remove one-time setup credentials")
    assert "if: always()" in cleanup
    assert 'for name in ("DROPBOX_AUTH_CODE_TEMP", "GH_SECRETS_WRITE_TOKEN")' in workflow


def test_secret_bearing_manual_workflows_are_restricted_to_main():
    protected_workflows = {
        ".github/workflows/dropbox-oauth-setup.yml": (
            "  exchange-and-store:\n    if: github.ref == 'refs/heads/main' && inputs.confirm_dropbox_connection == true"
        ),
        ".github/workflows/dropbox-backup-verification.yml": (
            "  verify:\n    if: github.ref == 'refs/heads/main' && inputs.confirm_synthetic_backup_upload == true"
        ),
        ".github/workflows/dropbox-restore-drill.yml": (
            "  restore-drill:\n    if: github.ref == 'refs/heads/main' && inputs.confirm_restore_drill == true"
        ),
        ".github/workflows/wordpress-page-builder.yml": (
            "  build-staging-drafts:\n    if: github.ref == 'refs/heads/main' && inputs.confirm_staging_draft_creation == true"
        ),
        ".github/workflows/wordpress-privacy-slug-repair.yml": (
            "  repair-staging-privacy-slug:\n    if: github.ref == 'refs/heads/main' && inputs.confirm_privacy_slug_repair == true"
        ),
        ".github/workflows/wordpress-staging-media-draft-test.yml": (
            "  staging-featured-image-test:\n    if: ${{ github.ref == 'refs/heads/main' && inputs.confirm_staging_media_draft_test == true }}"
        ),
        ".github/workflows/wordpress-staging-media-metadata-fix.yml": (
            "  fix-staging-test-media:\n    if: ${{ github.ref == 'refs/heads/main' && inputs.confirm_staging_media_metadata_fix == true }}"
        ),
        ".github/workflows/wordpress-staging-one-draft-test.yml": (
            "  create-one-staging-draft:\n    if: ${{ github.ref == 'refs/heads/main' && inputs.confirm_create_one_draft == true }}"
        ),
        ".github/workflows/wordpress-readonly-diagnostic.yml": (
            "  diagnose-staging:\n    if: github.ref == 'refs/heads/main'"
        ),
        ".github/workflows/wordpress-staging-connection-check.yml": (
            "  verify-staging-account:\n    if: github.ref == 'refs/heads/main'"
        ),
        ".github/workflows/wordpress-staging-draft-read-only-diagnostic.yml": (
            "  inspect-existing-draft:\n    if: github.ref == 'refs/heads/main'"
        ),
        ".github/workflows/wordpress-staging-media-inspection.yml": (
            "  inspect-staging-media:\n    if: ${{ github.ref == 'refs/heads/main' && inputs.confirm_staging_media_inspection == true }}"
        ),
        ".github/workflows/wordpress-staging-post-id-read-only-diagnostic.yml": (
            "  inspect-known-post:\n    if: github.ref == 'refs/heads/main'"
        ),
    }

    for relative_path, required_guard in protected_workflows.items():
        workflow = (ROOT / relative_path).read_text(encoding="utf-8")
        assert required_guard in workflow, (
            f"{relative_path} must enforce its main-branch guard"
        )


def test_dropbox_oauth_requires_explicit_approval_before_secret_exchange():
    workflow = (
        ROOT / ".github" / "workflows" / "dropbox-oauth-setup.yml"
    ).read_text(encoding="utf-8")
    assert "confirm_dropbox_connection:" in workflow
    assert "required: true" in workflow
    assert "default: false" in workflow
    assert "inputs.confirm_dropbox_connection == true" in workflow


def test_dropbox_verification_requires_explicit_approval_before_remote_upload():
    workflow = (
        ROOT / ".github" / "workflows" / "dropbox-backup-verification.yml"
    ).read_text(encoding="utf-8")
    assert "confirm_synthetic_backup_upload:" in workflow
    assert "required: true" in workflow
    assert "default: false" in workflow
    assert "inputs.confirm_synthetic_backup_upload == true" in workflow


def test_live_network_workflows_require_main_branch_and_explicit_approval():
    official = (
        ROOT / ".github" / "workflows" / "official-source-live-test.yml"
    ).read_text(encoding="utf-8")
    assert "confirm_official_source_fetch:" in official
    assert "required: true" in official
    assert "default: false" in official
    assert "if: github.ref == 'refs/heads/main' && inputs.confirm_official_source_fetch == true" in official

    public_audit = (
        ROOT / ".github" / "workflows" / "live-public-site-readonly-audit.yml"
    ).read_text(encoding="utf-8")
    assert "if: github.ref == 'refs/heads/main' && (github.event_name == 'schedule' || inputs.confirm_read_only_audit == true)" in public_audit
    assert "schedule:" in public_audit
    assert 'cron: "30 13 * * 1"' in public_audit
    assert "confirm_read_only_audit:" in public_audit
    assert "default: false" in public_audit


def test_main_workflow_does_not_restore_or_upload_dropbox_on_push():
    workflow = (ROOT / ".github" / "workflows" / "main.yml").read_text(
        encoding="utf-8"
    )
    restore = _step_block(workflow, "Restore newest Dropbox snapshot when connected")
    upload = _step_block(workflow, "Upload and independently verify Dropbox snapshot when connected")

    required = "vars.DROPBOX_BACKUP_ENABLED == 'true'"
    schedule_gate = "github.event_name == 'schedule' && vars.SIX_HOUR_AUTOMATION_ENABLED == 'true'"
    manual_restore = "github.event_name == 'workflow_dispatch' && inputs.confirm_dropbox_restore == true"
    manual_upload = "github.event_name == 'workflow_dispatch' && inputs.confirm_dropbox_backup == true"

    assert required in restore and schedule_gate in restore and manual_restore in restore
    assert required in upload and schedule_gate in upload and manual_upload in upload
    assert "github.event_name == 'push'" not in restore
    assert "github.event_name == 'push'" not in upload
    assert "confirm_dropbox_restore:" in workflow
    assert "confirm_dropbox_backup:" in workflow
    assert workflow.count("default: false") >= 2


def test_automated_tests_respect_the_pytest_constraint_in_requirements():
    workflow = (
        ROOT / ".github" / "workflows" / "automated-tests.yml"
    ).read_text(encoding="utf-8")
    requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")

    assert "pytest>=9.2.0,<10.0" in requirements
    assert "pip install -r requirements.txt" in workflow
    assert "pip install pytest" not in workflow


def test_gemini_sdk_dependency_is_major_version_bounded():
    requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert "google-genai>=2.34.0,<3.0" in requirements


def test_workflow_gemini_ledger_restores_use_strict_json_validation():
    for filename in ("main.yml", "article-pipeline-smoke-test.yml"):
        workflow = (
            ROOT / ".github" / "workflows" / filename
        ).read_text(encoding="utf-8")
        assert "parse_constant=_reject_json_constant" in workflow
        assert "from src.ai_controls import" in workflow
        assert "_normalize_ledger(raw)" in workflow


def test_main_workflow_scopes_credentials_to_authorized_operations():
    workflow = (ROOT / ".github" / "workflows" / "main.yml").read_text(
        encoding="utf-8"
    )
    validate = _step_block(
        workflow, "Validate article-runner credentials and permissions"
    )
    runner = _step_block(workflow, "Run safe starter")
    connection = _step_block(
        workflow, "Test Gemini API connection without website actions"
    )
    evidence = _step_block(
        workflow, "Run lightweight Gemini evidence diagnostic without website actions"
    )

    for block in (validate, runner):
        gemini = next(
            line for line in block.splitlines()
            if line.strip().startswith("GEMINI_API_KEY:")
        )
        wp_user = next(
            line for line in block.splitlines()
            if line.strip().startswith("WP_USER:")
        )
        wp_password = next(
            line for line in block.splitlines()
            if line.strip().startswith("WP_APP_PASSWORD:")
        )
        assert "inputs.confirm_automation_run == true" in gemini
        assert "inputs.confirm_automation_run == true" in wp_user
        assert "inputs.confirm_automation_run == true" in wp_password
        assert "vars.ALLOW_WORDPRESS_DRAFTS == 'true'" in wp_user
        assert "vars.ALLOW_WORDPRESS_DRAFTS == 'true'" in wp_password
        assert "inputs.confirm_staging_draft == true" in wp_user
        assert "inputs.confirm_staging_draft == true" in wp_password
        assert "github.event_name != 'pull_request'" not in gemini
        assert "github.event_name != 'pull_request'" not in wp_user

    assert "secrets.GEMINI_API_KEY" in connection
    assert "secrets.GEMINI_API_KEY" in evidence


def test_production_connection_verification_isolated_read_only_and_main_only():
    workflow = (ROOT / ".github" / "workflows" / "main.yml").read_text(encoding="utf-8")
    assert "verify_production_connection:" in workflow
    assert "inputs.verify_production_connection == true" in workflow
    job = workflow.split("  verify-production-connection:", 1)[1].split("\n  check:", 1)[0]
    assert "github.ref == 'refs/heads/main'" in job
    assert "python -m src.wordpress_production_connection_check" in job
    assert "secrets.WP_PRODUCTION_URL" in job
    assert "secrets.WP_PRODUCTION_USERNAME" in job
    assert "secrets.WP_PRODUCTION_APP_PASSWORD" in job
    assert "GET only" in job
    assert "ALLOW_AUTOPUBLISH" not in job
    assert "ALLOW_PRODUCTION_PUBLISHING" not in job
    assert "inputs.verify_production_connection == true" in workflow.split("  check:", 1)[1].split("    steps:", 1)[0]
