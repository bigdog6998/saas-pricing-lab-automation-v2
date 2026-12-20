"""Fail-closed Dropbox snapshot orchestration for GitHub Actions."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
from pathlib import Path

from .dropbox_backup import (
    BackupError,
    client_from_environment,
    create_backup_archive,
    dropbox_content_hash,
    restore_backup_archive,
    verify_backup_archive,
)
from .dropbox_retention import plan_backup_retention


SECRET_NAMES = (
    "DROPBOX_APP_KEY",
    "DROPBOX_APP_SECRET",
    "DROPBOX_REFRESH_TOKEN",
)


def _credentials_configured() -> bool:
    values = [os.getenv(name, "").strip() for name in SECRET_NAMES]
    if any(values) and not all(values):
        raise BackupError("Dropbox credentials are only partially configured.")
    return all(values)


def restore_latest(
    data_dir: str | Path = "data",
    minimum_run_id: int | str | None = None,
) -> dict:
    """Restore only a verified snapshot at least as recent as the GitHub artifact.

    The workflow supplies the run ID of the artifact it just restored. Older
    Dropbox snapshots are ignored so a failed/late upload cannot roll progress
    backward. A standalone first initialization defaults to zero.
    """
    if not _credentials_configured():
        return {"status": "skipped", "reason": "credentials_not_configured"}

    target_path = Path(data_dir)
    if target_path.is_symlink():
        raise BackupError("Progress directory must not be a symbolic link.")
    target = target_path.resolve()
    previous = target.with_name(target.name + ".pre-dropbox")
    if previous.is_symlink():
        raise BackupError("Previous recovery directory must not be a symbolic link.")

    # If the process stopped immediately after moving the live directory aside,
    # restore the original directory before attempting any new recovery.
    if not target.exists() and previous.is_dir():
        os.replace(previous, target)
    if not target.is_dir():
        raise BackupError("Existing progress directory is unavailable.")

    if minimum_run_id is None:
        minimum_run_id = os.getenv("DROPBOX_RESTORE_MIN_RUN_ID", "0")
    if isinstance(minimum_run_id, bool) or not str(minimum_run_id).isdigit():
        raise BackupError("Dropbox restore comparison run ID is invalid.")
    minimum_run_id = int(minimum_run_id)

    client = client_from_environment()
    snapshots = client.list_backups()
    baseline_fallback = False
    if not snapshots and minimum_run_id == 0:
        all_recovery_snapshots = client.list_backups(include_baseline=True)
        snapshots = [
            item for item in all_recovery_snapshots
            if re.fullmatch(
                r"saas-pricing-lab-baseline-\d+\.zip",
                item.get("name", "") if isinstance(item, dict) else "",
            )
        ]
        baseline_fallback = bool(snapshots)
    if not snapshots:
        return {"status": "no_remote_snapshot"}

    eligible = []
    for snapshot in snapshots:
        name = snapshot.get("name") if isinstance(snapshot, dict) else None
        if baseline_fallback:
            if re.fullmatch(r"saas-pricing-lab-baseline-\d+\.zip", name or ""):
                eligible.append(snapshot)
            continue
        match = re.fullmatch(r"saas-pricing-lab-(\d+)-(\d+)\.zip", name or "")
        if match and int(match.group(1)) >= minimum_run_id:
            eligible.append(snapshot)
    if not eligible:
        return {"status": "no_newer_remote_snapshot"}

    latest = eligible[0]
    with tempfile.TemporaryDirectory(
        prefix="saas-pricing-dropbox-restore-", dir=target.parent
    ) as temporary:
        temporary_root = Path(temporary)
        archive = temporary_root / "snapshot.zip"
        client.download(latest["path"], archive)
        manifest = verify_backup_archive(archive)

        restored = temporary_root / "restored"
        restore_backup_archive(archive, restored)

        # Older snapshots predate the Gemini budget ledger. Preserve a newer
        # ledger already restored from the GitHub artifact rather than wiping
        # its counters when such a legacy snapshot is applied.
        current_ledger = target / "gemini_usage.json"
        restored_ledger = restored / "gemini_usage.json"
        if current_ledger.is_file() and not restored_ledger.exists():
            shutil.copy2(current_ledger, restored_ledger)

        # Swap the complete state directory only after the remote archive and
        # every extracted file have passed verification.
        replacement = temporary_root / "replacement"
        replacement.mkdir()
        shutil.copytree(restored, replacement, dirs_exist_ok=True)
        if previous.exists():
            raise BackupError("A previous recovery directory needs manual review.")
        os.replace(target, previous)
        try:
            os.replace(replacement, target)
        except Exception:
            os.replace(previous, target)
            raise
        shutil.rmtree(previous)

    return {
        "status": "restored",
        "snapshot": latest["name"],
        "file_count": len(manifest["files"]),
    }



def _retention_dry_run(client, verified_path: str) -> dict:
    """Summarize retention candidates after a verified upload; never delete."""
    try:
        plan = plan_backup_retention(
            client.list_backups(),
            verified_paths=[verified_path],
        )
    except BackupError:
        return {"status": "unavailable", "deletion_performed": False}
    return {
        "status": "planned",
        "daily_limit": plan["daily_limit"],
        "monthly_limit": plan["monthly_limit"],
        "listed_count": plan["listed_count"],
        "keep_count": len(plan["keep_paths"]),
        "eligible_for_future_review_count": len(plan["eligible_for_future_review"]),
        "deletion_performed": False,
    }

def upload_verified_snapshot(
    data_dir: str | Path = "data",
    run_id: str | None = None,
    run_attempt: str | None = None,
) -> dict:
    """Upload one unique snapshot and verify it by downloading it again."""
    if not _credentials_configured():
        return {"status": "skipped", "reason": "credentials_not_configured"}

    run_id = run_id or os.getenv("GITHUB_RUN_ID", "manual")
    run_attempt = run_attempt or os.getenv("GITHUB_RUN_ATTEMPT", "1")
    if not run_id.isalnum() or not run_attempt.isalnum():
        raise BackupError("Backup run identifier is invalid.")

    with tempfile.TemporaryDirectory(prefix="saas-pricing-dropbox-upload-") as temporary:
        root = Path(temporary)
        archive = root / "snapshot.zip"
        details = create_backup_archive(data_dir, archive)
        client = client_from_environment()
        local_content_hash = dropbox_content_hash(archive)

        # Production snapshots use numeric GitHub run IDs. If the newest
        # canonical snapshot has identical Dropbox content, avoid another
        # upload; manual baseline/verification snapshots remain independent.
        if run_id.isdigit():
            try:
                existing_backups = client.list_backups()
            except BackupError:
                existing_backups = []
            if (
                existing_backups
                and existing_backups[0].get("content_hash") == local_content_hash
            ):
                manifest = verify_backup_archive(archive)
                snapshot_files = [
                    item["path"] for item in manifest["files"]
                ]
                return {
                    "status": "unchanged_and_verified",
                    "path": existing_backups[0]["path"],
                    "size": details["archive_bytes"],
                    "file_count": details["file_count"],
                    "files": snapshot_files,
                    "retention": {
                        "status": "unchanged_snapshot",
                        "deletion_performed": False,
                    },
                }

        usage = client.storage_usage()
        required = archive.stat().st_size
        if usage["available_bytes"] < required:
            raise BackupError("Dropbox does not have enough free space for this backup.")

        remote_path = f"/snapshots/saas-pricing-lab-{run_id}-{run_attempt}.zip"
        uploaded = client.upload(archive, remote_path)

        downloaded = root / "verified-download.zip"
        client.download(remote_path, downloaded)
        verify_backup_archive(downloaded)
        local_hash = hashlib.sha256(archive.read_bytes()).hexdigest()
        remote_hash = hashlib.sha256(downloaded.read_bytes()).hexdigest()
        if local_hash != remote_hash:
            raise BackupError("Dropbox backup verification did not match the uploaded file.")
        # The just-uploaded archive is the verified safety anchor. Listing and
        # planning are advisory only; a listing failure must not invalidate an
        # already uploaded and independently verified snapshot.
        retention = _retention_dry_run(client, uploaded["path"])
        snapshot_files = [
            item["path"] for item in verify_backup_archive(archive)["files"]
        ]

    return {
        "status": "uploaded_and_verified",
        "path": uploaded["path"],
        "size": details["archive_bytes"],
        "file_count": details["file_count"],
        "files": snapshot_files,
        "available_bytes_before_upload": usage["available_bytes"],
        "retention": retention,
    }


def main() -> None:
    action = os.getenv("DROPBOX_BACKUP_ACTION", "").strip().lower()
    if action == "restore":
        result = restore_latest()
    elif action == "upload":
        result = upload_verified_snapshot()
    else:
        raise BackupError("Dropbox backup action is not configured.")
    print(f"Dropbox backup status: {result['status']}")
    if result.get("snapshot"):
        print(f"Restored snapshot: {result['snapshot']}")
    if result.get("path"):
        print(f"Verified backup path: {result['path']}")
    if isinstance(result.get("file_count"), int) and not isinstance(result.get("file_count"), bool):
        print(f"Verified snapshot file count: {result['file_count']}")
    if isinstance(result.get("size"), int) and not isinstance(result.get("size"), bool):
        print(f"Verified archive size: {result['size']} bytes")
    if isinstance(result.get("available_bytes_before_upload"), int):
        print(
            "Dropbox free space before upload: "
            f"{result['available_bytes_before_upload']} bytes"
        )
    snapshot_files = result.get("files")
    if isinstance(snapshot_files, list):
        safe_paths = [
            value for value in snapshot_files
            if isinstance(value, str) and value and len(value) <= 512
        ]
        visible_paths = safe_paths[:20]
        if visible_paths:
            print("Verified snapshot files: " + ", ".join(visible_paths))
        if len(safe_paths) > len(visible_paths):
            print(f"Additional snapshot files omitted from log: {len(safe_paths) - len(visible_paths)}")
    if result.get("reason"):
        print(f"Reason: {result['reason']}")
    retention = result.get("retention")
    if isinstance(retention, dict):
        print(
            "Dropbox retention plan: "
            f"status={retention.get('status', 'unknown')}, "
            f"daily={retention.get('daily_limit', 'n/a')}, "
            f"monthly={retention.get('monthly_limit', 'n/a')}, "
            f"kept={retention.get('keep_count', 'n/a')}, "
            f"review_candidates={retention.get('eligible_for_future_review_count', 'n/a')}, "
            f"deletion_performed={retention.get('deletion_performed', False)}"
        )


if __name__ == "__main__":
    main()
