"""Crash-safe persistence for the 30-day release calendar."""
import json
import os
import tempfile
from pathlib import Path

from .progress_store import (
    _fsync_directory,
    _progress_lock,
    _reject_symlinked_path_components,
)
from .scheduled_release_calendar import validate_release_calendar


DEFAULT_SCHEDULE_PATH = Path("data/scheduled_release_calendar.json")
MAX_SCHEDULE_BYTES = 1_000_000


def load_release_calendar(path=DEFAULT_SCHEDULE_PATH):
    """Load a bounded, validated release calendar or return None if absent."""
    path = _reject_symlinked_path_components(Path(path), "Release calendar path")
    if not path.exists():
        return None
    try:
        with path.open("rb") as schedule_file:
            raw = schedule_file.read(MAX_SCHEDULE_BYTES + 1)
        if len(raw) > MAX_SCHEDULE_BYTES:
            raise ValueError("Saved release calendar exceeds the allowed size.")
        manifest = json.loads(raw.decode("utf-8"))
        validate_release_calendar(manifest)
        revision = manifest.get("revision")
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
            raise ValueError("Saved release calendar revision is invalid.")
        return manifest
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError("Saved release calendar could not be read.") from error


def save_release_calendar(manifest, path=DEFAULT_SCHEDULE_PATH, expected_revision=None):
    """Atomically save a validated manifest with optimistic concurrency control."""
    validate_release_calendar(manifest)
    if not isinstance(manifest, dict):
        raise ValueError("Release calendar must be an object.")
    if expected_revision is not None and (
        isinstance(expected_revision, bool)
        or not isinstance(expected_revision, int)
        or expected_revision < 0
    ):
        raise ValueError("Expected release calendar revision is invalid.")

    path = _reject_symlinked_path_components(Path(path), "Release calendar path")
    with _progress_lock(path):
        current = load_release_calendar(path)
        current_revision = current.get("revision", 0) if current else 0
        if expected_revision is not None and current_revision != expected_revision:
            raise RuntimeError(
                "Release calendar changed since it was read; refusing to overwrite newer state."
            )
        if current is None and expected_revision not in (None, 0):
            raise RuntimeError("Release calendar does not exist at the expected revision.")
        updated = dict(manifest)
        updated["revision"] = current_revision + 1
        validate_release_calendar(updated)
        serialized = json.dumps(
            updated, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
        if len(serialized) > MAX_SCHEDULE_BYTES:
            raise ValueError("Release calendar exceeds the allowed size.")

        path.parent.mkdir(parents=True, exist_ok=True)
        path = _reject_symlinked_path_components(path, "Release calendar path")
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb", dir=path.parent, prefix=".release-calendar-", suffix=".tmp",
                delete=False,
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)
                temporary_file.write(serialized)
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.replace(temporary_path, path)
            _fsync_directory(path.parent)
        finally:
            if temporary_path is not None and temporary_path.exists():
                temporary_path.unlink()
        return updated
