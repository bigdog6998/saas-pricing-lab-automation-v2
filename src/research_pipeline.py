
import json
import re
import tempfile

from pathlib import Path

from .gemini_research import research
from .official_sources import (
    fetch_official_page,
    normalize_approved_domains,
)


CACHE_DIR = Path("data/research")
MAX_SOURCE_CONTENT = 30000


def validate_topic_id(topic_id: str) -> str:
    """Allow only safe topic IDs for cache filenames."""

    if (
        not isinstance(topic_id, str)
        or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,99}", topic_id)
    ):
        raise ValueError("Topic ID must contain only lowercase letters, numbers, and hyphens.")

    return topic_id


def research_official_source(
    topic_id: str,
    prompt: str,
    source_url: str,
    approved_domains: list[str],
) -> dict:
    """Fetch an approved source and safely cache its research result."""

    topic_id = validate_topic_id(topic_id)

    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("A valid research prompt is required.")

    if not isinstance(source_url, str) or not source_url.strip():
        raise ValueError("A valid source URL is required.")

    normalized_domains = sorted(
        normalize_approved_domains(approved_domains)
    )

    cache_file = CACHE_DIR / f"{topic_id}.json"

    if cache_file.exists():
        try:
            cached = json.loads(
                cache_file.read_text(encoding="utf-8")
            )
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError(
                "The saved research cache is invalid."
            ) from error

        if not isinstance(cached, dict):
            raise ValueError("The saved research cache has an invalid format.")

        required_fields = (
            "topic_id",
            "prompt",
            "source_url",
            "approved_domains",
            "checked_at",
            "research",
            "model",
        )

        if not all(field in cached for field in required_fields):
            raise ValueError(
                "The saved research cache is missing required information."
            )

        if (
            cached["topic_id"] == topic_id
            and cached["source_url"] == source_url
            and cached["prompt"] == prompt
            and cached["approved_domains"] == normalized_domains
            and isinstance(cached["research"], str)
            and cached["research"].strip()
        ):
            return cached

    # Fetch and verify the official source before using Gemini.
    source = fetch_official_page(source_url, approved_domains)
    source_content = source["content"][:MAX_SOURCE_CONTENT]

    result = research(
        prompt,
        source_content=source_content,
    )

    if (
        not isinstance(result, dict)
        or not isinstance(result.get("research"), str)
        or not result["research"].strip()
        or not isinstance(result.get("model"), str)
    ):
        raise ValueError("The research provider returned an invalid result.")

    record = {
        "topic_id": topic_id,
        "prompt": prompt,
        "source_url": source["source_url"],
        "approved_domains": normalized_domains,
        "checked_at": source["checked_at"],
        "research": result["research"],
        "model": result["model"],
        "source_content_length": len(source_content),
    }

    CACHE_DIR.mkdir(parents=True, exist_ok=True)

    temporary_path = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=CACHE_DIR,
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)

            json.dump(
                record,
                temporary_file,
                ensure_ascii=False,
                indent=2,
            )

        temporary_path.replace(cache_file)

    finally:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink()

    return record

