import copy
import fcntl
import hashlib
import json
import os
import tempfile

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


DEFAULT_PATH = Path("data/progress.json")

MAX_CHECKPOINT_BYTES = 1_000_000
MAX_CONTENT_RECORD_BYTES = 500_000
MAX_PROGRESS_FILE_BYTES = 5_000_000
ORPHAN_CONTENT_GRACE_SECONDS = 24 * 60 * 60
CONTENT_KEYS = {"research", "article"}
EXTERNALIZED_KEYS = CONTENT_KEYS | {"quality", "evidence_audit", "source_quality_audit"}


def _reject_symlinked_path_components(path, description):
    """Reject existing symlink components before reading or writing state."""
    absolute = Path(os.path.abspath(os.fspath(path)))
    current = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        current = current / part
        if current.is_symlink():
            raise ValueError(f"{description} must not contain a symbolic link.")
    return absolute


def _fsync_directory(directory):
    """Persist directory-entry changes after an atomic rename."""
    descriptor = os.open(str(directory), os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)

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
            content_ref = record["checkpoint_data"].get("content_ref")
            if content_ref is not None and (
                not isinstance(content_ref, dict)
                or isinstance(content_ref.get("version"), bool)
                or content_ref.get("version") != 1
                or not isinstance(content_ref.get("sha256"), str)
                or len(content_ref["sha256"]) != 64
                or any(
                    character not in "0123456789abcdef"
                    for character in content_ref["sha256"]
                )
            ):
                raise ValueError("Invalid content reference.")
        except ValueError as error:
            raise ValueError(
                "Saved progress contains invalid checkpoint data."
            ) from error


def load_progress(
    path=DEFAULT_PATH,
    include_content=True,
    recover_invalid_topics=False,
):
    """Load progress; optionally quarantine malformed individual topic records.

    Invalid JSON, invalid top-level structure, unsafe paths, and invalid topic
    identifiers remain fatal. Quarantined records are preserved verbatim in
    the invalid_topics map so completed history is never silently discarded.
    """

    if not isinstance(recover_invalid_topics, bool):
        raise ValueError("recover_invalid_topics must be true or false.")

    path = _reject_symlinked_path_components(path, "Progress path")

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
        or isinstance(data.get("version"), bool) or data.get("version") != 1
        or not isinstance(data.get("topics"), dict)
    ):
        raise ValueError("Saved progress has an invalid format.")

    invalid_topics = data.get("invalid_topics", {})
    if not isinstance(invalid_topics, dict):
        raise ValueError("Saved progress quarantine has an invalid format.")
    for topic_id in invalid_topics:
        if not isinstance(topic_id, str) or not topic_id.strip():
            raise ValueError("Saved progress quarantine contains an invalid topic ID.")
        if topic_id in data["topics"]:
            raise ValueError("A topic cannot be both active and quarantined.")

    valid_topics = {}
    quarantined = dict(invalid_topics)
    for topic_id, record in data["topics"].items():
        if not isinstance(topic_id, str) or not topic_id.strip():
            raise ValueError("Saved progress contains an invalid topic record.")
        try:
            _validate_topic_record(record)
            checkpoint = record.get("checkpoint_data", {})
            content_ref = checkpoint.get("content_ref") if isinstance(checkpoint, dict) else None
            if recover_invalid_topics and content_ref is not None:
                content_directory = Path(path).parent / "content"
                if not content_directory.is_dir():
                    raise ValueError("Saved progress content directory is unavailable.")
                _read_topic_content(topic_id, content_ref, path)
        except ValueError as error:
            if (
                not recover_invalid_topics
                or "symbolic link" in str(error).casefold()
                or str(error).startswith("Saved progress content directory")
            ):
                raise
            quarantined[topic_id] = record
            continue
        valid_topics[topic_id] = record

    data["topics"] = valid_topics
    if quarantined:
        data["invalid_topics"] = quarantined
    else:
        data.pop("invalid_topics", None)

    if include_content:
        rehydrated_topics = {}
        for topic_id, record in data["topics"].items():
            try:
                _rehydrate_topic_record(topic_id, record, path)
                checkpoint = record.get("checkpoint_data", {})
                if isinstance(checkpoint, dict):
                    _validate_checkpoint_data(checkpoint)
            except ValueError as error:
                if (
                    not recover_invalid_topics
                    or "symbolic link" in str(error).casefold()
                ):
                    raise
                quarantined[topic_id] = record
                continue
            rehydrated_topics[topic_id] = record
        data["topics"] = rehydrated_topics
        if quarantined:
            data["invalid_topics"] = quarantined
        else:
            data.pop("invalid_topics", None)

    return data



def _content_file_path(topic_id, progress_path, content_sha256):
    """Return an immutable, content-addressed path for one topic record."""
    topic_digest = hashlib.sha256(topic_id.encode("utf-8")).hexdigest()
    return (
        Path(progress_path).parent
        / "content"
        / f"{topic_digest}-{content_sha256}.json"
    )


