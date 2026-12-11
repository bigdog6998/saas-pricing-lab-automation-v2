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



def test_daily_window_keeps_one_newest_snapshot_per_utc_day():
    now = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)
    backups = []
    for day in range(40):
        stamp = now - timedelta(days=day)
        backups.append(_backup(day * 10 + 1, stamp))
        backups.append(_backup(day * 10 + 2, stamp.replace(hour=6)))
    result = plan_backup_retention(
        backups,
        verified_paths=[backups[0]["path"]],
        now=now,
        daily_limit=30,
        monthly_limit=12,
    )
    daily_kept = [
        path for path, reasons in result["keep_reasons"].items()
        if "daily_window" in reasons
    ]
    assert len(daily_kept) == 30
    assert backups[0]["path"] in daily_kept
    assert backups[1]["path"] not in daily_kept


def test_candidate_is_not_proposed_until_a_strictly_newer_copy_is_verified():
    now = datetime(2026, 12, 11, tzinfo=timezone.utc)
    backups = [_backup(i + 1, now - timedelta(days=i)) for i in range(100)]
    oldest = backups[-1]["path"]
    no_verified = plan_backup_retention(backups, verified_paths=[], now=now)
    assert oldest not in no_verified["eligible_for_future_review"]

    verified_newest = plan_backup_retention(
        backups, verified_paths=[backups[0]["path"]], now=now
    )
    assert oldest in verified_newest["eligible_for_future_review"]
    assert backups[0]["path"] in verified_newest["keep_paths"]
    assert verified_newest["deletion_performed"] is False

def test_unknown_or_naive_timestamps_are_preserved():
    now = datetime(2026, 12, 11, tzinfo=timezone.utc)
    backups = [
        _backup(1, now),
        {
            "name": "saas-pricing-lab-2-1.zip",
            "path": "/snapshots/saas-pricing-lab-2-1.zip",
            "server_modified": None,
        },
        {
            "name": "saas-pricing-lab-3-1.zip",
            "path": "/snapshots/saas-pricing-lab-3-1.zip",
            "server_modified": "2026-01-01T00:00:00",
        },
    ]
    result = plan_backup_retention(backups, verified_paths=[backups[0]["path"]], now=now, daily_limit=1, monthly_limit=1)
    assert "/snapshots/saas-pricing-lab-2-1.zip" in result["keep_paths"]
    assert "/snapshots/saas-pricing-lab-3-1.zip" in result["keep_paths"]
    assert result["eligible_for_future_review"] == []


def test_latest_verified_backup_is_always_kept_even_outside_windows():
    now = datetime(2026, 12, 11, tzinfo=timezone.utc)
    backups = [_backup(i + 1, now - timedelta(days=i)) for i in range(500)]
    newest_verified_path = backups[0]["path"]
    result = plan_backup_retention(
        backups,
        verified_paths=[newest_verified_path, backups[-1]["path"]],
        now=now,
        daily_limit=5,
        monthly_limit=2,
    )
    assert newest_verified_path in result["keep_paths"]
    assert newest_verified_path not in result["eligible_for_future_review"]



def test_retention_ignores_non_snapshot_and_mismatched_paths():
    now = datetime(2026, 12, 11, tzinfo=timezone.utc)
    valid = _backup(1, now)
    arbitrary = {
        "name": "saas-pricing-lab-2-1.zip",
        "path": "/documents/important.zip",
        "server_modified": (now - timedelta(days=500)).isoformat(),
    }
    mismatched = {
        "name": "saas-pricing-lab-3-1.zip",
        "path": "/snapshots/saas-pricing-lab-4-1.zip",
        "server_modified": (now - timedelta(days=500)).isoformat(),
    }
    traversal = {
        "name": "saas-pricing-lab-5-1.zip",
        "path": "/snapshots/../saas-pricing-lab-5-1.zip",
        "server_modified": (now - timedelta(days=500)).isoformat(),
    }
    result = plan_backup_retention(
        [valid, arbitrary, mismatched, traversal],
        verified_paths=[valid["path"]],
        now=now,
        daily_limit=1,
        monthly_limit=1,
    )
    assert result["listed_count"] == 1
    assert result["eligible_for_future_review"] == []
