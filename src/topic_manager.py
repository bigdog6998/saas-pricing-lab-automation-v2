import fcntl
import json
import os
import re
import tempfile

from pathlib import Path


class TopicRegistryError(RuntimeError):
    """The shared topic registry cannot be safely read or written."""


TOPICS_PATH = Path("data/topics.json")

MAX_TOPICS_FILE_BYTES = 5_000_000

def _reject_symlinked_path_components(path, description):
    """Reject existing symlink components before topic-registry access."""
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


VALID_TOPIC_STATUSES = {
    "new",
    "in_progress",
    "completed",
    "needs_review",
    "failed",
    "published",
}


def _reject_json_constant(value):
    raise ValueError(f"Invalid JSON constant: {value}")


def normalize_text(value: str) -> str:
    """Normalize text for duplicate comparisons."""

    if not isinstance(value, str) or not value.strip():
        raise ValueError("Topic text must be non-empty.")

    return " ".join(re.findall(r"[a-z0-9]+", value.lower()))


def make_topic_id(title: str) -> str:
    """Create a stable ID from a topic title."""

    normalized = normalize_text(title)
    return re.sub(r"\s+", "-", normalized)


def _validate_topic_record(topic_id, record):
    """Validate one saved topic registry record."""

    if not isinstance(topic_id, str) or not topic_id.strip():
        raise ValueError("The topic registry contains an invalid topic ID.")

    if not isinstance(record, dict):
        raise ValueError("The topic registry contains an invalid record.")

    title = record.get("title")
    status = record.get("status")

    if not isinstance(title, str) or not title.strip():
        raise ValueError("A saved topic has an invalid title.")

    if not isinstance(status, str) or status not in VALID_TOPIC_STATUSES:
        raise ValueError("A saved topic has an invalid status.")


def _validate_topics_data(data):
    """Validate the complete topic registry."""

    if (
        not isinstance(data, dict)
        or isinstance(data.get("version"), bool) or data.get("version") != 1
        or not isinstance(data.get("topics"), dict)
    ):
        raise ValueError("The topic registry has an invalid format.")

    for topic_id, record in data["topics"].items():
        _validate_topic_record(topic_id, record)

    return data


def _serialize_topics(data):
    """Serialize and validate the topic registry size."""

    _validate_topics_data(data)

    try:
        serialized = json.dumps(
            data,
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        )
    except (TypeError, ValueError, RecursionError) as error:
        raise ValueError(
            "The topic registry could not be serialized."
        ) from error

    if len(serialized.encode("utf-8")) > MAX_TOPICS_FILE_BYTES:
        raise ValueError(
            "The topic registry exceeds the allowed file size."
        )

    return serialized


def load_topics(path=TOPICS_PATH) -> dict:
    """Load and validate the topic registry."""

    path = _reject_symlinked_path_components(path, "Topic registry path")

    if not path.exists():
        return {"version": 1, "topics": {}}

    try:
        with path.open("rb") as registry_file:
            raw_data = registry_file.read(MAX_TOPICS_FILE_BYTES + 1)

        if len(raw_data) > MAX_TOPICS_FILE_BYTES:
            raise ValueError(
                "The topic registry exceeds the allowed file size."
            )

        data = json.loads(
            raw_data.decode("utf-8"),
            parse_constant=_reject_json_constant,
        )

    except ValueError as error:
        if "exceeds the allowed file size" in str(error):
            raise
        raise ValueError("The topic registry could not be read.") from error

    except (OSError, UnicodeDecodeError, RecursionError) as error:
        raise ValueError("The topic registry could not be read.") from error

    return _validate_topics_data(data)


def find_duplicate_topic(title: str, topics: dict | None = None) -> bool:
    """Check whether a title already exists in the topic registry."""

    normalized = normalize_text(title)
    topic_id = make_topic_id(title)

    if topics is None:
        topics = load_topics()

    _validate_topics_data(topics)

    for saved_id, record in topics["topics"].items():
        saved_title = record["title"]

        if (
            saved_id == topic_id
            or normalize_text(saved_title) == normalized
        ):
            return True

    return False


