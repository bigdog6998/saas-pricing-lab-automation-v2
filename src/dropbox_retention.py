"""Conservative, dry-run-only Dropbox snapshot retention planning.

This module never calls Dropbox and never deletes files. It identifies snapshots
that may be considered for later cleanup, but only when a newer snapshot has
already been independently verified. Missing/invalid metadata is preserved.
"""
from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Iterable


_BACKUP_NAME = re.compile(r"saas-pricing-lab-[0-9]+-[0-9]+\\.zip\\Z")


def _parse_timestamp(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _month_key(value: datetime) -> tuple[int, int]:
    return value.year, value.month


def plan_backup_retention(
    backups: Iterable[dict],
    verified_paths: Iterable[str] = (),
    *,
    now: datetime | None = None,
    daily_limit: int = 30,
    monthly_limit: int = 12,
) -> dict:
    """Plan 30 recent snapshots plus 12 monthly representatives; never delete.

    verified_paths must contain paths whose complete archive was independently
    downloaded and hash-verified. Metadata alone never counts as verification.
    Any candidate without a valid timestamp, or without a strictly newer
    verified snapshot, is retained. The newest verified snapshot is always kept.
    """
    if isinstance(daily_limit, bool) or not isinstance(daily_limit, int) or daily_limit < 1:
        raise ValueError("daily_limit must be a positive integer")
    if isinstance(monthly_limit, bool) or not isinstance(monthly_limit, int) or monthly_limit < 1:
        raise ValueError("monthly_limit must be a positive integer")

    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    current = current.astimezone(timezone.utc)
    verified = set(verified_paths)

    records = []
    seen_paths = set()
    for item in backups:
        if not isinstance(item, dict):
            continue
        path = item.get("path")
        name = item.get("name")
        # Only exact backup files in the dedicated snapshots folder are
        # eligible for retention analysis. Never consider arbitrary Dropbox
        # files, nested paths, traversal-like paths, or mismatched metadata.
        if (
            not isinstance(path, str)
            or not isinstance(name, str)
            or not _BACKUP_NAME.fullmatch(name)
            or path != f"/snapshots/{name}"
            or path in seen_paths
        ):
            continue
        seen_paths.add(path)
        stamp = _parse_timestamp(item.get("server_modified"))
        records.append({"path": path, "timestamp": stamp, "name": name})

    dated = sorted(
        (record for record in records if record["timestamp"] is not None),
        key=lambda record: (record["timestamp"], record["path"]),
        reverse=True,
    )
    keep = set()
    reasons: dict[str, list[str]] = {}

    def retain(record: dict, reason: str) -> None:
        keep.add(record["path"])
        reasons.setdefault(record["path"], []).append(reason)

    # The cadence is six-hourly, so retain one newest snapshot per UTC date
    # rather than allowing several same-day snapshots to consume the daily
    # allowance. Monthly representatives below add older coverage.
    daily_representatives = []
    seen_days = set()
    for record in dated:
        day = record["timestamp"].date()
        if day in seen_days:
            continue
        seen_days.add(day)
        daily_representatives.append(record)
        if len(daily_representatives) >= daily_limit:
            break
    for record in daily_representatives:
        retain(record, "daily_window")

    month_representatives = []
    seen_months = set()
    for record in dated:
        month = _month_key(record["timestamp"])
        if month not in seen_months:
            seen_months.add(month)
            month_representatives.append(record)
        if len(month_representatives) >= monthly_limit:
            break
    for record in month_representatives:
        retain(record, "monthly_window")

    for record in records:
        if record["timestamp"] is None:
            retain(record, "unknown_timestamp_preserved")

    verified_records = [
        record for record in records
        if record["path"] in verified and record["timestamp"] is not None
    ]
    if verified_records:
        newest_verified = max(verified_records, key=lambda record: record["timestamp"])
        retain(newest_verified, "newest_verified_snapshot")

    verified_times = [record["timestamp"] for record in verified_records]
    candidates = []
    for record in records:
        path = record["path"]
        stamp = record["timestamp"]
        if path in keep:
            continue
        if stamp is None:
            retain(record, "unknown_timestamp_preserved")
            continue
        if not any(verified_stamp > stamp for verified_stamp in verified_times):
            retain(record, "no_newer_verified_snapshot")
            continue
        candidates.append(path)

    return {
        "mode": "dry_run",
        "daily_limit": daily_limit,
        "monthly_limit": monthly_limit,
        "listed_count": len(records),
        "keep_paths": sorted(keep),
        "keep_reasons": {path: sorted(values) for path, values in sorted(reasons.items())},
        "eligible_for_future_review": sorted(candidates),
        "deletion_performed": False,
    }
