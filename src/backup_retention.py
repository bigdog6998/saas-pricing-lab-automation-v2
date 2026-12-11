"""Side-effect-free Dropbox snapshot retention planner.

This module only proposes which old snapshots could be considered for cleanup.
It never calls Dropbox and never deletes files. A caller must supply the paths of
snapshots that were independently downloaded and integrity-verified.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

_BACKUP_NAME = re.compile(r"saas-pricing-lab-[0-9]+-[0-9]+\\.zip\\Z")


def _timestamp(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def plan_backup_retention(
    snapshots: list[dict],
    verified_paths: set[str] | list[str] | tuple[str, ...],
    *,
    daily_keep: int = 30,
    monthly_keep: int = 12,
) -> dict:
    """Return a conservative retention plan without performing remote actions.

    Keeps the newest snapshot for each of the most recent daily_keep UTC dates
    and each of the most recent monthly_keep UTC months. Snapshots with
    missing/invalid timestamps are protected. A cleanup candidate is emitted
    only when a strictly newer retained snapshot is in verified_paths.
    """
    if (
        isinstance(daily_keep, bool) or not isinstance(daily_keep, int)
        or daily_keep < 1
        or isinstance(monthly_keep, bool) or not isinstance(monthly_keep, int)
        or monthly_keep < 1
    ):
        raise ValueError("Retention windows must be positive integers.")

    verified = set(verified_paths)
    parsed = []
    seen_paths = set()
    for item in snapshots:
        if not isinstance(item, dict):
            continue
        path = item.get("path")
        name = item.get("name")
        if (
            not isinstance(path, str) or not path.startswith("/snapshots/")
            or not isinstance(name, str) or not _BACKUP_NAME.fullmatch(name)
            or path.rsplit("/", 1)[-1] != name
            or path in seen_paths
        ):
            continue
        seen_paths.add(path)
        modified = _timestamp(item.get("server_modified"))
        parsed.append({"path": path, "name": name, "modified": modified})

    dated = [item for item in parsed if item["modified"] is not None]
    dated.sort(key=lambda item: (item["modified"], item["path"]), reverse=True)

    keep = set()
    daily_dates = []
    for item in dated:
        day = item["modified"].date()
        if day not in daily_dates:
            daily_dates.append(day)
        if day in daily_dates[:daily_keep]:
            keep.add(item["path"])

    months = []
    for item in dated:
        month = (item["modified"].year, item["modified"].month)
        if month not in months:
            months.append(month)
        if month in months[:monthly_keep]:
            keep.add(item["path"])

    if dated:
        keep.add(dated[0]["path"])

    unknown = {item["path"] for item in parsed if item["modified"] is None}
    keep.update(unknown)

    verified_retained = [
        item for item in dated
        if item["path"] in verified and item["path"] in keep
    ]
    candidates = []
    for item in dated:
        if item["path"] in keep:
            continue
        if any(newer["modified"] > item["modified"] for newer in verified_retained):
            candidates.append(item["path"])

    return {
        "policy": {"daily_snapshots": daily_keep, "monthly_snapshots": monthly_keep},
        "kept_paths": sorted(keep),
        "cleanup_candidates": sorted(candidates),
        "protected_unknown_timestamp_paths": sorted(unknown),
        "verified_retained_count": len(verified_retained),
        "deletion_enabled": False,
    }
