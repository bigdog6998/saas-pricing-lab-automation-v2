"""Read-only health checks for saved automation state.

Diagnostics intentionally report error categories and checkpoint metadata only;
they never expose source text, article drafts, credentials, or exception messages.
"""

from pathlib import Path

from .progress_store import (
    DEFAULT_PATH,
    load_progress,
    verify_progress_content,
)
from .topic_manager import TOPICS_PATH, load_topics


def run_diagnostics(progress_path=DEFAULT_PATH, topics_path=TOPICS_PATH) -> dict:
    """Validate persisted state and return a secret-safe health summary."""
    errors = []
    progress = None
    topics = None

    try:
        progress = load_progress(
            Path(progress_path), include_content=False, recover_invalid_topics=True
        )
        verify_progress_content(progress, Path(progress_path))
    except Exception as error:
        progress = None
        errors.append({
            "code": "progress_store_unreadable",
            "error_type": type(error).__name__[:100],
        })

    try:
        topics = load_topics(Path(topics_path))
    except Exception as error:
        errors.append({
            "code": "topic_registry_unreadable",
            "error_type": type(error).__name__[:100],
        })

    progress_topics = progress["topics"] if progress is not None else {}
    registered_topics = topics["topics"] if topics is not None else {}

    status_counts = {
        "in_progress": 0,
        "completed": 0,
        "needs_review": 0,
        "failed": 0,
        "published": 0,
    }
    failures = []

    for topic_id, record in progress_topics.items():
        status = record["status"]
        if status in status_counts:
            status_counts[status] += 1

        checkpoint = record.get("checkpoint_data", {})
        failure = checkpoint.get("failure", {}) if isinstance(checkpoint, dict) else {}

        if status == "failed" or failure:
            item = {"topic_id": topic_id, "status": status}
            if isinstance(failure, dict):
                for field in ("stage", "error_type", "occurred_at"):
                    value = failure.get(field)
                    if isinstance(value, str):
                        item[field] = value[:100]
                attempts = failure.get("attempt_count")
                if (
                    isinstance(attempts, int)
                    and not isinstance(attempts, bool)
                    and attempts >= 0
                ):
                    item["attempt_count"] = attempts
            failures.append(item)

    quarantined_topics = (
        progress.get("invalid_topics", {}) if isinstance(progress, dict) else {}
    )
    warnings = []
    if quarantined_topics:
        warnings.append({
            "code": "individual_topic_records_quarantined",
            "topic_ids": sorted(quarantined_topics),
            "count": len(quarantined_topics),
        })

    return {
        "healthy": not errors,
        "errors": errors,
        "warnings": warnings,
        "quarantined_topic_ids": sorted(quarantined_topics),
        "progress_store_available": progress is not None,
        "topic_registry_available": topics is not None,
        "saved_topic_count": len(progress_topics),
        "registered_topic_count": len(registered_topics),
        "status_counts": status_counts,
        "failures": failures,
    }
