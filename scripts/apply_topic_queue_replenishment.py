"""Apply a validated topic-queue proposal only behind an explicit opt-in gate.

The default mode is dry-run. Applying requires both --apply and the exact
TOPIC_QUEUE_AUTO_REPLENISH_ENABLED=true environment flag. Only audited,
currently validated ideas can become jobs.
"""
import argparse
import json
import os
import tempfile
from pathlib import Path

from src.job_runner import load_article_jobs
from src.progress_store import load_progress
from src.topic_idea_audit import load_audit_log
from src.topic_idea_catalog import load_catalog
from src.topic_idea_job_builder import build_validated_article_jobs
from src.topic_manager import load_topics
from src.topic_queue_replenishment import DEFAULT_QUEUE_TARGET, replenish_queue


CATALOG_PATH = Path("data/topic_ideas.json")
AUDIT_PATH = Path("data/topic_idea_audit.json")
QUEUE_PATH = Path("config/article_jobs.json")
TOPICS_PATH = Path("data/topics.json")
PROGRESS_PATH = Path("data/progress.json")
REPORT_PATH = Path("artifacts/topic_queue_replenishment.json")


def _atomic_write_json(path, value):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink():
        raise ValueError(f"{target} must not be a symbolic link.")
    encoded = (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    descriptor, temporary = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent)
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def replenish_article_queue(
    catalog_path=CATALOG_PATH,
    audit_path=AUDIT_PATH,
    queue_path=QUEUE_PATH,
    topics_path=TOPICS_PATH,
    progress_path=PROGRESS_PATH,
    report_path=REPORT_PATH,
    target_size=DEFAULT_QUEUE_TARGET,
    apply=False,
    enabled_value=None,
):
    """Build a proposal; persist the active queue only with both opt-ins."""
    enabled = (
        os.environ.get("TOPIC_QUEUE_AUTO_REPLENISH_ENABLED", "")
        if enabled_value is None else enabled_value
    )
    if apply and enabled != "true":
        raise PermissionError(
            "Queue application requires TOPIC_QUEUE_AUTO_REPLENISH_ENABLED=true."
        )

    catalog = load_catalog(catalog_path)
    audit_log = load_audit_log(audit_path)
    queue_file = Path(queue_path)
    current_jobs = load_article_jobs(queue_file.read_text(encoding="utf-8"))
    topics = load_topics(topics_path)
    progress = load_progress(progress_path, include_content=False)
    candidates, source_holds = build_validated_article_jobs(catalog, audit_log)
    proposal = replenish_queue(
        current_jobs=current_jobs,
        candidate_jobs=candidates,
        topics=topics,
        progress=progress,
        target_size=target_size,
    )

    changed = proposal["jobs"] != current_jobs
    applied = bool(apply and enabled == "true" and changed)
    if applied:
        _atomic_write_json(queue_file, proposal["jobs"])

    result = {
        "current_queue_count": len(current_jobs),
        "target_size": target_size,
        "validated_ideas_considered": len(candidates) + len(source_holds),
        "candidate_jobs_built": len(candidates),
        "proposed_additions": len(proposal["added"]),
        "proposed_topic_ids": list(proposal["added"]),
        "held": proposal["held"],
        "source_or_schema_holds": source_holds,
        "proposed_queue_count": len(proposal["jobs"]),
        "target_reached": proposal["target_reached"],
        "apply_requested": bool(apply),
        "apply_gate_enabled": enabled == "true",
        "active_queue_written": applied,
        "article_jobs_executed": 0,
        "paid_model_calls": 0,
        "wordpress_actions": 0,
        "publishing_actions": 0,
    }
    _atomic_write_json(report_path, result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply", action="store_true",
        help="Write the active queue; also requires TOPIC_QUEUE_AUTO_REPLENISH_ENABLED=true.",
    )
    args = parser.parse_args()
    result = replenish_article_queue(apply=args.apply)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
