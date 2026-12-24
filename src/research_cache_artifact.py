"""Safely restore short-lived research-cache artifact files.

The application performs full semantic/freshness validation before cache reuse.
This module provides the earlier filesystem and JSON safety boundary.
"""
import argparse
import json
import os
import re
import tempfile
from pathlib import Path


MAX_CACHE_FILE_BYTES = 1_000_000
CACHE_FILENAME = re.compile(r"[a-z0-9][a-z0-9-]{0,99}\.json\Z")


def _reject_json_constant(value):
    raise ValueError(f"Invalid JSON constant: {value}")


def restore_cache_artifact(artifact_dir, target_dir):
    """Validate every artifact entry, then atomically replace valid cache files."""
    root = Path(artifact_dir)
    target = Path(target_dir)

    if root.is_symlink() or not root.is_dir():
        raise ValueError("Research cache artifact directory is not a real directory.")
    if target.is_symlink():
        raise ValueError("Research cache destination must not be a symbolic link.")

    valid_files = []
    for source in root.iterdir():
        if source.is_symlink() or not source.is_file():
            continue
        if not CACHE_FILENAME.fullmatch(source.name):
            continue
        try:
            if source.stat().st_size > MAX_CACHE_FILE_BYTES:
                continue
            raw = source.read_bytes()
            if len(raw) > MAX_CACHE_FILE_BYTES:
                continue
            record = json.loads(
                raw.decode("utf-8"),
                parse_constant=_reject_json_constant,
            )
            if not isinstance(record, dict) or record.get("topic_id") != source.stem:
                continue
        except (OSError, UnicodeDecodeError, ValueError, RecursionError):
            continue
        valid_files.append((source.name, raw))

    if not valid_files:
        raise ValueError("No structurally safe research cache files were found.")

    target.mkdir(parents=True, exist_ok=True)
    if target.is_symlink() or not target.is_dir():
        raise ValueError("Research cache destination must be a real directory.")

    # Preflight all destinations before writing anything. Never follow or
    # overwrite a symlink, directory, or other non-regular destination.
    for name, _ in valid_files:
        destination = target / name
        if destination.is_symlink():
            raise ValueError("Refusing to overwrite a symlinked research cache file.")
        if destination.exists() and not destination.is_file():
            raise ValueError("Refusing to overwrite a non-file cache destination.")

    staged = []
    try:
        for name, raw in valid_files:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=target,
                prefix=f".{name}.",
                suffix=".restore-tmp",
                delete=False,
            ) as handle:
                temp_path = Path(handle.name)
                staged.append((temp_path, target / name))
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())

        for temporary, destination in staged:
            if destination.is_symlink():
                raise ValueError("Cache destination became a symlink during restore.")
            os.replace(temporary, destination)
        directory_fd = os.open(str(target), os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        for temporary, _ in staged:
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass

    return len(valid_files)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    restore = subparsers.add_parser("restore")
    restore.add_argument("artifact_dir")
    restore.add_argument("target_dir")
    args = parser.parse_args()

    if args.command == "restore":
        count = restore_cache_artifact(args.artifact_dir, args.target_dir)
        print(
            f"Restored {count} structurally safe research cache file(s). "
            "Full application cache validation remains mandatory before reuse."
        )


if __name__ == "__main__":
    main()