_TOPIC_OVERLAP_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "best", "by", "for", "from",
    "how", "in", "into", "is", "of", "on", "or", "the", "to", "what",
    "when", "with", "your", "guide", "explained", "review", "reviews",
    "comparison", "compare", "choosing", "choose", "crm", "software",
    "saas", "pricing", "free", "paid", "tier", "tiers", "limit", "limits",
    "cost", "costs",
}


def find_topic_overlaps(
    title: str,
    topics: dict | None = None,
    exclude_topic_id: str | None = None,
    minimum_shared_terms: int = 2,
    minimum_similarity: float = 0.28,
) -> list[str]:
    """Return saved topic IDs with substantial title-term overlap.

    This is a conservative review screen, not proof that two articles are
    duplicates. Generic editorial words are ignored; likely overlaps are
    surfaced before research so they can be reviewed without spending API
    credits or producing another article.
    """
    normalized = normalize_text(title)
    candidate_terms = {
        term for term in normalized.split()
        if term not in _TOPIC_OVERLAP_STOPWORDS
    }
    if not candidate_terms:
        return []

    if (
        not isinstance(minimum_shared_terms, int)
        or isinstance(minimum_shared_terms, bool)
        or minimum_shared_terms < 1
        or not isinstance(minimum_similarity, (int, float))
        or isinstance(minimum_similarity, bool)
        or not 0 < minimum_similarity <= 1
    ):
        raise ValueError("Topic overlap thresholds are invalid.")

    if topics is None:
        topics = load_topics()
    _validate_topics_data(topics)

    overlaps = []
    for saved_id, record in topics["topics"].items():
        if saved_id == exclude_topic_id:
            continue
        saved_terms = {
            term for term in normalize_text(record["title"]).split()
            if term not in _TOPIC_OVERLAP_STOPWORDS
        }
        shared = candidate_terms & saved_terms
        union = candidate_terms | saved_terms
        similarity = len(shared) / len(union) if union else 0.0
        if (
            len(shared) >= minimum_shared_terms
            and similarity >= minimum_similarity
        ):
            overlaps.append(saved_id)

    return sorted(overlaps)


def get_registered_topic(title: str, path=TOPICS_PATH) -> dict | None:
    """Return an existing registration matching a title, if present."""

    normalized = normalize_text(title)
    topic_id = make_topic_id(title)
    data = load_topics(path)

    for saved_id, record in data["topics"].items():
        saved_title = record["title"]

        if (
            saved_id == topic_id
            or normalize_text(saved_title) == normalized
        ):
            return {
                "topic_id": saved_id,
                **record,
            }

    return None


def _write_topics(data, path):
    """Atomically save the topic registry."""

    path = _reject_symlinked_path_components(path, "Topic registry path")
    path.parent.mkdir(parents=True, exist_ok=True)
    path = _reject_symlinked_path_components(path, "Topic registry path")

    serialized = _serialize_topics(data)
    temporary_path = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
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


def _register_topic(title: str, path=TOPICS_PATH) -> dict:
    """Register a new topic atomically, including across concurrent runs."""

    if not isinstance(title, str) or not title.strip():
        raise ValueError("Topic text must be non-empty.")

    path = _reject_symlinked_path_components(path, "Topic registry path")
    path.parent.mkdir(parents=True, exist_ok=True)
    path = _reject_symlinked_path_components(path, "Topic registry path")
    lock_path = _reject_symlinked_path_components(
        path.with_name(path.name + ".lock"), "Topic registry lock path"
    )

    # GitHub Actions and the target WordPress hosting environment are Linux.
    # Hold the lock across read/check/write so simultaneous workers cannot
    # both approve the same title or overwrite one another's registry update.
    with lock_path.open("a", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            data = load_topics(path)

            if find_duplicate_topic(title, data):
                raise ValueError("This topic has already been registered.")

            topic_id = make_topic_id(title)

            record = {
                "title": title.strip(),
                "status": "new",
            }

            data["topics"][topic_id] = record
            _write_topics(data, path)

            return {
                "topic_id": topic_id,
                **record,
            }
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

def register_topic(title: str, path=TOPICS_PATH) -> dict:
    """Register a topic, treating shared registry I/O failures as run-wide."""
    try:
        return _register_topic(title, path)
    except TopicRegistryError:
        raise
    except OSError as error:
        raise TopicRegistryError(
            "The shared topic registry is unavailable; refusing to continue."
        ) from error
