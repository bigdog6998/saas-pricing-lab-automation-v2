from datetime import datetime, timezone, timedelta

from src.dropbox_retention import plan_backup_retention


def _backup(index, stamp):
    return {
        "name": f"saas-pricing-lab-{index}-1.zip",
        "path": f"/snapshots/saas-pricing-lab-{index}-1.zip",
        "server_modified": stamp.isoformat().replace("+00:00", "Z"),
    }


def test_retention_keeps_daily_window_and_monthly_representatives():
    now = datetime(2026, 12, 11, tzinfo=timezone.utc)
    backups = [_backup(i + 1, now - timedelta(days=i)) for i in range(400)]
    result = plan_backup_retention(backups, verified_paths=[backups[0]["path"]], now=now)
    assert len(result["keep_paths"]) >= 30
    assert len(result["eligible_for_future_review"]) > 0
    assert result["deletion_performed"] is False
    kept_months = {
        next(item["server_modified"][:7] for item in backups if item["path"] == path)
        for path in result["keep_paths"]
    }
    assert len(kept_months) >= 12


def test_never_marks_backup_for_review_without_a_newer_verified_copy():
    now = datetime(2026, 12, 11, tzinfo=timezone.utc)
    backups = [_backup(i + 1, now - timedelta(days=i)) for i in range(80)]
    result = plan_backup_retention(backups, verified_paths=[], now=now)
    assert result["eligible_for_future_review"] == []
    assert len(result["keep_paths"]) == len(backups)


def test_unknown_or_naive_timestamps_are_preserved():
    now = datetime(2026, 12, 11, tzinfo=timezone.utc)
    backups = [
        _backup(1, now),
        {"path": "/snapshots/unknown.zip", "server_modified": None},
        {"path": "/snapshots/naive.zip", "server_modified": "2026-01-01T00:00:00"},
    ]
    result = plan_backup_retention(backups, verified_paths=[backups[0]["path"]], now=now, daily_limit=1, monthly_limit=1)
    assert "/snapshots/unknown.zip" in result["keep_paths"]
    assert "/snapshots/naive.zip" in result["keep_paths"]
    assert result["eligible_for_future_review"] == []


def test_latest_verified_backup_is_always_kept_even_outside_windows():
    now = datetime(2026, 12, 11, tzinfo=timezone.utc)
    backups = [_backup(i + 1, now - timedelta(days=i)) for i in range(500)]
    verified_path = backups[-1]["path"]
    result = plan_backup_retention(backups, verified_paths=[backups[0]["path"], verified_path], now=now, daily_limit=5, monthly_limit=2)
    assert verified_path in result["keep_paths"]
    assert verified_path not in result["eligible_for_future_review"]
