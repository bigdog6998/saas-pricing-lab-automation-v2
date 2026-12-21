import os
import shutil

import pytest

from src.dropbox_backup import BackupError, create_backup_archive, verify_backup_archive
from src import dropbox_backup_workflow as workflow


def _state(root):
    root.mkdir()
    (root / "progress.json").write_text('{"version":1,"topics":{}}', encoding="utf-8")
    (root / "topics.json").write_text('{"version":1,"topics":{}}', encoding="utf-8")
    (root / "content").mkdir()
    (root / "content" / "sample.json").write_text('{"ok":true}', encoding="utf-8")
    return root


def _set_credentials(monkeypatch):
    for name, value in zip(workflow.SECRET_NAMES, ("key", "secret", "refresh")):
        monkeypatch.setenv(name, value)
    # The workflow sets this to protect real restores from older snapshots.
    # Unit tests use synthetic run IDs, so isolate them from the runner's value.
    monkeypatch.delenv("DROPBOX_RESTORE_MIN_RUN_ID", raising=False)


def test_restore_skips_when_no_credentials(monkeypatch, tmp_path):
    for name in workflow.SECRET_NAMES:
        monkeypatch.delenv(name, raising=False)
    data = _state(tmp_path / "data")
    before = (data / "progress.json").read_bytes()

    result = workflow.restore_latest(data)

    assert result["status"] == "skipped"
    assert (data / "progress.json").read_bytes() == before


def test_partial_credentials_fail_closed(monkeypatch, tmp_path):
    monkeypatch.setenv("DROPBOX_APP_KEY", "key")
    monkeypatch.delenv("DROPBOX_APP_SECRET", raising=False)
    monkeypatch.delenv("DROPBOX_REFRESH_TOKEN", raising=False)

    with pytest.raises(BackupError, match="partially configured"):
        workflow.restore_latest(tmp_path)



