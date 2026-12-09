import hashlib
import json

import pytest

from src import dropbox_restore_drill
from src.dropbox_backup import BackupError


class FakeClient:
    def __init__(self, archive_bytes):
        self.archive_bytes = archive_bytes
        self.downloaded_path = None

    def list_backups(self):
        return [{
            "name": "saas-pricing-lab-test-1.zip",
            "path": "/snapshots/saas-pricing-lab-test-1.zip",
        }]

    def download(self, remote_path, destination):
        assert remote_path == "/snapshots/saas-pricing-lab-test-1.zip"
        from pathlib import Path
        Path(destination).write_bytes(self.archive_bytes)
        return {"path": str(destination), "size": len(self.archive_bytes)}


def _archive(tmp_path):
    import zipfile
    from pathlib import Path
    progress = b'{"articles":0}'
    topics = b'[]'
    files = [
        {"path": "progress.json", "size": len(progress), "sha256": hashlib.sha256(progress).hexdigest()},
        {"path": "topics.json", "size": len(topics), "sha256": hashlib.sha256(topics).hexdigest()},
    ]
    manifest = json.dumps({"format_version": 1, "files": files}, sort_keys=True, separators=(",", ":"))
    path = tmp_path / "fixture.zip"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("backup-manifest.json", manifest)
        archive.writestr("progress.json", progress)
        archive.writestr("topics.json", topics)
    return path.read_bytes()


def test_restore_drill_requires_explicit_confirmation(monkeypatch):
    monkeypatch.delenv("CONFIRM_RESTORE_DRILL", raising=False)
    with pytest.raises(BackupError, match="Explicit confirmation"):
        dropbox_restore_drill.run_restore_drill()


def test_restore_drill_restores_only_in_temporary_directory(monkeypatch, tmp_path):
    fixture = _archive(tmp_path)
    client = FakeClient(fixture)
    monkeypatch.setenv("CONFIRM_RESTORE_DRILL", "true")
    monkeypatch.setattr(dropbox_restore_drill, "client_from_environment", lambda: client)

    result = dropbox_restore_drill.run_restore_drill()

    assert result["status"] == "restore_verified"
    assert result["file_count"] == 2
    assert result["required_state_files"] is True
    assert client.downloaded_path is None


def test_restore_drill_refuses_when_no_snapshot(monkeypatch):
    class EmptyClient:
        def list_backups(self):
            return []
    monkeypatch.setenv("CONFIRM_RESTORE_DRILL", "true")
    monkeypatch.setattr(dropbox_restore_drill, "client_from_environment", EmptyClient)
    with pytest.raises(BackupError, match="No canonical Dropbox snapshot"):
        dropbox_restore_drill.run_restore_drill()
