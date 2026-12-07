import json
import zipfile

import pytest

from src.dropbox_backup import (
    BackupError,
    DropboxClient,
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
        '{"article":"A" * 1000}', encoding="utf-8"
    )
    return root


def test_compressed_archive_has_manifest_and_required_files(tmp_path):
    root = _source(tmp_path)
    archive = tmp_path / "snapshot.zip"

    result = create_backup_archive(root, archive)
    manifest = verify_backup_archive(archive)

    assert result["file_count"] == 3
    assert result["archive_bytes"] < sum(
        path.stat().st_size for path in root.rglob("*") if path.is_file()
    )
    assert {item["path"] for item in manifest["files"]} == {
        "progress.json", "topics.json", "content/article.json"
    }


def test_restore_recreates_exact_verified_files(tmp_path):
    root = _source(tmp_path)
    archive = tmp_path / "snapshot.zip"
    create_backup_archive(root, archive)

    restored = tmp_path / "restored"
    result = restore_backup_archive(archive, restored)

    assert result == {"file_count": 3, "restored": True}
    for original in root.rglob("*"):
        if original.is_file():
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
