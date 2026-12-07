import json
import re
import tempfile

from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from .gemini_research import research
from .official_sources import (
    fetch_official_page,
    normalize_approved_domains,
    validate_source_url,
)


CACHE_DIR = Path("data/research")
MAX_SOURCE_CONTENT = 30000
MAX_RESEARCH_CONTENT = 30000
MAX_CACHE_BYTES = 1_000_000
CACHE_MAX_AGE = timedelta(hours=24)


def validate_topic_id(topic_id: str) -> str:
    """Allow only safe topic IDs for cache filenames."""

    if (
        not isinstance(topic_id, str)
        or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,99}", topic_id)
    ):
        raise ValueError(
            "Topic ID must contain only lowercase letters, numbers, and hyphens."
        )

    return topic_id


def valid_https_url(url: str) -> bool:
    """Check basic HTTPS URL structure."""

    if not isinstance(url, str) or not url.strip():
        return False

    try:
        parsed = urlparse(url.strip())

        return (
            parsed.scheme.lower() == "https"
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
            and parsed.port in (None, 443)
            and not any(character.isspace() for character in url)
            and "\\" not in url
        )
    except ValueError:
        return False


def valid_timestamp(value: str) -> bool:
    """Require a valid ISO timestamp with timezone information."""

    if not isinstance(value, str) or not value.strip():
        return False

    try:
        parsed = datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )
        return parsed.tzinfo is not None and parsed.utcoffset() is not None
    except (ValueError, OverflowError):
        return False


def cache_is_fresh(checked_at: str) -> bool:
    """Return whether a cached research record is less than 24 hours old."""

    if not valid_timestamp(checked_at):
        return False

    try:
        saved_time = datetime.fromisoformat(
            checked_at.replace("Z", "+00:00")
        )

        age = datetime.now(timezone.utc) - saved_time.astimezone(
            timezone.utc
        )

    except (ValueError, OverflowError):
        return False

    return timedelta(0) <= age <= CACHE_MAX_AGE


def validate_cache_record(
    cached: dict,
    topic_id: str,
    prompt: str,
    source_url: str,
    approved_domains: list,
) -> bool:
    """Validate cached data before allowing it to be reused."""

    if not isinstance(cached, dict):
        raise ValueError(
            "The saved research cache has an invalid format."
        )

    required_fields = (
        "topic_id",
        "prompt",
        "source_url",
        "approved_domains",
        "checked_at",
        "research",
        "source_content",
        "model",
    )

    if not all(field in cached for field in required_fields):
        raise ValueError(
            "The saved research cache is missing required information."
        )

    if cached["topic_id"] != topic_id:
        return False

    if cached["prompt"] != prompt:
        return False

    if cached.get(
        "requested_source_url",
        cached["source_url"],
    ) != source_url:
        return False

    if cached["approved_domains"] != approved_domains:
        return False

    try:
        validate_source_url(cached["source_url"], set(approved_domains))
    except (TypeError, ValueError):
        return False

    if not valid_timestamp(cached["checked_at"]):
        return False

    if (
        not isinstance(cached["research"], str)
        or not cached["research"].strip()
        or len(cached["research"]) > MAX_RESEARCH_CONTENT
    ):
        return False

    if (
        not isinstance(cached["source_content"], str)
        or not cached["source_content"].strip()
        or len(cached["source_content"]) > MAX_SOURCE_CONTENT
        or cached.get("source_content_length") != len(cached["source_content"])
    ):
        return False

    if (
        not isinstance(cached["model"], str)
        or not cached["model"].strip()
    ):
        return False

    return cache_is_fresh(cached["checked_at"])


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

    if not valid_https_url(source_url):
        raise ValueError("A valid HTTPS source URL is required.")

    normalized_domains = sorted(
        normalize_approved_domains(approved_domains)
    )

    try:
        validate_source_url(source_url, set(normalized_domains))
    except ValueError as error:
        raise ValueError(
            "The requested source URL is not approved."
        ) from error

    cache_file = CACHE_DIR / f"{topic_id}.json"

    if cache_file.exists():
        try:
            with cache_file.open("rb") as cache_handle:
                raw_cache = cache_handle.read(MAX_CACHE_BYTES + 1)

            if len(raw_cache) > MAX_CACHE_BYTES:
                raise ValueError(
                    "The saved research cache exceeds the size limit."
                )

            cached = json.loads(
                raw_cache.decode("utf-8"),
                parse_constant=lambda value: (
                    (_ for _ in ()).throw(
                        ValueError("Invalid JSON constant.")
                    )
                ),
            )

        except ValueError as error:
            if "exceeds the size limit" in str(error):
                raise
            raise ValueError(
                "The saved research cache is invalid."
            ) from error

        except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
            raise ValueError(
                "The saved research cache is invalid."
            ) from error

        if validate_cache_record(
            cached,
            topic_id,
            prompt,
            source_url,
            normalized_domains,
        ):
            return cached

    # Fetch and verify the official source before using Gemini.
    source = fetch_official_page(source_url, approved_domains)

    if (
        not isinstance(source, dict)
        or not isinstance(source.get("content"), str)
        or not source["content"].strip()
        or len(source["content"]) > MAX_SOURCE_CONTENT
        or not isinstance(source.get("source_url"), str)
        or not valid_https_url(source["source_url"])
        or not valid_timestamp(source.get("checked_at"))
    ):
        if (
            isinstance(source, dict)
            and isinstance(source.get("content"), str)
            and len(source["content"]) > MAX_SOURCE_CONTENT
        ):
            raise ValueError(
                "The official source exceeds the allowed evidence limit."
            )
        raise ValueError("The official source returned invalid content.")

    try:
        validate_source_url(
            source["source_url"],
            set(normalized_domains),
        )
    except ValueError as error:
        raise ValueError(
            "The official source returned invalid content."
        ) from error

    source_content = source["content"]

    result = research(
        prompt,
        source_content=source_content,
    )

    if (
        not isinstance(result, dict)
        or not isinstance(result.get("research"), str)
        or not result["research"].strip()
        or len(result["research"]) > MAX_RESEARCH_CONTENT
        or not isinstance(result.get("model"), str)
        or not result["model"].strip()
    ):
        raise ValueError(
            "The research provider returned an invalid result."
        )

    record = {
        "topic_id": topic_id,
        "prompt": prompt,
        "requested_source_url": source_url,
        "source_url": source["source_url"],
        "approved_domains": normalized_domains,
        "checked_at": source["checked_at"],
        "research": result["research"],
        "source_content": source_content,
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

            temporary_file.flush()

        if temporary_path.stat().st_size > MAX_CACHE_BYTES:
            raise ValueError(
                "The new research cache exceeds the size limit."
            )

        temporary_path.replace(cache_file)

    finally:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink()

    return record




