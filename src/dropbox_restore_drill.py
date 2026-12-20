"""Non-destructive, manual Dropbox restore drill.

Downloads the newest canonical snapshot, verifies it, and restores it only into
an isolated temporary directory. It never replaces the project's live data
directory and never modifies or deletes remote backups.
"""
from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path

from .dropbox_backup import (
    BackupError,
    client_from_environment,
    restore_backup_archive,
    verify_backup_archive,
)


def run_restore_drill() -> dict:
    if os.getenv("CONFIRM_RESTORE_DRILL", "").strip().lower() != "true":
        raise BackupError("Explicit confirmation is required for the restore drill.")

    client = client_from_environment()
    snapshots = client.list_backups()
    if not snapshots:
        all_recovery_snapshots = client.list_backups(include_baseline=True)
        snapshots = [
            item for item in all_recovery_snapshots
            if isinstance(item, dict)
            and isinstance(item.get("name"), str)
            and item["name"].startswith("saas-pricing-lab-baseline-")
        ]
    if not snapshots:
        raise BackupError("No canonical or baseline Dropbox snapshot is available for restoration.")

    selected = snapshots[0]
    with tempfile.TemporaryDirectory(prefix="saas-pricing-restore-drill-") as temporary:
        root = Path(temporary)
        archive_path = root / "downloaded-snapshot.zip"
        download = client.download(selected["path"], archive_path)
        manifest = verify_backup_archive(archive_path)

        restored_dir = root / "restored"
        restore_result = restore_backup_archive(archive_path, restored_dir)

        expected = {item["path"]: item for item in manifest["files"]}
        actual_paths = set()
        for path in restored_dir.rglob("*"):
            if path.is_symlink():
                raise BackupError("Restore drill produced an unexpected symbolic link.")
            if path.is_file():
                relative = path.relative_to(restored_dir).as_posix()
                actual_paths.add(relative)
                item = expected.get(relative)
                if item is None:
                    raise BackupError("Restore drill produced an unexpected file.")
                if path.stat().st_size != item["size"]:
                    raise BackupError("Restored file size did not match the manifest.")
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                if digest != item["sha256"]:
                    raise BackupError("Restored file hash did not match the manifest.")

        if actual_paths != set(expected):
            raise BackupError("Restore drill did not recover every backed-up file.")

        if restore_result["file_count"] != len(expected):
            raise BackupError("Restore drill file count did not match the manifest.")

        result = {
            "status": "restore_verified",
            "snapshot": selected["name"],
            "download_bytes": download["size"],
            "file_count": len(expected),
            "required_state_files": all(
                name in actual_paths for name in ("progress.json", "topics.json")
            ),
            "content_files": sum(name.startswith("content/") for name in actual_paths),
            "research_cache_files": sum(name.startswith("research/") for name in actual_paths),
        }
        if not result["required_state_files"]:
            raise BackupError("Restored snapshot is missing required tracking files.")

    return result


def main() -> None:
    result = run_restore_drill()
    print("Dropbox restore drill: passed")
    print(f"Snapshot: {result['snapshot']}")
    print(f"Downloaded bytes: {result['download_bytes']}")
    print(f"Files restored and hash-verified: {result['file_count']}")
    print(f"Required tracking files recovered: {result['required_state_files']}")
    print(f"Article/checkpoint files recovered: {result['content_files']}")
    print(f"Research cache files recovered: {result['research_cache_files']}")
    print("Restore destination: isolated temporary directory")
    print("Project data directory changed: no")
    print("Remote Dropbox backup changed or deleted: no")
    print("WordPress requests or writes: 0")
    print("Public publishing: 0")


if __name__ == "__main__":
    main()
