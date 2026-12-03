import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path


DEFAULT_PATH = Path("data/progress.json")

VALID_STATUSES = {
    "in_progress",
    "completed",
    "failed",
    "published",
}


def _atomic_write(data, path):
    """Write progress safely using a temporary file."""

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    temp_path = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            delete=False,
        ) as temporary_file:
            temp_path = Path(temporary_file.name)
            json.dump(data, temporary_file, indent=2)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())

        os.replace(temp_path, path)

    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()


def load_progress(path=DEFAULT_PATH):
    """Load saved project progress."""

    path = Path(path)

    if not path.exists():
        return {"version": 1, "topics": {}}

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as error:
        raise ValueError("Saved progress could not be read.") from error

    if (
        not isinstance(data, dict)
        or data.get("version") != 1
        or not isinstance(data.get("topics"), dict)
    ):
        raise ValueError("Saved progress has an invalid format.")

    for topic_id, record in data["topics"].items():
        if (
            not isinstance(topic_id, str)
            or not topic_id.strip()
            or not isinstance(record, dict)
            or record.get("status") not in VALID_STATUSES
            or not isinstance(record.get("completed_steps"), list)
            or not all(
                isinstance(step, str)
                for step in record["completed_steps"]
            )
        ):
            raise ValueError("Saved progress has an invalid topic record.")

    return data


def save_progress(
    topic_id,
    completed_steps,
    status="in_progress",
    path=DEFAULT_PATH,
):
    """Save completed steps for a topic."""

    if not isinstance(topic_id, str) or not topic_id.strip():
        raise ValueError("A topic ID is required.")

    if status not in VALID_STATUSES:
        raise ValueError("Invalid progress status.")

    if not isinstance(completed_steps, list):
        raise ValueError("Completed steps must be a list.")

    if not all(isinstance(step, str) for step in completed_steps):
        raise ValueError("Every completed step must be text.")

    path = Path(path)
    data = load_progress(path)
    existing = data["topics"].get(topic_id, {})

    updated = {
        **existing,
        "completed_steps": list(dict.fromkeys(completed_steps)),
        "status": status,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }

    data["topics"][topic_id] = updated

    _atomic_write(data, path)


def get_topic_progress(topic_id, path=DEFAULT_PATH):
    """Return saved progress for one topic."""

    if not isinstance(topic_id, str) or not topic_id.strip():
        raise ValueError("A topic ID is required.")

    data = load_progress(path)
    return data["topics"].get(topic_id)


def mark_published(topic_id, article_id, path=DEFAULT_PATH):
    """Record publication after WordPress confirms success."""

    if not isinstance(article_id, (str, int)) or not str(article_id).strip():
        raise ValueError("A confirmed article ID is required.")

    if isinstance(article_id, bool):
        raise ValueError("A confirmed article ID is required.")

    if not isinstance(topic_id, str) or not topic_id.strip():
        raise ValueError("A topic ID is required.")

    path = Path(path)
    data = load_progress(path)
    existing = data["topics"].get(topic_id, {})

    updated = {
        **existing,
        "completed_steps": existing.get("completed_steps", []),
        "status": "published",
        "article_id": str(article_id),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }

    data["topics"][topic_id] = updated

    _atomic_write(data, path)
