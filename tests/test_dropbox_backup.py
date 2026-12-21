import json
import zipfile

import pytest

from src.dropbox_backup import (
    BackupError,
    DropboxClient,
    DropboxNotFoundError,
    create_backup_archive,
    restore_backup_archive,
    verify_backup_archive,
)


def _source(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    (root / "progress.json").write_text(
        '{"version":1,"topics":{}}', encoding="utf-8"
    )
    (root / "topics.json").write_text(
        '{"version":1,"topics":{}}', encoding="utf-8"
    )
    content = root / "content"
    content.mkdir()
    (content / "article.json").write_text(
        '{"article":"AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"}', encoding="utf-8"
    )
    research = root / "research"
    research.mkdir()
    (research / "crm-pricing.json").write_text(
        json.dumps({
            "topic_id": "crm-pricing",
            "research": "Verified official pricing cache fixture.",
            "source_url": "https://vendor.example/pricing",
        }),
        encoding="utf-8",
    )
    return root


def test_backup_rejects_symlinked_source_directory(tmp_path):
    actual = tmp_path / "actual-data"
    actual.mkdir()
    (actual / "progress.json").write_text('{"version":1,"topics":{}}', encoding="utf-8")
    (actual / "topics.json").write_text('{"version":1,"topics":{}}', encoding="utf-8")
    linked = tmp_path / "data-link"
    try:
        linked.symlink_to(actual, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlinks are unavailable on this platform.")

    with pytest.raises(BackupError, match="source directory.*symbolic link"):
        create_backup_archive(linked, tmp_path / "backup.zip")

    assert not (tmp_path / "backup.zip").exists()


def test_backup_rejects_source_below_symlinked_parent(tmp_path):
    actual_parent = tmp_path / "actual-parent"
    actual_parent.mkdir()
    source = _source(actual_parent)
    linked_parent = tmp_path / "linked-parent"
    try:
        linked_parent.symlink_to(actual_parent, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlinks are unavailable on this platform.")

    with pytest.raises(BackupError, match="must not contain a symbolic link"):
        create_backup_archive(linked_parent / "data", tmp_path / "backup.zip")
    assert not (tmp_path / "backup.zip").exists()


def test_backup_archive_output_rejects_symlinked_parent(tmp_path):
    root = _source(tmp_path)
    actual_parent = tmp_path / "actual-parent"
    actual_parent.mkdir()
    linked_parent = tmp_path / "linked-parent"
    try:
        linked_parent.symlink_to(actual_parent, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlinks are unavailable on this platform.")

    with pytest.raises(BackupError, match="archive output.*symbolic link"):
        create_backup_archive(root, linked_parent / "snapshot.zip")
    assert not (actual_parent / "snapshot.zip").exists()


def test_compressed_archive_has_manifest_and_required_files(tmp_path):
    root = _source(tmp_path)
    archive = tmp_path / "snapshot.zip"

    result = create_backup_archive(root, archive)
    manifest = verify_backup_archive(archive)

    assert result["file_count"] == 4
    assert result["archive_bytes"] < sum(
        path.stat().st_size for path in root.rglob("*") if path.is_file()
    )
    assert {item["path"] for item in manifest["files"]} == {
        "progress.json", "topics.json", "content/article.json",
        "research/crm-pricing.json"
    }


def test_restore_recreates_exact_verified_files(tmp_path):
    root = _source(tmp_path)
    archive = tmp_path / "snapshot.zip"
    create_backup_archive(root, archive)

    restored = tmp_path / "restored"
    result = restore_backup_archive(archive, restored)

    assert result == {"file_count": 4, "restored": True}
    for original in root.rglob("*"):
        if original.is_file() and original.name != "progress.json.lock":
            relative = original.relative_to(root)
            assert (restored / relative).read_bytes() == original.read_bytes()


def test_archive_tampering_is_detected(tmp_path):
    root = _source(tmp_path)
    archive = tmp_path / "snapshot.zip"
    create_backup_archive(root, archive)

    changed = tmp_path / "tampered.zip"
    with zipfile.ZipFile(archive, "r") as source, zipfile.ZipFile(
        changed, "w", compression=zipfile.ZIP_DEFLATED
    ) as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == "progress.json":
                data += b"tampered"
            target.writestr(item.filename, data)

    with pytest.raises(BackupError, match="size verification"):
        verify_backup_archive(changed)


def test_archive_path_traversal_is_rejected(tmp_path):
    root = _source(tmp_path)
    archive = tmp_path / "snapshot.zip"
    create_backup_archive(root, archive)

    changed = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(archive, "r") as source, zipfile.ZipFile(
        changed, "w", compression=zipfile.ZIP_DEFLATED
    ) as target:
        for item in source.infolist():
            target.writestr(item.filename, source.read(item.filename))
        target.writestr("../escape.txt", b"unsafe")

    with pytest.raises(BackupError, match="unsafe file path"):
        verify_backup_archive(changed)


def test_backup_refuses_missing_required_state(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    (root / "progress.json").write_text("{}", encoding="utf-8")

    with pytest.raises(BackupError, match="incomplete"):
        create_backup_archive(root, tmp_path / "snapshot.zip")


def test_restore_rejects_destination_below_symlinked_parent(tmp_path):
    root = _source(tmp_path)
    archive = tmp_path / "snapshot.zip"
    create_backup_archive(root, archive)

    actual_parent = tmp_path / "actual-parent"
    actual_parent.mkdir()
    linked_parent = tmp_path / "linked-parent"
    try:
        linked_parent.symlink_to(actual_parent, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlinks are unavailable on this platform.")

    destination = linked_parent / "restored"
    with pytest.raises(BackupError, match="must not contain a symbolic link"):
        restore_backup_archive(archive, destination)

    assert not (actual_parent / "restored").exists()


def test_restore_refuses_nonempty_destination(tmp_path):
    root = _source(tmp_path)
    archive = tmp_path / "snapshot.zip"
    create_backup_archive(root, archive)

    destination = tmp_path / "existing"
    destination.mkdir()
    (destination / "keep.txt").write_text("keep", encoding="utf-8")

    with pytest.raises(BackupError, match="new or empty"):
        restore_backup_archive(archive, destination)

    assert (destination / "keep.txt").read_text(encoding="utf-8") == "keep"


def test_dropbox_client_requires_all_credentials():
    with pytest.raises(BackupError, match="not configured"):
        DropboxClient("app-key", "", "refresh-token")


def test_dropbox_lists_only_zip_snapshot_metadata(monkeypatch):
    client = DropboxClient("key", "secret", "refresh")
    monkeypatch.setattr(client, "_api_json", lambda endpoint, payload=None: {
        "entries": [
            {
                ".tag": "file",
                "name": "saas-pricing-lab-12345-1.zip",
                "path_display": "/snapshots/saas-pricing-lab-12345-1.zip",
                "size": 123,
                "rev": "rev-1",
                "server_modified": "2026-12-07T00:00:00Z",
            },
            {
                ".tag": "file",
                "name": "notes.txt",
                "path_display": "/snapshots/notes.txt",
                "size": 10,
            },
            {".tag": "folder", "name": "archive"},
        ]
    })

    result = client.list_backups()

    assert len(result) == 1
    assert result[0]["path"] == "/snapshots/saas-pricing-lab-12345-1.zip"
    assert result[0]["size"] == 123


def test_dropbox_listing_excludes_synthetic_verification_archives(monkeypatch):
    client = DropboxClient("key", "secret", "refresh")
    monkeypatch.setattr(client, "_api_json", lambda endpoint, payload=None: {
        "entries": [
            {
                ".tag": "file",
                "name": "saas-pricing-lab-verification-99999-1.zip",
                "path_display": "/snapshots/saas-pricing-lab-verification-99999-1.zip",
                "size": 123,
                "server_modified": "2026-12-08T03:00:00Z",
            },
            {
                ".tag": "file",
                "name": "unrelated.zip",
                "path_display": "/snapshots/unrelated.zip",
                "size": 123,
                "server_modified": "2026-12-08T03:00:00Z",
            },
            {
                ".tag": "file",
                "name": "saas-pricing-lab-88888-1.zip",
                "path_display": "/snapshots/saas-pricing-lab-88888-1.zip",
                "size": 456,
                "server_modified": "2026-12-07T03:00:00Z",
            },
        ],
        "has_more": False,
    })

    result = client.list_backups()

    assert [item["name"] for item in result] == ["saas-pricing-lab-88888-1.zip"]


def test_dropbox_storage_usage_reports_available_capacity(monkeypatch):
    client = DropboxClient("key", "secret", "refresh")
    monkeypatch.setattr(client, "_api_json", lambda endpoint, payload=None: {
        "used": 250,
        "allocation": {"allocated": 1000},
    })

    assert client.storage_usage() == {
        "used_bytes": 250,
        "allocated_bytes": 1000,
        "available_bytes": 750,
        "usage_fraction": 0.25,
    }


def test_dropbox_storage_usage_rejects_invalid_values(monkeypatch):
    client = DropboxClient("key", "secret", "refresh")
    monkeypatch.setattr(client, "_api_json", lambda endpoint, payload=None: {
        "used": -1,
        "allocation": {"allocated": 1000},
    })

    with pytest.raises(BackupError, match="usage response was invalid"):
        client.storage_usage()

def test_dropbox_lists_all_pages_of_snapshots(monkeypatch):
    client = DropboxClient("key", "secret", "refresh")
    calls = []

    def fake_api(endpoint, payload=None):
        calls.append((endpoint, payload))
        if endpoint == "files/list_folder":
            return {
                "entries": [{
                    ".tag": "file",
                    "name": "saas-pricing-lab-22222-1.zip",
                    "path_display": "/snapshots/saas-pricing-lab-22222-1.zip",
                    "size": 200,
                    "server_modified": "2026-12-07T02:00:00Z",
                }],
                "has_more": True,
                "cursor": "next-page",
            }
        assert endpoint == "files/list_folder/continue"
        assert payload == {"cursor": "next-page"}
        return {
            "entries": [{
                ".tag": "file",
                "name": "saas-pricing-lab-11111-1.zip",
                "path_display": "/snapshots/saas-pricing-lab-11111-1.zip",
                "size": 100,
                "server_modified": "2026-12-06T02:00:00Z",
            }],
            "has_more": False,
        }

    monkeypatch.setattr(client, "_api_json", fake_api)
    result = client.list_backups()

    assert [item["name"] for item in result] == ["saas-pricing-lab-22222-1.zip", "saas-pricing-lab-11111-1.zip"]
    assert len(calls) == 2



def test_dropbox_listing_rejects_repeated_pagination_cursor(monkeypatch):
    client = DropboxClient("key", "secret", "refresh")
    calls = []

    def fake_api(endpoint, payload=None):
        calls.append((endpoint, payload))
        return {"entries": [], "has_more": True, "cursor": "same-cursor"}

    monkeypatch.setattr(client, "_api_json", fake_api)
    with pytest.raises(BackupError, match="pagination was invalid"):
        client.list_backups()

    assert len(calls) == 2


def test_dropbox_listing_stops_after_bounded_page_count(monkeypatch):
    import src.dropbox_backup as backup_module

    client = DropboxClient("key", "secret", "refresh")
    monkeypatch.setattr(backup_module, "MAX_BACKUP_LIST_PAGES", 2)
    calls = []

    def fake_api(endpoint, payload=None):
        calls.append((endpoint, payload))
        return {
            "entries": [],
            "has_more": True,
            "cursor": f"cursor-{len(calls)}",
        }

    monkeypatch.setattr(client, "_api_json", fake_api)
    with pytest.raises(BackupError, match="page limit"):
        client.list_backups()

    assert len(calls) == 3  # Folder check plus the two permitted listing pages.


def test_dropbox_listing_rejects_missing_pagination_cursor(monkeypatch):
    client = DropboxClient("key", "secret", "refresh")
    monkeypatch.setattr(client, "_api_json", lambda endpoint, payload=None: {
        "entries": [],
        "has_more": True,
    })

    with pytest.raises(BackupError, match="pagination was invalid"):
        client.list_backups()


def test_dropbox_listing_rejects_boolean_file_size(monkeypatch):
    client = DropboxClient("key", "secret", "refresh")
    monkeypatch.setattr(client, "_api_json", lambda endpoint, payload=None: {
        "entries": [{
            ".tag": "file",
            "name": "bad.zip",
            "path_display": "/snapshots/bad.zip",
            "size": True,
        }],
        "has_more": False,
    })

    assert client.list_backups() == []

def test_verify_rejects_oversized_local_archive(tmp_path):
    from src.dropbox_backup import MAX_ARCHIVE_BYTES

    archive = tmp_path / "oversized.zip"
    with archive.open("wb") as stream:
        stream.truncate(MAX_ARCHIVE_BYTES + 1)

    with pytest.raises(BackupError, match="compressed size"):
        verify_backup_archive(archive)


def test_dropbox_upload_uses_add_only_and_conflict_protection(tmp_path, monkeypatch):
    client = DropboxClient("key", "secret", "refresh")
    root = _source(tmp_path)
    archive = tmp_path / "snapshot.zip"
    create_backup_archive(root, archive)
    monkeypatch.setattr(client, "access_token", lambda: "short-lived-token")
    ensured = []
    monkeypatch.setattr(
        client, "_ensure_snapshots_folder", lambda: ensured.append(True)
    )
    captured = {}

    def fake_request(url, data, headers):
        captured.update({"url": url, "data": data, "headers": headers})
        return json.dumps({
            "path_lower": "/snapshots/snapshot.zip",
            "path_display": "/snapshots/snapshot.zip",
            "size": len(data),
            "rev": "rev-1",
        }).encode()

    monkeypatch.setattr(client, "_request", fake_request)
    result = client.upload(archive, "/snapshots/snapshot.zip")

    assert result["rev"] == "rev-1"
    assert ensured == [True]
    assert captured["data"] == archive.read_bytes()
    args = json.loads(captured["headers"]["Dropbox-API-Arg"])
    assert args["mode"] == "add"
    assert args["autorename"] is False
    assert args["strict_conflict"] is True
    assert captured["headers"]["Authorization"] == "Bearer short-lived-token"


def test_dropbox_download_verifies_before_replacing_destination(tmp_path, monkeypatch):
    from contextlib import nullcontext

    root = _source(tmp_path)
    archive = tmp_path / "snapshot.zip"
    create_backup_archive(root, archive)
    payload = archive.read_bytes()
    client = DropboxClient("key", "secret", "refresh")
    monkeypatch.setattr(client, "access_token", lambda: "short-lived-token")

    class FakeResponse:
        def __init__(self, data):
            self.data = data
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self, size=-1):
            chunk, self.data = self.data[:size], self.data[size:]
            return chunk

    monkeypatch.setattr("urllib.request.build_opener", lambda *handlers: type("FakeOpener", (), {"open": lambda self, request, timeout: FakeResponse(payload)})())
    destination = tmp_path / "downloaded.zip"
    destination.write_bytes(b"previous-known-good")
    result = client.download("/snapshots/snapshot.zip", destination)

    assert result["size"] == len(payload)
    assert verify_backup_archive(destination)["format_version"] == 1

    monkeypatch.setattr("urllib.request.build_opener", lambda *handlers: type("FakeOpener", (), {"open": lambda self, request, timeout: FakeResponse(b"not a zip")})())
    with pytest.raises(BackupError):
        client.download("/snapshots/bad.zip", destination)
    assert verify_backup_archive(destination)["format_version"] == 1


def test_dropbox_download_rejects_symlinked_parent_directory(tmp_path, monkeypatch):
    client = DropboxClient("key", "secret", "refresh")
    monkeypatch.setattr(client, "access_token", lambda: "short-lived-token")
    actual_parent = tmp_path / "actual-parent"
    actual_parent.mkdir()
    linked_parent = tmp_path / "linked-parent"
    try:
        linked_parent.symlink_to(actual_parent, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlinks are unavailable on this platform.")

    with pytest.raises(BackupError, match="download destination.*symbolic link"):
        client.download("/snapshots/snapshot.zip", linked_parent / "download.zip")
    assert not (actual_parent / "download.zip").exists()


def test_dropbox_download_stops_at_size_limit_without_buffering_full_response(tmp_path, monkeypatch):
    from src.dropbox_backup import MAX_ARCHIVE_BYTES

    client = DropboxClient("key", "secret", "refresh")
    monkeypatch.setattr(client, "access_token", lambda: "short-lived-token")

    class OversizedResponse:
        def __init__(self):
            self.bytes_returned = 0
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self, size=-1):
            assert 0 < size <= 1024 * 1024 + 1
            if self.bytes_returned > MAX_ARCHIVE_BYTES:
                return b""
            amount = min(size, MAX_ARCHIVE_BYTES + 1 - self.bytes_returned)
            self.bytes_returned += amount
            return b"x" * amount

    response = OversizedResponse()
    monkeypatch.setattr("urllib.request.build_opener", lambda *handlers: type("FakeOpener", (), {"open": lambda self, request, timeout: response})())
    destination = tmp_path / "oversized-download.zip"

    with pytest.raises(BackupError, match="allowed size"):
        client.download("/snapshots/oversized.zip", destination)

    assert response.bytes_returned == MAX_ARCHIVE_BYTES + 1
    assert not destination.exists()
    assert not list(tmp_path.glob(".download-*"))




def test_dropbox_listing_does_not_create_folder_on_permission_error(monkeypatch):
    client = DropboxClient("key", "secret", "refresh")
    calls = []

    def fake_api(endpoint, payload=None):
        calls.append(endpoint)
        raise BackupError("permission denied")

    monkeypatch.setattr(client, "_api_json", fake_api)
    with pytest.raises(BackupError, match="permission denied"):
        client.list_backups()
    assert calls == ["files/list_folder"]


def test_backup_preflight_rejects_too_many_files_before_compression(tmp_path, monkeypatch):
    import src.dropbox_backup as backup_module

    root = _source(tmp_path)
    monkeypatch.setattr(backup_module, "MAX_ARCHIVE_ENTRIES", 3)
    with pytest.raises(BackupError, match="too many files"):
        create_backup_archive(root, tmp_path / "never-created.zip")
    assert not (tmp_path / "never-created.zip").exists()


def test_backup_preflight_rejects_unpacked_size_before_compression(tmp_path, monkeypatch):
    import src.dropbox_backup as backup_module

    root = _source(tmp_path)
    monkeypatch.setattr(backup_module, "MAX_UNPACKED_BYTES", 10)
    with pytest.raises(BackupError, match="uncompressed size"):
        create_backup_archive(root, tmp_path / "never-created.zip")
    assert not (tmp_path / "never-created.zip").exists()


def test_dropbox_upload_rejects_invalid_archive_before_request(tmp_path, monkeypatch):
    client = DropboxClient("key", "secret", "refresh")
    archive = tmp_path / "not-a-zip.zip"
    archive.write_bytes(b"not a zip")
    monkeypatch.setattr(client, "access_token", lambda: "short-lived-token")
    called = []
    monkeypatch.setattr(client, "_request", lambda *args, **kwargs: called.append(args))
    with pytest.raises(BackupError, match="could not be verified"):
        client.upload(archive, "/snapshots/bad.zip")
    assert called == []


def test_dropbox_creates_snapshot_folder_on_first_use(monkeypatch):
    client = DropboxClient("key", "secret", "refresh")
    calls = []

    def fake_api(endpoint, payload=None):
        calls.append(endpoint)
        if endpoint == "files/list_folder" and calls.count(endpoint) == 1:
            raise DropboxNotFoundError("folder does not exist")
        if endpoint == "files/create_folder_v2":
            assert payload == {"path": "/snapshots", "autorename": False}
            raise BackupError("folder may already exist")
        if endpoint == "files/list_folder":
            return {"entries": [], "has_more": False}
        raise AssertionError(endpoint)

    monkeypatch.setattr(client, "_api_json", fake_api)
    assert client.list_backups() == []
    assert calls == [
        "files/list_folder",
        "files/create_folder_v2",
        "files/list_folder",
    ]


def test_backup_includes_gemini_usage_ledger_when_present(tmp_path):
    source = _source(tmp_path)
    ledger = '{"version":1,"days":{"2026-12-11":{"requests":2,"input_chars":50}},"months":{}}'
    (source / "gemini_usage.json").write_text(ledger, encoding="utf-8")
    archive = tmp_path / "with-usage.zip"
    create_backup_archive(source, archive)
    manifest = verify_backup_archive(archive)
    assert "gemini_usage.json" in {item["path"] for item in manifest["files"]}
    restored = tmp_path / "restored-usage"
    restore_backup_archive(archive, restored)
    assert (restored / "gemini_usage.json").read_text(encoding="utf-8") == ledger

def test_verify_rejects_archive_with_too_many_entries(tmp_path, monkeypatch):
    import src.dropbox_backup as backup_module

    root = _source(tmp_path)
    archive = tmp_path / "too-many-entries.zip"
    create_backup_archive(root, archive)
    monkeypatch.setattr(backup_module, "MAX_ARCHIVE_ENTRIES", 3)

    with pytest.raises(BackupError, match="too many entries"):
        verify_backup_archive(archive)


def test_verify_rejects_oversized_manifest_before_reading_it(tmp_path, monkeypatch):
    import src.dropbox_backup as backup_module

    root = _source(tmp_path)
    archive = tmp_path / "oversized-manifest.zip"
    create_backup_archive(root, archive)
    monkeypatch.setattr(backup_module, "MAX_MANIFEST_BYTES", 1)

    with pytest.raises(BackupError, match="manifest exceeds its size limit"):
        verify_backup_archive(archive)


def test_backup_rejects_symlinked_research_cache_file(tmp_path):
    root = _source(tmp_path)
    cache_file = root / "research" / "crm-pricing.json"
    external = tmp_path / "external.json"
    external.write_text('{"outside": true}', encoding="utf-8")
    cache_file.unlink()
    try:
        cache_file.symlink_to(external)
    except OSError:
        pytest.skip("Symlinks are unavailable on this platform.")

    with pytest.raises(BackupError, match="symbolic link"):
        create_backup_archive(root, tmp_path / "snapshot.zip")


def test_restore_rejects_symlinked_empty_destination(tmp_path):
    archive = tmp_path / "backup.zip"
    source = tmp_path / "source"
    source.mkdir()
    (source / "progress.json").write_text("{}", encoding="utf-8")
    (source / "topics.json").write_text('{"version": 1, "topics": {}}', encoding="utf-8")
    create_backup_archive(source, archive)

    external = tmp_path / "external"
    external.mkdir()
    destination = tmp_path / "restore-link"
    try:
        destination.symlink_to(external, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlinks are unavailable on this platform.")

    with pytest.raises(BackupError, match="symbolic link"):
        restore_backup_archive(archive, destination)

    assert list(external.iterdir()) == []


def test_dropbox_redirect_handler_refuses_redirects():
    from src.dropbox_backup import _NoRedirectHandler

    handler = _NoRedirectHandler()
    request = __import__("urllib.request", fromlist=["Request"]).Request(
        "https://api.dropboxapi.com/2/files/list_folder"
    )
    assert handler.redirect_request(
        request, None, 302, "Found", {}, "https://attacker.example/collect"
    ) is None


def test_dropbox_listing_rejects_snapshot_with_mismatched_remote_path(monkeypatch):
    client = DropboxClient("key", "secret", "refresh")
    monkeypatch.setattr(client, "_api_json", lambda endpoint, payload=None: {
        "entries": [{
            ".tag": "file",
            "name": "saas-pricing-lab-12345-1.zip",
            "path_display": "/other-folder/saas-pricing-lab-12345-1.zip",
            "size": 123,
            "server_modified": "2026-12-07T00:00:00Z",
        }],
        "has_more": False,
    })

    assert client.list_backups() == []


def test_dropbox_listing_rejects_snapshot_larger_than_archive_limit(monkeypatch):
    from src.dropbox_backup import MAX_ARCHIVE_BYTES

    client = DropboxClient("key", "secret", "refresh")
    monkeypatch.setattr(client, "_api_json", lambda endpoint, payload=None: {
        "entries": [{
            ".tag": "file",
            "name": "saas-pricing-lab-12345-1.zip",
            "path_display": "/snapshots/saas-pricing-lab-12345-1.zip",
            "size": MAX_ARCHIVE_BYTES + 1,
            "server_modified": "2026-12-07T00:00:00Z",
        }],
        "has_more": False,
    })

    assert client.list_backups() == []


def test_dropbox_rejects_remote_backup_paths_outside_snapshots(tmp_path, monkeypatch):
    root = _source(tmp_path)
    archive = tmp_path / "snapshot.zip"
    create_backup_archive(root, archive)
    client = DropboxClient("key", "secret", "refresh")
    called = []
    monkeypatch.setattr(client, "access_token", lambda: called.append(True) or "token")

    for remote_path in (
        "/other-folder/snapshot.zip",
        "/snapshots/../outside.zip",
        "/snapshots/nested/snapshot.zip",
        "/snapshots/not-a-zip.txt",
        "/snapshots\\\\outside.zip",
    ):
        with pytest.raises(BackupError, match="directly inside /snapshots"):
            client.upload(archive, remote_path)
        with pytest.raises(BackupError, match="directly inside /snapshots"):
            client.download(remote_path, tmp_path / "download.zip")

    assert called == []


def test_dropbox_listing_cannot_create_or_read_arbitrary_folders(monkeypatch):
    client = DropboxClient("key", "secret", "refresh")
    called = []
    monkeypatch.setattr(client, "_api_json", lambda *args, **kwargs: called.append(args))
    with pytest.raises(BackupError, match="must be /snapshots"):
        client.list_backups("/other-folder")
    assert called == []


@pytest.mark.parametrize("timeout", [0, -1, 121, True, "30"])
def test_dropbox_client_rejects_invalid_timeouts(timeout):
    with pytest.raises(BackupError, match="timeout"):
        DropboxClient("key", "secret", "refresh", timeout=timeout)


def test_backup_manifest_rejects_boolean_format_version(tmp_path):
    root = _source(tmp_path)
    archive = tmp_path / "snapshot.zip"
    create_backup_archive(root, archive)
    changed = tmp_path / "boolean-version.zip"

    with zipfile.ZipFile(archive, "r") as source, zipfile.ZipFile(
        changed, "w", compression=zipfile.ZIP_DEFLATED
    ) as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == "backup-manifest.json":
                manifest = json.loads(data)
                manifest["format_version"] = True
                data = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
            target.writestr(item.filename, data)

    with pytest.raises(BackupError, match="manifest is invalid"):
        verify_backup_archive(changed)


@pytest.mark.parametrize(
    "response",
    [
        [],
        {"path_lower": "/snapshots/snapshot.zip", "path_display": "/other/snapshot.zip", "size": 10, "rev": "rev"},
        {"path_lower": "/snapshots/snapshot.zip", "path_display": "/snapshots/snapshot.zip", "size": True, "rev": "rev"},
        {"path_lower": "/snapshots/snapshot.zip", "path_display": "/snapshots/snapshot.zip", "size": 10, "rev": ""},
    ],
)
def test_dropbox_upload_rejects_malformed_acknowledgements(tmp_path, monkeypatch, response):
    client = DropboxClient("key", "secret", "refresh")
    root = _source(tmp_path)
    archive = tmp_path / "snapshot.zip"
    create_backup_archive(root, archive)
    monkeypatch.setattr(client, "access_token", lambda: "short-lived-token")
    monkeypatch.setattr(client, "_ensure_snapshots_folder", lambda: {})
    monkeypatch.setattr(client, "_request", lambda *args: json.dumps(response).encode())

    with pytest.raises(BackupError, match="did not confirm"):
        client.upload(archive, "/snapshots/snapshot.zip")



def test_restore_rejects_invalid_progress_state_before_accepting_directory(tmp_path):
    source = _source(tmp_path)
    (source / "progress.json").write_text('{"unexpected": true}', encoding="utf-8")
    archive = tmp_path / "invalid-progress.zip"
    create_backup_archive(source, archive)
    destination = tmp_path / "restored"

    with pytest.raises(BackupError, match="application validation"):
        restore_backup_archive(archive, destination)

    assert destination.exists()
    assert list(destination.iterdir()) == []


def test_restore_rejects_invalid_topic_registry_before_accepting_directory(tmp_path):
    source = _source(tmp_path)
    (source / "topics.json").write_text('{"version": 1, "topics": {"x": {}}}', encoding="utf-8")
    archive = tmp_path / "invalid-topics.zip"
    create_backup_archive(source, archive)
    destination = tmp_path / "restored"

    with pytest.raises(BackupError, match="application validation"):
        restore_backup_archive(archive, destination)

    assert destination.exists()
    assert list(destination.iterdir()) == []


def test_restore_rejects_malformed_optional_gemini_ledger(tmp_path):
    source = _source(tmp_path)
    (source / "gemini_usage.json").write_text('{"version": 2, "days": [], "months": {}}', encoding="utf-8")
    archive = tmp_path / "invalid-ledger.zip"
    create_backup_archive(source, archive)
    destination = tmp_path / "restored"

    with pytest.raises(BackupError, match="Gemini usage ledger failed validation"):
        restore_backup_archive(archive, destination)

    assert destination.exists()
    assert list(destination.iterdir()) == []



def test_backup_and_restore_preserve_externalized_research_evidence(tmp_path):
    from src.progress_store import load_topic_content, save_progress

    source = tmp_path / "data"
    source.mkdir()
    (source / "topics.json").write_text(
        '{"version":1,"topics":{}}', encoding="utf-8"
    )
    research_record = {
        "topic_id": "crm-pricing",
        "sources": [{
            "source_url": "https://vendor.example/pricing",
            "checked_at": "2026-12-21T00:00:00+00:00",
            "content": "The Standard plan costs $20 per month.",
            "source_role": "vendor_primary",
            "publisher_date_signals": [],
            "publisher_date_signals_verified": False,
        }],
        "claim_evidence_map": [{
            "claim": "The Standard plan costs $20 per month.",
            "source_url": "https://vendor.example/pricing",
            "quote": "The Standard plan costs $20 per month.",
            "evidence_status": "DIRECT",
            "qualification": "Monthly price.",
        }],
        "research": "Evidence status: DIRECT",
        "research_policy": {"minimum_sources": 1},
    }
    progress_path = source / "progress.json"
    save_progress(
        "crm-pricing",
        ["research"],
        path=progress_path,
        checkpoint_data={"research": research_record},
    )
    archive = tmp_path / "evidence-snapshot.zip"
    create_backup_archive(source, archive)

    restored = tmp_path / "restored-evidence"
    restore_backup_archive(archive, restored)
    recovered = load_topic_content(
        "crm-pricing", restored / "progress.json"
    )

    assert recovered == {"research": research_record}
    assert recovered["research"]["claim_evidence_map"][0]["evidence_status"] == "DIRECT"
    assert recovered["research"]["sources"][0]["content"] == (
        "The Standard plan costs $20 per month."
    )


def test_backup_holds_the_shared_progress_lock_for_snapshot(tmp_path, monkeypatch):
    from contextlib import contextmanager
    import src.progress_store as progress_store

    root = _source(tmp_path)
    actual_lock = progress_store._progress_lock
    entered = []

    @contextmanager
    def observed_lock(path):
        entered.append(path)
        with actual_lock(path):
            yield

    monkeypatch.setattr(progress_store, "_progress_lock", observed_lock)
    create_backup_archive(root, tmp_path / "locked-snapshot.zip")

    assert entered == [root / "progress.json"]
