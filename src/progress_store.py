import fcntl
import json
import os
import tempfile

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


DEFAULT_PATH = Path("data/progress.json")

MAX_CHECKPOINT_BYTES = 1_000_000
MAX_PROGRESS_FILE_BYTES = 5_000_000

VALID_STATUSES = {
    "in_progress",
    "completed",
    "needs_review",
    "failed",
    "published",
}


def _reject_json_constant(value):
    raise ValueError(f"Invalid JSON constant: {value}")


def _validate_topic_id(topic_id):
    if not isinstance(topic_id, str) or not topic_id.strip():
        raise ValueError("A topic ID is required.")


def _validate_status(status):
    if not isinstance(status, str) or status not in VALID_STATUSES:
        raise ValueError("Invalid progress status.")


def _validate_checkpoint_data(checkpoint_data):
    if not isinstance(checkpoint_data, dict):
        raise ValueError("Checkpoint data must be a dictionary.")

    try:
        serialized = json.dumps(
            checkpoint_data,
            ensure_ascii=False,
            allow_nan=False,
        )
    except (TypeError, ValueError, RecursionError) as error:
        raise ValueError(
            "Checkpoint data must contain valid JSON data."
        ) from error

    if len(serialized.encode("utf-8")) > MAX_CHECKPOINT_BYTES:
        raise ValueError("Checkpoint data exceeds the allowed size.")


def _validate_topic_record(record):
    if not isinstance(record, dict):
        raise ValueError("Saved progress contains an invalid topic record.")

    status = record.get("status")
    steps = record.get("completed_steps")

    if not isinstance(status, str) or status not in VALID_STATUSES:
        raise ValueError("Saved progress contains an invalid topic record.")

    if not isinstance(steps, list):
        raise ValueError("Saved progress contains an invalid topic record.")

    if not all(isinstance(step, str) for step in steps):
        raise ValueError("Saved progress contains an invalid topic record.")

    if "article_id" in record:
        article_id = record["article_id"]

        if not isinstance(article_id, str) or not article_id.strip():
            raise ValueError("Saved progress contains an invalid topic record.")

    if status == "published" and not record.get("article_id"):
        raise ValueError("Saved progress contains an invalid topic record.")

    if "checkpoint_data" in record:
        try:
            _validate_checkpoint_data(record["checkpoint_data"])
        except ValueError as error:
            raise ValueError(
                "Saved progress contains invalid checkpoint data."
            ) from error


def load_progress(path=DEFAULT_PATH):
    """Load and validate saved project progress."""

    path = Path(path)

    if not path.exists():
        return {"version": 1, "topics": {}}

    try:
        with path.open("rb") as progress_file:
            raw_data = progress_file.read(MAX_PROGRESS_FILE_BYTES + 1)

        if len(raw_data) > MAX_PROGRESS_FILE_BYTES:
            raise ValueError(
                "Saved progress file exceeds the allowed size."
            )

        data = json.loads(
            raw_data.decode("utf-8"),
            parse_constant=_reject_json_constant,
        )

    except ValueError as error:
        if "exceeds the allowed size" in str(error):
            raise
        raise ValueError("Saved progress could not be read.") from error

    except (OSError, UnicodeDecodeError, RecursionError) as error:
        raise ValueError("Saved progress could not be read.") from error

    if (
        not isinstance(data, dict)
        or data.get("version") != 1
        or not isinstance(data.get("topics"), dict)
    ):
        raise ValueError("Saved progress has an invalid format.")

    for topic_id, record in data["topics"].items():
        if not isinstance(topic_id, str) or not topic_id.strip():
            raise ValueError("Saved progress contains an invalid topic record.")

        _validate_topic_record(record)

    return data


def _serialize_progress(data):
    """Serialize progress and enforce the total file-size limit."""

    try:
        serialized = json.dumps(
            data,
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        )
    except (TypeError, ValueError, RecursionError) as error:
        raise ValueError("Progress data could not be serialized.") from error

    if len(serialized.encode("utf-8")) > MAX_PROGRESS_FILE_BYTES:
        raise ValueError(
            "Saved progress file exceeds the allowed size."
        )

    return serialized


def _write_progress(data, path):
    """Atomically write progress to disk."""

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    serialized = _serialize_progress(data)
    temp_path = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            delete=False,
        ) as temporary_file:
            temp_path = Path(temporary_file.name)
            temporary_file.write(serialized)

        os.replace(temp_path, path)

    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()



@contextmanager
def _progress_lock(path):
    """Serialize progress read-modify-write operations across workers."""

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_name(path.name + ".lock")

    with lock_path.open("a", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def save_progress(
    topic_id,
    completed_steps,
    status="in_progress",
    path=DEFAULT_PATH,
    checkpoint_data=None,
    replace_checkpoint=False,
):
    """Save progress, optionally replacing previous checkpoint data."""

    _validate_topic_id(topic_id)
    _validate_status(status)

    if not isinstance(completed_steps, list):
        raise ValueError("Completed steps must be a list.")

    if not all(isinstance(step, str) for step in completed_steps):
        raise ValueError("Every completed step must be text.")

    if not isinstance(replace_checkpoint, bool):
        raise ValueError("replace_checkpoint must be true or false.")

    if checkpoint_data is not None:
        _validate_checkpoint_data(checkpoint_data)

    path = Path(path)
    with _progress_lock(path):
        data = load_progress(path)
        existing = data["topics"].get(topic_id, {})

        if status == "published" and not existing.get("article_id"):
            raise ValueError("A confirmed article ID is required.")

        previous_steps = existing.get("completed_steps", [])
        combined_steps = list(dict.fromkeys(previous_steps + completed_steps))

        previous_checkpoint = existing.get("checkpoint_data", {})

        if replace_checkpoint:
            combined_checkpoint = checkpoint_data or {}
        else:
            combined_checkpoint = {
                **previous_checkpoint,
                **(checkpoint_data or {}),
            }

        _validate_checkpoint_data(combined_checkpoint)

        # Never downgrade a previously published topic.
        final_status = (
            "published"
            if existing.get("status") == "published"
            else status
        )

        updated = {
            **existing,
            "completed_steps": combined_steps,
            "status": final_status,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }

        if combined_checkpoint:
            updated["checkpoint_data"] = combined_checkpoint
        else:
            updated.pop("checkpoint_data", None)

        data["topics"][topic_id] = updated
        _write_progress(data, path)



def get_topic_progress(topic_id, path=DEFAULT_PATH):
    """Return saved progress for one topic."""

    _validate_topic_id(topic_id)
    data = load_progress(path)
    return data["topics"].get(topic_id)


def mark_published(topic_id, article_id, path=DEFAULT_PATH):
    """Record publication after WordPress confirms success."""

    _validate_topic_id(topic_id)

    if (
        not isinstance(article_id, (str, int))
        or isinstance(article_id, bool)
        or not str(article_id).strip()
    ):
        raise ValueError("A confirmed article ID is required.")

    article_id = str(article_id)

    path = Path(path)
    with _progress_lock(path):
        data = load_progress(path)
        existing = data["topics"].get(topic_id, {})

        # Never allow a published article ID to be silently replaced.
        if existing.get("status") == "published":
            existing_article_id = existing.get("article_id")

            if existing_article_id != article_id:
                raise ValueError(
                    "This topic is already published with a different article ID."
                )

        updated = {
            **existing,
            "completed_steps": existing.get("completed_steps", []),
            "status": "published",
            "article_id": article_id,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }

        data["topics"][topic_id] = updated
        _write_progress(data, path)







