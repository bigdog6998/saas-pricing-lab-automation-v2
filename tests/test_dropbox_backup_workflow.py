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
        def list_backups(self, include_baseline=False):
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
        def list_backups(self, include_baseline=False):
            return []

    monkeypatch.setattr(workflow, "client_from_environment", FakeClient)
    assert workflow.restore_latest(data)["status"] == "no_remote_snapshot"
    assert (data / "progress.json").read_bytes() == before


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

        def list_backups(self, include_baseline=False):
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

        def list_backups(self, include_baseline=False):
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
        def list_backups(self, include_baseline=False):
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
        def list_backups(self, include_baseline=False):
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
        def list_backups(self, include_baseline=False):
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
        def list_backups(self, include_baseline=False):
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



def test_restore_latest_rejects_symlinked_live_data_directory(monkeypatch, tmp_path):
    _set_credentials(monkeypatch)
    real_data = _state(tmp_path / "real-data")
    linked_data = tmp_path / "data-link"
    try:
        linked_data.symlink_to(real_data, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlinks are unavailable on this platform.")

    with pytest.raises(BackupError, match="Progress directory must not be a symbolic link"):
        workflow.restore_latest(linked_data)

    assert (real_data / "progress.json").is_file()



def test_upload_skips_duplicate_canonical_snapshot_without_uploading(monkeypatch, tmp_path):
    _set_credentials(monkeypatch)
    source = _state(tmp_path / "data")
    existing_path = "/snapshots/saas-pricing-lab-100-1.zip"
    content_hash = "a" * 64

    class FakeClient:
        def list_backups(self, include_baseline=False):
            return [{"path": existing_path, "content_hash": content_hash}]

        def storage_usage(self):
            pytest.fail("Unchanged snapshots must not query upload capacity.")

        def upload(self, *args, **kwargs):
            pytest.fail("Unchanged snapshots must not be uploaded again.")

    monkeypatch.setattr(workflow, "client_from_environment", lambda: FakeClient())
    monkeypatch.setattr(workflow, "dropbox_content_hash", lambda path: content_hash)

    result = workflow.upload_verified_snapshot(
        data_dir=source,
        run_id="200",
        run_attempt="1",
    )

    assert result["status"] == "unchanged_and_verified"
    assert result["path"] == existing_path
    assert result["file_count"] >= 2



def test_restore_uses_baseline_when_no_canonical_snapshot_or_artifact_exists(
    monkeypatch, tmp_path
):
    _set_credentials(monkeypatch)
    data = _state(tmp_path / "data")
    baseline_state = _state(tmp_path / "baseline-state")
    (baseline_state / "progress.json").write_text(
        '{"version":1,"topics":{"baseline":{"status":"in_progress","completed_steps":[]}}}',
        encoding="utf-8",
    )
    archive = tmp_path / "baseline.zip"
    create_backup_archive(baseline_state, archive)

    class FakeClient:
        def list_backups(self, include_baseline=False):
            if include_baseline:
                return [{
                    "name": "saas-pricing-lab-baseline-1.zip",
                    "path": "/snapshots/saas-pricing-lab-baseline-1.zip",
                }]
            return []

        def download(self, remote_path, destination):
            assert remote_path == "/snapshots/saas-pricing-lab-baseline-1.zip"
            shutil.copyfile(archive, destination)

    monkeypatch.setattr(workflow, "client_from_environment", FakeClient)

    result = workflow.restore_latest(data, minimum_run_id=0)

    assert result["status"] == "restored"
    assert result["snapshot"] == "saas-pricing-lab-baseline-1.zip"
    assert '"baseline"' in (data / "progress.json").read_text(encoding="utf-8")