def test_restore_rejects_data_directory_below_symlinked_parent(monkeypatch, tmp_path):
    _set_credentials(monkeypatch)
    actual_parent = tmp_path / "actual-parent"
    actual_parent.mkdir()
    linked_parent = tmp_path / "linked-parent"
    try:
        linked_parent.symlink_to(actual_parent, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlinks are unavailable on this platform.")

    class FakeClient:
        def list_backups(self):
            pytest.fail("Restore must reject the path before Dropbox access.")

    monkeypatch.setattr(workflow, "client_from_environment", FakeClient)
    with pytest.raises(BackupError, match="must not contain a symbolic link"):
        workflow.restore_latest(linked_parent / "data")
    assert not (actual_parent / "data").exists()


def test_restore_rejects_symlinked_data_directory(monkeypatch, tmp_path):
    _set_credentials(monkeypatch)
    actual = _state(tmp_path / "actual-data")
    linked = tmp_path / "data-link"
    try:
        linked.symlink_to(actual, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlinks are unavailable on this platform.")

    with pytest.raises(BackupError, match="data directory.*symbolic link"):
        workflow.restore_latest(linked)

    assert (actual / "progress.json").exists()


def test_restore_rejects_symlinked_current_gemini_ledger(monkeypatch, tmp_path):
    _set_credentials(monkeypatch)
    data = _state(tmp_path / "data")
    external = tmp_path / "external-ledger.json"
    external.write_text('{"version":1,"days":{},"months":{}}', encoding="utf-8")
    ledger = data / "gemini_usage.json"
    try:
        ledger.symlink_to(external)
    except (OSError, NotImplementedError):
        pytest.skip("File symlinks are unavailable on this platform.")

    class FakeClient:
        def list_backups(self):
            return [{"name": "saas-pricing-lab-12345-1.zip", "path": "/snapshots/saas-pricing-lab-12345-1.zip"}]
        def download(self, remote_path, destination):
            raise AssertionError("Restore must stop before downloading when ledger is unsafe.")

    monkeypatch.setattr(workflow, "client_from_environment", FakeClient)
    # The unsafe ledger is rejected before any remote download or live swap.
    with pytest.raises(BackupError, match="Gemini usage ledger.*symbolic link"):
        workflow.restore_latest(data)

    assert ledger.is_symlink()


def test_restore_uses_newest_verified_snapshot_and_swaps_complete_state(
    monkeypatch, tmp_path
):
    _set_credentials(monkeypatch)
    data = _state(tmp_path / "data")
    source = _state(tmp_path / "remote-state")
    (source / "progress.json").write_text(
        '{"version":1,"topics":{"restored":{"status":"in_progress","completed_steps":[]}}}',
        encoding="utf-8",
    )
    archive = tmp_path / "remote.zip"
    create_backup_archive(source, archive)

    class FakeClient:
        def list_backups(self):
            return [{"name": "saas-pricing-lab-12345-1.zip", "path": "/snapshots/saas-pricing-lab-12345-1.zip"}]

        def download(self, remote_path, destination):
            shutil.copyfile(archive, destination)
            verify_backup_archive(destination)
            return {"path": str(destination), "size": archive.stat().st_size}

    monkeypatch.setattr(workflow, "client_from_environment", FakeClient)
    result = workflow.restore_latest(data)

    assert result["status"] == "restored"
    assert result["snapshot"] == "saas-pricing-lab-12345-1.zip"
    assert '"restored"' in (data / "progress.json").read_text(encoding="utf-8")
    assert (data / "content" / "sample.json").exists()
    assert not data.with_name("data.pre-dropbox").exists()


def test_restore_leaves_artifact_state_when_no_remote_snapshots(
    monkeypatch, tmp_path
):
    _set_credentials(monkeypatch)
    data = _state(tmp_path / "data")
    before = (data / "progress.json").read_bytes()

    class FakeClient:
        def list_backups(self):
            return []

    monkeypatch.setattr(workflow, "client_from_environment", FakeClient)
    assert workflow.restore_latest(data)["status"] == "no_remote_snapshot"
    assert (data / "progress.json").read_bytes() == before


@pytest.mark.parametrize(
    "run_id,run_attempt",
    [
        ("manual", "1"),
        ("verification-123", "1"),
        ("12345", "zero"),
        ("0", "1"),
        ("12345", "0"),
        (12345, "1"),
    ],
)
def test_upload_rejects_non_numeric_or_non_positive_run_identifiers(
    monkeypatch, tmp_path, run_id, run_attempt
):
    _set_credentials(monkeypatch)
    data = _state(tmp_path / "data")
    with pytest.raises(BackupError, match="positive decimal GitHub identifiers"):
        workflow.upload_verified_snapshot(
            data, run_id=run_id, run_attempt=run_attempt
        )


def test_upload_requires_github_run_id_when_not_supplied(monkeypatch, tmp_path):
    _set_credentials(monkeypatch)
    monkeypatch.delenv("GITHUB_RUN_ID", raising=False)
    data = _state(tmp_path / "data")
    with pytest.raises(BackupError, match="positive decimal GitHub identifiers"):
        workflow.upload_verified_snapshot(data)


def test_upload_checks_capacity_and_download_verifies(monkeypatch, tmp_path):
    _set_credentials(monkeypatch)
    data = _state(tmp_path / "data")

    class FakeClient:
        def storage_usage(self):
            return {"available_bytes": 10_000_000}

        def upload(self, local_path, remote_path):
            self.remote = tmp_path / "remote.zip"
            shutil.copyfile(local_path, self.remote)
            self.remote_path = remote_path
            return {"path": remote_path}

        def download(self, remote_path, destination):
            assert remote_path == self.remote_path
            shutil.copyfile(self.remote, destination)
            return {"path": str(destination)}

        def list_backups(self):
            return [{
                "name": "saas-pricing-lab-12345-1.zip",
                "path": self.remote_path,
                "server_modified": "2026-12-11T12:00:00Z",
            }]

    client = FakeClient()
    monkeypatch.setattr(workflow, "client_from_environment", lambda: client)
    result = workflow.upload_verified_snapshot(data, run_id="12345", run_attempt="1")

    assert result["status"] == "uploaded_and_verified"
    assert result["path"] == "/snapshots/saas-pricing-lab-12345-1.zip"
    assert result["retention"]["status"] == "planned"
    assert result["retention"]["listed_count"] == 1
    assert result["retention"]["deletion_performed"] is False



def test_retention_listing_failure_does_not_undo_verified_upload(monkeypatch, tmp_path):
    _set_credentials(monkeypatch)
    data = _state(tmp_path / "data")

    class FakeClient:
        def storage_usage(self):
            return {"available_bytes": 10_000_000}

        def upload(self, local_path, remote_path):
            self.remote = tmp_path / "remote-retention-failure.zip"
            shutil.copyfile(local_path, self.remote)
            return {"path": remote_path}

        def download(self, remote_path, destination):
            shutil.copyfile(self.remote, destination)

        def list_backups(self):
            raise BackupError("simulated listing failure")

    monkeypatch.setattr(workflow, "client_from_environment", FakeClient)
    result = workflow.upload_verified_snapshot(data, run_id="12346", run_attempt="1")
    assert result["status"] == "uploaded_and_verified"
    assert result["retention"]["status"] == "unavailable"
    assert result["retention"]["deletion_performed"] is False


def test_upload_stops_when_dropbox_is_full(monkeypatch, tmp_path):
    _set_credentials(monkeypatch)
    data = _state(tmp_path / "data")

    class FakeClient:
        def storage_usage(self):
            return {"available_bytes": 0}

        def upload(self, *args, **kwargs):
            pytest.fail("Upload must not start when storage is full.")

    monkeypatch.setattr(workflow, "client_from_environment", FakeClient)

    with pytest.raises(BackupError, match="not have enough free space"):
        workflow.upload_verified_snapshot(data, run_id="12345", run_attempt="1")


def test_restore_ignores_older_dropbox_snapshot_than_restored_artifact(
    monkeypatch, tmp_path
):
    _set_credentials(monkeypatch)
    data = _state(tmp_path / "data")
    before = {
        path.relative_to(data).as_posix(): path.read_bytes()
        for path in data.rglob("*") if path.is_file()
    }

    class FakeClient:
        def list_backups(self):
            return [
                {"name": "saas-pricing-lab-12000-1.zip", "path": "/snapshots/old.zip"}
            ]

    monkeypatch.setattr(workflow, "client_from_environment", FakeClient)
    result = workflow.restore_latest(data, minimum_run_id=12345)

    assert result["status"] == "no_newer_remote_snapshot"
    after = {
        path.relative_to(data).as_posix(): path.read_bytes()
        for path in data.rglob("*") if path.is_file()
    }
    assert after == before


def test_restore_accepts_snapshot_at_same_run_id_as_artifact(
    monkeypatch, tmp_path
):
    _set_credentials(monkeypatch)
    data = _state(tmp_path / "data")
    source = _state(tmp_path / "remote-state")
    (source / "progress.json").write_text(
        '{"version":1,"topics":{"same-run":{"status":"in_progress","completed_steps":[]}}}',
        encoding="utf-8",
    )
    archive = tmp_path / "remote.zip"
    create_backup_archive(source, archive)

    class FakeClient:
        def list_backups(self):
            return [{
                "name": "saas-pricing-lab-12345-2.zip",
                "path": "/snapshots/saas-pricing-lab-12345-2.zip",
            }]

        def download(self, remote_path, destination):
            shutil.copyfile(archive, destination)

    monkeypatch.setattr(workflow, "client_from_environment", FakeClient)
    result = workflow.restore_latest(data, minimum_run_id=12345)

    assert result["status"] == "restored"
    assert '"same-run"' in (data / "progress.json").read_text(encoding="utf-8")


def test_restore_rejects_invalid_minimum_run_id(monkeypatch, tmp_path):
    _set_credentials(monkeypatch)
    with pytest.raises(BackupError, match="comparison run ID is invalid"):
        workflow.restore_latest(tmp_path, minimum_run_id="12x")


def test_legacy_dropbox_restore_preserves_existing_gemini_usage_ledger(monkeypatch, tmp_path):
    _set_credentials(monkeypatch)
    data = _state(tmp_path / "data")
    ledger = '{"version":1,"days":{"2026-12-11":{"requests":3,"input_chars":75}},"months":{}}'
    (data / "gemini_usage.json").write_text(ledger, encoding="utf-8")
    source = _state(tmp_path / "legacy-remote-state")
    archive = tmp_path / "legacy-remote.zip"
    create_backup_archive(source, archive)

    class FakeClient:
        def list_backups(self):
            return [{"name": "saas-pricing-lab-12345-1.zip", "path": "/snapshots/saas-pricing-lab-12345-1.zip"}]
        def download(self, remote_path, destination):
            shutil.copyfile(archive, destination)

    monkeypatch.setattr(workflow, "client_from_environment", FakeClient)
    result = workflow.restore_latest(data)
    assert result["status"] == "restored"
    assert (data / "gemini_usage.json").read_text(encoding="utf-8") == ledger

def test_restore_recovers_original_directory_after_interrupted_first_swap(
    monkeypatch, tmp_path
):
    _set_credentials(monkeypatch)
    target = tmp_path / "data"
    previous = tmp_path / "data.pre-dropbox"
    _state(previous)
    (previous / "progress.json").write_text(
        '{"version":1,"topics":{"original":{"status":"safe"}}}',
        encoding="utf-8",
    )

    class FakeClient:
        def list_backups(self):
            return []

    monkeypatch.setattr(workflow, "client_from_environment", FakeClient)
    result = workflow.restore_latest(target)

    assert result["status"] == "no_remote_snapshot"
    assert target.is_dir()
    assert '"original"' in (target / "progress.json").read_text(encoding="utf-8")
    assert not previous.exists()


def test_main_reports_verified_snapshot_contents_and_size(monkeypatch, capsys):
    monkeypatch.setenv("DROPBOX_BACKUP_ACTION", "upload")
    monkeypatch.setattr(
        workflow,
        "upload_verified_snapshot",
        lambda: {
            "status": "uploaded_and_verified",
            "path": "/snapshots/saas-pricing-lab-12345-1.zip",
            "file_count": 4,
            "size": 2048,
            "available_bytes_before_upload": 4096,
            "files": ["progress.json", "topics.json", "content/sample.json", "gemini_usage.json"],
            "retention": {"status": "planned", "deletion_performed": False},
        },
    )

    workflow.main()

    output = capsys.readouterr().out
    assert "Verified snapshot file count: 4" in output
    assert "Verified archive size: 2048 bytes" in output
    assert "Dropbox free space before upload: 4096 bytes" in output
    assert "Verified snapshot files: progress.json, topics.json, content/sample.json, gemini_usage.json" in output


def test_main_reports_restored_snapshot_file_count(monkeypatch, capsys):
    monkeypatch.setenv("DROPBOX_BACKUP_ACTION", "restore")
    monkeypatch.setattr(
        workflow,
        "restore_latest",
        lambda: {
            "status": "restored",
            "snapshot": "saas-pricing-lab-12345-1.zip",
            "file_count": 4,
        },
    )

    workflow.main()

    output = capsys.readouterr().out
    assert "Restored snapshot: saas-pricing-lab-12345-1.zip" in output
    assert "Verified snapshot file count: 4" in output
