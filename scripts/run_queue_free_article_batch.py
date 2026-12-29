"""CLI entry point for an explicitly approved, local-only queue-free article batch."""
from __future__ import annotations

import json
import os
from pathlib import Path

from src.lean_article_runner import run_article_batch
from src.progress_store import load_progress, load_topic_content
from src.queue_free_article_generation import generate_verified_article
from src.topic_manager import load_topics


def _positive_int(name: str, default: int, maximum: int) -> int:
    raw = os.getenv(name, str(default))
    try:
        value = int(raw)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{name} must be an integer.") from error
    if value < 1 or value > maximum:
        raise ValueError(f"{name} must be between 1 and {maximum}.")
    return value


def load_existing_corpus(progress_path: Path) -> tuple[list[str], list[dict]]:
    """Load known titles and saved article text for prompt and duplicate checks."""
    registry = load_topics()
    progress = load_progress(
        progress_path,
        include_content=False,
        recover_invalid_topics=True,
    )
    titles = []
    for record in registry.get("topics", {}).values():
        if isinstance(record, dict) and isinstance(record.get("title"), str):
            titles.append(record["title"])
    articles = []
    for topic_id, record in progress.get("topics", {}).items():
        if not isinstance(record, dict):
            continue
        title = record.get("title")
        if isinstance(title, str) and title.strip():
            titles.append(title)
        payload = load_topic_content(topic_id, progress_path, record)
        article_record = payload.get("article", {})
        article_text = (
            article_record.get("article")
            if isinstance(article_record, dict)
            else article_record if isinstance(article_record, str) else None
        )
        if isinstance(article_text, str) and article_text.strip():
            articles.append({"topic_id": topic_id, "article": article_text})
    return sorted(set(titles)), articles


def main() -> int:
    if os.getenv("QUEUE_FREE_RUN_APPROVED", "").strip().lower() != "true":
        print(json.dumps({
            "status": "preflight_only",
            "paid_model_calls": 0,
            "article_generation_started": False,
            "wordpress_writes": 0,
            "reason": "Explicit paid-generation approval was not supplied.",
        }, indent=2))
        return 0

    target = _positive_int("QUEUE_FREE_TARGET_ARTICLES", 1, 120)
    raw_attempts = os.getenv("QUEUE_FREE_MAX_ATTEMPTS", "0").strip()
    max_attempts = (
        target * 3
        if raw_attempts in {"", "0"}
        else _positive_int("QUEUE_FREE_MAX_ATTEMPTS", target * 3, 360)
    )
    if max_attempts < target:
        raise ValueError("QUEUE_FREE_MAX_ATTEMPTS cannot be lower than the article target.")
    progress_path = Path(os.getenv("QUEUE_FREE_PROGRESS_PATH", "data/progress.json"))
    output_path = Path(os.getenv("QUEUE_FREE_OUTPUT_PATH", "artifacts/queue_free_articles.jsonl"))
    existing_titles, existing_articles = load_existing_corpus(progress_path)

    result = run_article_batch(
        generate_verified_article,
        target_articles=target,
        existing_titles=existing_titles,
        existing_articles=existing_articles,
        max_attempts=max_attempts,
        max_consecutive_failures=8,
        output_path=output_path,
    )
    summary_path = output_path.with_name("queue_free_batch_summary.json")
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "target_articles": result["target_articles"],
        "articles_created": result["articles_created"],
        "attempts": result["attempts"],
        "stop_reason": result["stop_reason"],
        "completed": result["completed"],
        "published": False,
        "wordpress_written": False,
        "output_path": str(output_path),
    }, indent=2))
    return 0 if result["completed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