def _write_topic_content(topic_id, content, progress_path):
    """Atomically persist bulky pipeline data outside progress.json."""
    payload = {"version": 1, "topic_id": topic_id, **content}
    try:
        serialized = json.dumps(
            payload, ensure_ascii=False, indent=2, allow_nan=False
        )
    except (TypeError, ValueError, RecursionError) as error:
        raise ValueError("Article content could not be serialized.") from error

    raw = serialized.encode("utf-8")
    if len(raw) > MAX_CONTENT_RECORD_BYTES:
        raise ValueError("Article content record exceeds the allowed size.")

    digest = hashlib.sha256(raw).hexdigest()
    path = _reject_symlinked_path_components(
        _content_file_path(topic_id, progress_path, digest),
        "Progress content path",
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path = _reject_symlinked_path_components(path, "Progress content path")
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=path.parent, prefix=".content-", suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            temporary_file.write(raw)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary_path, path)
        _fsync_directory(path.parent)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()

    return digest


def _read_topic_content(topic_id, content_ref, progress_path):
    """Read one bounded content record and verify its stored digest."""
    if (
        not isinstance(content_ref, dict)
        or isinstance(content_ref.get("version"), bool)
        or content_ref.get("version") != 1
        or not isinstance(content_ref.get("sha256"), str)
        or len(content_ref["sha256"]) != 64
        or any(
            character not in "0123456789abcdef"
            for character in content_ref["sha256"]
        )
    ):
        raise ValueError("Saved article content reference is invalid.")

    path = _reject_symlinked_path_components(
        _content_file_path(topic_id, progress_path, content_ref["sha256"]),
        "Progress content path",
    )
    try:
        with path.open("rb") as content_file:
            raw = content_file.read(MAX_CONTENT_RECORD_BYTES + 1)
    except OSError as error:
        raise ValueError("Saved article content is unavailable.") from error

    if len(raw) > MAX_CONTENT_RECORD_BYTES:
        raise ValueError("Saved article content exceeds the allowed size.")
    if hashlib.sha256(raw).hexdigest() != content_ref.get("sha256"):
        raise ValueError("Saved article content failed its integrity check.")

    try:
        payload = json.loads(
            raw.decode("utf-8"),
            parse_constant=_reject_json_constant,
        )
    except (ValueError, UnicodeDecodeError, RecursionError) as error:
        raise ValueError("Saved article content could not be read.") from error

    if (
        not isinstance(payload, dict)
        or payload.get("version") != 1
        or payload.get("topic_id") != topic_id
        or set(payload) - {"version", "topic_id"} - EXTERNALIZED_KEYS
    ):
        raise ValueError("Saved article content has an invalid format.")

    result = {key: payload[key] for key in EXTERNALIZED_KEYS if key in payload}
    if not result:
        raise ValueError("Saved article content is empty.")
    if "research" in result and not isinstance(result["research"], dict):
        raise ValueError("Saved research content has an invalid format.")
    if "article" in result and not isinstance(result["article"], dict):
        raise ValueError("Saved article content has an invalid format.")
    for key in ("quality", "evidence_audit", "source_quality_audit"):
        if key in result and not isinstance(result[key], dict):
            raise ValueError("Saved quality content has an invalid format.")
    return result


def _rehydrate_topic_record(topic_id, record, progress_path):
    """Load one topic's bulky content into its in-memory checkpoint."""
    checkpoint = record.get("checkpoint_data")
    if not isinstance(checkpoint, dict):
        return record
    content_ref = checkpoint.get("content_ref")
    if content_ref is not None:
        checkpoint.update(
            _read_topic_content(topic_id, content_ref, progress_path)
        )
        checkpoint.pop("content_ref", None)
    return record


def load_topic_content(topic_id, progress_path=DEFAULT_PATH, record=None):
    """Load just one topic's research/article payload for streaming checks."""
    _validate_topic_id(topic_id)
    if record is None:
        data = load_progress(
            progress_path, include_content=False, recover_invalid_topics=True
        )
        record = data["topics"].get(topic_id)
    if not isinstance(record, dict):
        return {}
    record = copy.deepcopy(record)
    _rehydrate_topic_record(topic_id, record, progress_path)
    checkpoint = record.get("checkpoint_data", {})
    if not isinstance(checkpoint, dict):
        return {}
    return {key: checkpoint[key] for key in CONTENT_KEYS if key in checkpoint}



def verify_progress_content(progress, progress_path=DEFAULT_PATH):
    """Verify every external content record without retaining article bodies."""
    if not isinstance(progress, dict) or not isinstance(progress.get("topics"), dict):
        raise ValueError("Saved progress has an invalid format.")
    for topic_id, record in progress["topics"].items():
        checkpoint = record.get("checkpoint_data", {})
        content_ref = (
            checkpoint.get("content_ref")
            if isinstance(checkpoint, dict) else None
        )
        if content_ref is not None:
            _read_topic_content(topic_id, content_ref, progress_path)
    return True

