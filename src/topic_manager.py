import json
import re
import tempfile

from pathlib import Path


TOPICS_PATH = Path("data/topics.json")


def normalize_text(value: str) -> str:
    """Normalize text for duplicate comparisons."""

    if not isinstance(value, str) or not value.strip():
        raise ValueError("Topic text must be non-empty.")

    return " ".join(re.findall(r"[a-z0-9]+", value.lower()))


def make_topic_id(title: str) -> str:
    """Create a stable ID from a topic title."""

    normalized = normalize_text(title)
    return re.sub(r"\s+", "-", normalized)


def load_topics(path=TOPICS_PATH) -> dict:
    """Load the topic registry, creating an empty registry when needed."""

    path = Path(path)

    if not path.exists():
        return {"version": 1, "topics": {}}

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError("The topic registry could not be read.") from error

    if (
        not isinstance(data, dict)
        or data.get("version") != 1
        or not isinstance(data.get("topics"), dict)
    ):
        raise ValueError("The topic registry has an invalid format.")

    return data


def find_duplicate_topic(title: str, topics: dict | None = None) -> bool:
    """Check whether a title already exists in the topic registry."""

    normalized = normalize_text(title)
    topic_id = make_topic_id(title)

    if topics is None:
        topics = load_topics()

    for saved_id, record in topics["topics"].items():
        if not isinstance(record, dict):
            raise ValueError("The topic registry contains an invalid record.")

        saved_title = record.get("title", "")

        if not isinstance(saved_title, str) or not saved_title.strip():
            raise ValueError("A saved topic has an invalid title.")

        if (
            saved_id == topic_id
            or normalize_text(saved_title) == normalized
        ):
            return True

    return False


def get_registered_topic(title: str, path=TOPICS_PATH) -> dict | None:
    """Return an existing registration matching a title, if present."""

    normalized = normalize_text(title)
    topic_id = make_topic_id(title)
    data = load_topics(path)

    for saved_id, record in data["topics"].items():
        if not isinstance(record, dict):
            raise ValueError("The topic registry contains an invalid record.")

        saved_title = record.get("title", "")

        if not isinstance(saved_title, str) or not saved_title.strip():
            raise ValueError("A saved topic has an invalid title.")

        if (
            saved_id == topic_id
            or normalize_text(saved_title) == normalized
        ):
            return {
                "topic_id": saved_id,
                **record,
            }

    return None


def register_topic(title: str, path=TOPICS_PATH) -> dict:
    """Register a new topic, refusing duplicate titles."""

    path = Path(path)
    data = load_topics(path)

    if find_duplicate_topic(title, data):
        raise ValueError("This topic has already been registered.")

    topic_id = make_topic_id(title)

    record = {
        "title": title.strip(),
        "status": "new",
    }

    data["topics"][topic_id] = record

    path.parent.mkdir(parents=True, exist_ok=True)

    temporary_path = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            json.dump(data, temporary_file, ensure_ascii=False, indent=2)

        temporary_path.replace(path)

    finally:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink()

    return {
        "topic_id": topic_id,
        **record,
    }

