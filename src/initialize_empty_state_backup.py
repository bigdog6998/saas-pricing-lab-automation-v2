"""One-time, manual-only creation of an empty state baseline and Dropbox backup.

This module never runs the article pipeline or contacts WordPress. It is safe to
retry only when the existing state is exactly the same empty baseline.
"""
from __future__ import annotations

import os
from pathlib import Path

from .dropbox_backup import BackupError
from .dropbox_backup_workflow import upload_verified_snapshot
from .progress_store import load_progress
from .topic_manager import load_topics


EMPTY_STATE = '{"version":1,"topics":{}}\n'
STATE_FILES = ("progress.json", "topics.json")


def initialize_empty_state(data_dir: str | Path = "data") -> Path:
    """Create or validate an empty baseline without replacing existing files."""
    root = Path(data_dir)
    if root.is_symlink():
        raise BackupError("The project data path must not be a symbolic link.")
    if root.exists() and not root.is_dir():
        raise BackupError("The project data path is not a directory.")
    root.mkdir(parents=True, exist_ok=True)

    state_paths = {name: root / name for name in STATE_FILES}
    if any(path.is_symlink() for path in state_paths.values()):
        raise BackupError("Tracking state must not use symbolic links.")
    if any(path.exists() and not path.is_file() for path in state_paths.values()):
        raise BackupError("Tracking state paths must be regular files.")
    present = {name: path.exists() for name, path in state_paths.items()}
    if any(present.values()) and not all(present.values()):
        raise BackupError("Only part of the state exists; refusing to initialize.")

    content_dir = root / "content"
    if content_dir.exists() and (
        content_dir.is_symlink()
        or not content_dir.is_dir()
        or any(content_dir.iterdir())
    ):
        raise BackupError("Existing content data needs manual review; refusing to initialize.")

    allowed = set(STATE_FILES)
    if content_dir.exists():
        allowed.add("content")
    unexpected = {item.name for item in root.iterdir()} - allowed
    if unexpected:
        raise BackupError("Unexpected project data exists; refusing to initialize.")

    if not all(present.values()):
        # Do not overwrite either file. Exclusive creation makes an unexpected
        # concurrent or partial state change fail closed.
        for name in STATE_FILES:
            path = root / name
            try:
                with path.open("x", encoding="utf-8") as handle:
                    handle.write(EMPTY_STATE)
            except FileExistsError as error:
                raise BackupError("Project state changed during initialization; refusing to continue.") from error

    progress = load_progress(root / "progress.json", include_content=False)
    topics = load_topics(root / "topics.json")
    if progress["topics"] or topics["topics"]:
        raise BackupError("Existing topic history is not empty; refusing to create an empty baseline.")

    if not content_dir.exists():
        content_dir.mkdir()
    if any(content_dir.iterdir()):
        raise BackupError("Content records appeared during initialization; refusing to continue.")

    return root


def main() -> None:
    if os.getenv("CONFIRM_EMPTY_HISTORY", "").strip().lower() != "true":
        raise BackupError("Explicit empty-history confirmation is required.")

    data_dir = initialize_empty_state()
    result = upload_verified_snapshot(data_dir=data_dir)

    if result.get("status") != "uploaded_and_verified":
        raise BackupError("A verified Dropbox baseline backup was not confirmed.")

    print("Empty tracking state: validated")
    print("Content records: 0")
    print(f"Dropbox backup: {result['path']}")
    print(f"Backup size (bytes): {result['size']}")
    print(f"Files included: {result['file_count']}")
    print("Dropbox download and SHA-256 comparison: passed")
    print("Article pipeline: not run")
    print("WordPress requests or writes: 0")
    print("Public publishing: 0")
    print("Remote backup deletion: 0")


if __name__ == "__main__":
    main()
