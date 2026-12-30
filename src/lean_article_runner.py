"""Run the simple research-and-writing path in bounded batches.

Individual article failures are skipped and recorded. Posting is separate.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Callable


DEFAULT_MAX_ATTEMPTS_PER_ARTICLE = 3
DEFAULT_MAX_CONSECUTIVE_FAILURES = 8


def _title_key(value: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", value.casefold()))


def _write_record(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")


def run_article_batch(
    generate_article: Callable[..., dict],
    *,
    target_articles: int,
    existing_titles: list[str] | None = None,
    existing_articles: list[dict] | None = None,
    max_attempts: int | None = None,
    max_consecutive_failures: int = DEFAULT_MAX_CONSECUTIVE_FAILURES,
    output_path: str | Path | None = None,
) -> dict:
    """Generate a bounded batch, continuing after an individual article fails.

    Successful article records are appended immediately to output_path when
    supplied. The file is a local JSONL artifact, not a WordPress upload.
    """
    if not callable(generate_article):
        raise ValueError("An article generator callable is required.")
    if not isinstance(target_articles, int) or isinstance(target_articles, bool) or target_articles < 1:
        raise ValueError("target_articles must be a positive integer.")
    if max_attempts is None:
        max_attempts = target_articles * DEFAULT_MAX_ATTEMPTS_PER_ARTICLE
    if not isinstance(max_attempts, int) or isinstance(max_attempts, bool) or max_attempts < target_articles:
        raise ValueError("max_attempts must be an integer at least as large as target_articles.")
    if not isinstance(max_consecutive_failures, int) or isinstance(max_consecutive_failures, bool) or max_consecutive_failures < 1:
        raise ValueError("max_consecutive_failures must be a positive integer.")

    titles = list(existing_titles or [])
    articles = list(existing_articles or [])
    seen = {_title_key(title) for title in titles if isinstance(title, str)}
    successes = []
    failures = []
    attempts = 0
    consecutive_failures = 0
    output = Path(output_path) if output_path is not None else None
    stop_reason = "target_reached"

    while len(successes) < target_articles and attempts < max_attempts:
        if consecutive_failures >= max_consecutive_failures:
            stop_reason = "consecutive_failure_limit"
            break
        attempts += 1
        print(f"[ARTICLE ATTEMPT] attempt={attempts} status=started")
        try:
            result = generate_article(
                existing_titles=titles[-200:],
                existing_articles=articles[-200:],
            )
            if not isinstance(result, dict):
                raise ValueError("Generator returned a non-object result.")
            topic = result.get("topic")
            article = result.get("article")
            if not isinstance(topic, dict) or not isinstance(topic.get("title"), str):
                raise ValueError("Generator result has no valid topic title.")
            if not isinstance(article, str) or not article.strip():
                raise ValueError("Generator result has no article text.")
            title = topic["title"].strip()
            key = _title_key(title)
            if not key or key in seen:
                raise ValueError("Generated topic duplicates an existing or earlier article title.")
            quality = result.get("quality")
            if not isinstance(quality, dict) or quality.get("passed") is not True:
                raise ValueError("Generated article did not pass its quality checks.")
            record = {
                "attempt": attempts,
                "topic": topic,
                "article": article,
                "source": result.get("source", {}),
                "models": result.get("models", {}),
                "quality": quality,
                "published": False,
                "wordpress_written": False,
            }
            if output is not None:
                _write_record(output, record)
            successes.append(record)
            print(
                f"[ARTICLE ATTEMPT] attempt={attempts} status=accepted "
                f"title={title[:180]!r}"
            )
            seen.add(key)
            titles.append(title)
            articles.append({
                "article_id": f"lean-batch-{attempts}",
                "title": title,
                "content": article,
            })
            consecutive_failures = 0
        except Exception as error:  # one bad topic/article must not abort the batch
            failure = {
                "attempt": attempts,
                "error_type": type(error).__name__,
                "error": str(error)[:1000],
            }
            failures.append(failure)
            attempted_title = getattr(error, "attempted_topic_title", None)
            if isinstance(attempted_title, str) and attempted_title.strip():
                attempted_key = _title_key(attempted_title)
                if attempted_key and attempted_key not in seen:
                    seen.add(attempted_key)
                    titles.append(attempted_title.strip())
                    print(f"[ARTICLE TOPIC] marked attempted to avoid repeat: {attempted_title[:160]!r}")
            print(
                f"[ARTICLE ATTEMPT] attempt={attempts} status=failed "
                f"error_type={failure['error_type']} reason={failure['error']!r}"
            )
            debug_path = Path(
                os.getenv(
                    "QUEUE_FREE_DEBUG_PATH",
                    "artifacts/queue_free_attempt_debug.jsonl",
                )
            )
            debug_path.parent.mkdir(parents=True, exist_ok=True)
            with debug_path.open("a", encoding="utf-8") as debug_stream:
                debug_stream.write(
                    json.dumps(
                        {"stage": "batch_attempt", "status": "failed", **failure},
                        ensure_ascii=False,
                    ) + "\n"
                )
            consecutive_failures += 1
            if consecutive_failures >= max_consecutive_failures:
                stop_reason = "consecutive_failure_limit"
                break

    if len(successes) < target_articles and stop_reason != "consecutive_failure_limit":
        stop_reason = "attempt_limit"
    return {
        "target_articles": target_articles,
        "articles_created": len(successes),
        "attempts": attempts,
        "max_attempts": max_attempts,
        "failures": failures,
        "stop_reason": stop_reason,
        "completed": len(successes) == target_articles,
        "published": False,
        "wordpress_written": False,
        "output_path": str(output) if output is not None else None,
        "results": successes,
    }
