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
        def list_backups(self):
            return [{"name": "latest.zip", "path": "/snapshots/latest.zip"}]

        def download(self, remote_path, destination):
            shutil.copyfile(archive, destination)
            verify_backup_archive(destination)
            return {"path": str(destination), "size": archive.stat().st_size}

    monkeypatch.setattr(workflow, "client_from_environment", FakeClient)
    result = workflow.restore_latest(data)

    assert result["status"] == "restored"
    assert result["snapshot"] == "latest.zip"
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

    client = FakeClient()
    monkeypatch.setattr(workflow, "client_from_environment", lambda: client)
    result = workflow.upload_verified_snapshot(data, run_id="12345", run_attempt="1")

    assert result["status"] == "uploaded_and_verified"
    assert result["path"] == "/snapshots/saas-pricing-lab-12345-1.zip"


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