def _externalize_progress_content(data, progress_path):
    """Move large research, article, and quality fields into integrity-checked files."""
    for topic_id, record in data["topics"].items():
        checkpoint = record.get("checkpoint_data")
        if not isinstance(checkpoint, dict):
            continue
        bulky_content = {
            key: checkpoint.pop(key)
            for key in EXTERNALIZED_KEYS
            if key in checkpoint
        }
        if bulky_content:
            digest = _write_topic_content(
                topic_id, bulky_content, progress_path
            )
            checkpoint["content_ref"] = {"version": 1, "sha256": digest}


def _cleanup_orphaned_content(data, progress_path):
    """Remove superseded content files only after progress points to new data."""
    content_dir = _reject_symlinked_path_components(
        Path(progress_path).parent / "content", "Progress content directory"
    )
    if not content_dir.exists():
        return
    referenced = set()
    all_records = {
        **data["topics"],
        **data.get("invalid_topics", {}),
    }
    for topic_id, record in all_records.items():
        checkpoint = record.get("checkpoint_data", {}) if isinstance(record, dict) else {}
        content_ref = (
            checkpoint.get("content_ref")
            if isinstance(checkpoint, dict) else None
        )
        if isinstance(content_ref, dict) and isinstance(content_ref.get("sha256"), str):
            referenced.add(
                _content_file_path(
                    topic_id, progress_path, content_ref["sha256"]
                ).name
            )
    now = datetime.now(timezone.utc).timestamp()
    for path in content_dir.glob("*.json"):
        if path.name in referenced:
            continue
        # A reader may have loaded the previous progress.json just before an
        # atomic replacement. Keep old immutable content long enough for that
        # reader to finish instead of deleting its referenced file immediately.
        try:
            age_seconds = now - path.stat().st_mtime
        except OSError:
            continue
        if age_seconds >= ORPHAN_CONTENT_GRACE_SECONDS:
            path.unlink()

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

    path = _reject_symlinked_path_components(path, "Progress path")
    path.parent.mkdir(parents=True, exist_ok=True)
    path = _reject_symlinked_path_components(path, "Progress path")

    _externalize_progress_content(data, path)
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
            temporary_file.flush()
            os.fsync(temporary_file.fileno())

        os.replace(temp_path, path)
        _fsync_directory(path.parent)
        _cleanup_orphaned_content(data, path)

    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()



@contextmanager
def _progress_lock(path):
    """Serialize progress read-modify-write operations across workers."""

    path = _reject_symlinked_path_components(path, "Progress path")
    path.parent.mkdir(parents=True, exist_ok=True)
    path = _reject_symlinked_path_components(path, "Progress path")
    lock_path = _reject_symlinked_path_components(
        path.with_name(path.name + ".lock"), "Progress lock path"
    )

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
    expected_checkpoint_data=None,
):
    """Save progress, optionally replacing previous checkpoint data.

    When expected_checkpoint_data is supplied, the update is rejected if
    another worker changed the saved checkpoint since the caller read it.
    """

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

    if expected_checkpoint_data is not None:
        _validate_checkpoint_data(expected_checkpoint_data)

    path = Path(path)
    with _progress_lock(path):
        data = load_progress(
            path, include_content=False, recover_invalid_topics=True
        )
        if topic_id in data.get("invalid_topics", {}):
            raise ValueError("This topic has a quarantined progress record and requires review.")
        existing = data["topics"].get(topic_id, {})
        if existing:
            _rehydrate_topic_record(topic_id, existing, path)

        if status == "published" and not existing.get("article_id"):
            raise ValueError("A confirmed article ID is required.")

        previous_steps = existing.get("completed_steps", [])
        combined_steps = list(dict.fromkeys(previous_steps + completed_steps))

        previous_checkpoint = existing.get("checkpoint_data", {})

        if (
            expected_checkpoint_data is not None
            and previous_checkpoint != expected_checkpoint_data
        ):
            raise RuntimeError(
                "Saved checkpoint changed during this operation; refusing to overwrite newer progress."
            )

        if replace_checkpoint:
            # Progress serialization externalizes bulky fields in-place. Keep
            # that storage transformation isolated from the caller's live
            # recovery checkpoint so later failure handlers retain research
            # and article records in memory.
            combined_checkpoint = copy.deepcopy(checkpoint_data or {})
        else:
            combined_checkpoint = {
                **copy.deepcopy(previous_checkpoint),
                **copy.deepcopy(checkpoint_data or {}),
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
    data = load_progress(
        path, include_content=False, recover_invalid_topics=True
    )
    if topic_id in data.get("invalid_topics", {}):
        return None
    record = data["topics"].get(topic_id)
    if record is not None:
        _rehydrate_topic_record(topic_id, record, path)
        checkpoint = record.get("checkpoint_data", {})
        if isinstance(checkpoint, dict):
            _validate_checkpoint_data(checkpoint)
    return record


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
        data = load_progress(
            path, include_content=False, recover_invalid_topics=True
        )
        if topic_id in data.get("invalid_topics", {}):
            raise ValueError("This topic has a quarantined progress record and requires review.")
        existing = data["topics"].get(topic_id, {})
        if existing:
            _rehydrate_topic_record(topic_id, existing, path)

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







