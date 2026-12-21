import json
import zipfile

from src.dropbox_backup import (
    create_backup_archive,
    restore_backup_archive,
    verify_backup_archive,
)


def test_compression_selection_keeps_exact_restorable_data(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "progress.json").write_text('{"version":1,"topics":{}}', encoding="utf-8")
    (source / "topics.json").write_text('{"version":1,"topics":{}}', encoding="utf-8")
    content_dir = source / "content"
    content_dir.mkdir()
    original = (b"pricing research and editorial state " * 12000) + bytes(range(256))
    (content_dir / "large-text.json").write_bytes(original)

    archive_path = tmp_path / "snapshot.zip"
    result = create_backup_archive(source, archive_path)

    manifest = verify_backup_archive(archive_path)
    assert result["compression"] in {"deflate", "lzma"}
    assert result["archive_bytes"] == archive_path.stat().st_size
    assert {entry["path"] for entry in manifest["files"]} == {
        "progress.json",
        "topics.json",
        "content/large-text.json",
    }

    with zipfile.ZipFile(archive_path) as archive:
        methods = {item.compress_type for item in archive.infolist()}
    assert len(methods) == 1
    assert methods <= {zipfile.ZIP_DEFLATED, zipfile.ZIP_LZMA}
    expected_method = (
        "lzma" if zipfile.ZIP_LZMA in methods else "deflate"
    )
    assert result["compression"] == expected_method

    restored = tmp_path / "restored"
    restore_backup_archive(archive_path, restored)
    assert (restored / "content" / "large-text.json").read_bytes() == original
    for name in ("progress.json", "topics.json"):
        assert (restored / name).read_bytes() == (source / name).read_bytes()
