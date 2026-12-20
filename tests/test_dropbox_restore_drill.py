import hashlib
import json

import pytest

from src import dropbox_restore_drill
from src.dropbox_backup import BackupError


class FakeClient:
    def __init__(self, archive_bytes):
        self.archive_bytes = archive_bytes
        self.downloaded_path = None

    def list_backups(self, include_baseline=False):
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

    payloads = {
        "progress.json": b'{"topics":{"crm-pricing":{"status":"completed"}}}',
        "topics.json": b'{"topics":{"crm-pricing":{"title":"CRM Pricing","status":"completed"}}}',
        "content/crm-pricing.json": b'{"article":"Restored article checkpoint"}',
        "research/crm-pricing.json": b'{"research":"Verified official-source cache"}',
    }
    files = [
        {
            "path": name,
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
        for name, data in payloads.items()
    ]
    manifest = json.dumps(
        {"format_version": 1, "files": files},
        sort_keys=True,
        separators=(",", ":"),
    )
    path = tmp_path / "fixture.zip"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("backup-manifest.json", manifest)
        for name, data in payloads.items():
            archive.writestr(name, data)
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
    assert result["file_count"] == 4
    assert result["content_files"] == 1
    assert result["research_cache_files"] == 1
    assert result["required_state_files"] is True
    assert client.downloaded_path is None


def test_restore_drill_refuses_when_no_snapshot(monkeypatch):
    class EmptyClient:
        def list_backups(self, include_baseline=False):
            return []
    monkeypatch.setenv("CONFIRM_RESTORE_DRILL", "true")
    monkeypatch.setattr(dropbox_restore_drill, "client_from_environment", EmptyClient)
    with pytest.raises(BackupError, match="No canonical or baseline Dropbox snapshot"):
        dropbox_restore_drill.run_restore_drill()



def test_restore_drill_uses_baseline_when_no_canonical_snapshot_exists(monkeypatch, tmp_path):
    fixture = _archive(tmp_path)

    class BaselineClient:
        def list_backups(self, include_baseline=False):
            if include_baseline:
                return [{
                    "name": "saas-pricing-lab-baseline-1.zip",
                    "path": "/snapshots/saas-pricing-lab-baseline-1.zip",
                }]
            return []

        def download(self, remote_path, destination):
            assert remote_path == "/snapshots/saas-pricing-lab-baseline-1.zip"
            from pathlib import Path
            Path(destination).write_bytes(fixture)
            return {"path": str(destination), "size": len(fixture)}

    monkeypatch.setenv("CONFIRM_RESTORE_DRILL", "true")
    monkeypatch.setattr(dropbox_restore_drill, "client_from_environment", BaselineClient)

    result = dropbox_restore_drill.run_restore_drill()

    assert result["status"] == "restore_verified"
    assert result["snapshot"] == "saas-pricing-lab-baseline-1.zip"
    assert result["required_state_files"] is True
