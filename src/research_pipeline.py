from pathlib import Path
import json

from .gemini_research import research
from .official_sources import fetch_official_page


CACHE_DIR = Path("data/research")
MAX_SOURCE_CONTENT = 30000


def research_official_source(
    topic_id: str,
    prompt: str,
    source_url: str,
    approved_domains: list[str],
) -> dict:
    """Fetch an approved source and save its research result for reuse."""

    if not isinstance(topic_id, str) or not topic_id.strip():
        raise ValueError("A valid topic ID is required.")

    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("A research prompt is required.")

    cache_file = CACHE_DIR / f"{topic_id}.json"

    if cache_file.exists():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError("The saved research cache is invalid.") from error

        if (
            cached.get("topic_id") == topic_id
            and cached.get("source_url") == source_url
            and cached.get("prompt") == prompt
            and cached.get("research")
        ):
            return cached

    source = fetch_official_page(source_url, approved_domains)
    source_content = source["content"][:MAX_SOURCE_CONTENT]

    result = research(
        prompt,
        source_content=source_content,
    )

    record = {
        "topic_id": topic_id,
        "prompt": prompt,
        "source_url": source["source_url"],
        "checked_at": source["checked_at"],
        "research": result["research"],
        "model": result["model"],
        "source_content_length": len(source_content),
    }

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    temporary_file = cache_file.with_suffix(".tmp")

    try:
        temporary_file.write_text(
            json.dumps(record, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temporary_file.replace(cache_file)
    finally:
        if temporary_file.exists():
            temporary_file.unlink()

    return record
