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

from src.job_runner import _job_inputs_match, load_article_jobs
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


def _is_verified_wordpress_draft(topic_id, saved):
    if not isinstance(saved, dict):
        return False
    checkpoint = saved.get("checkpoint_data", {})
    draft = checkpoint.get("wordpress_draft") if isinstance(checkpoint, dict) else None
    return (
        isinstance(draft, dict)
        and isinstance(draft.get("post_id"), int)
        and not isinstance(draft.get("post_id"), bool)
        and draft.get("post_id") > 0
        and draft.get("slug") == "spl-" + topic_id
        and draft.get("status") == "draft"
        and checkpoint.get("wordpress_draft_uncertain") is None
    )


def _retain_unfinished_jobs(current_jobs, progress, allow_wordpress_drafts):
    """Remove terminal jobs from the bounded queue; progress remains authoritative."""
    saved_topics = progress.get("topics", {})
    retained = []
    removed = []
    for job in current_jobs:
        saved = saved_topics.get(job["topic_id"])
        status = saved.get("status") if isinstance(saved, dict) else None
        terminal = status == "published"
        if status == "completed":
            checkpoint = saved.get("checkpoint_data", {})
            inputs_match = (
                isinstance(checkpoint, dict)
                and _job_inputs_match(job, checkpoint)
            )
            terminal = inputs_match and (
                not allow_wordpress_drafts
                or _is_verified_wordpress_draft(job["topic_id"], saved)
            )
        elif status == "needs_review":
            checkpoint = saved.get("checkpoint_data", {})
            terminal = (
                isinstance(checkpoint, dict)
                and _job_inputs_match(job, checkpoint)
            )
        if terminal:
            removed.append(job["topic_id"])
        else:
            retained.append(job)
    return retained, removed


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
    allow_wordpress_drafts=None,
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
    drafts_enabled = (
        os.environ.get("ALLOW_WORDPRESS_DRAFTS", "false").strip().lower() == "true"
        if allow_wordpress_drafts is None else bool(allow_wordpress_drafts)
    )
    unfinished_jobs, retired_topic_ids = _retain_unfinished_jobs(
        current_jobs, progress, drafts_enabled
    )
    candidates, source_holds = build_validated_article_jobs(catalog, audit_log)
    catalog_idea_ids = {
        idea.get("idea_id")
        for idea in catalog.get("ideas", [])
        if isinstance(idea, dict) and isinstance(idea.get("idea_id"), str)
    }
    candidate_topic_ids = {
        job.get("topic_id") for job in candidates if isinstance(job, dict)
    }
    pruned_unvalidated_topic_ids = sorted({
        job["topic_id"]
        for job in unfinished_jobs
        if job.get("topic_id") in catalog_idea_ids
        and job.get("topic_id") not in candidate_topic_ids
        and job.get("topic_id") not in progress.get("topics", {})
    })
    eligible_unfinished_jobs = [
        job for job in unfinished_jobs
        if job.get("topic_id") not in set(pruned_unvalidated_topic_ids)
    ]
    proposal = replenish_queue(
        current_jobs=eligible_unfinished_jobs,
        candidate_jobs=candidates,
        topics=topics,
        progress=progress,
        target_size=target_size,
    )

    # Never replace a valid non-empty queue with []: load_article_jobs rejects
    # empty queues. If no verified replacement exists yet, retain the existing
    # completed entries until a later replenishment pass can swap them out.
    if proposal["jobs"]:
        final_jobs = proposal["jobs"]
    elif eligible_unfinished_jobs:
        final_jobs = eligible_unfinished_jobs
    else:
        # Never write an empty queue. If every catalogue-backed job is
        # ineligible and no verified replacement exists, preserve the current
        # file and make the blocked prune explicit in the report.
        final_jobs = current_jobs
    empty_queue_prune_blocked = not bool(proposal["jobs"]) and not bool(eligible_unfinished_jobs)
    changed = final_jobs != current_jobs
    applied = bool(apply and enabled == "true" and changed)
    if applied:
        _atomic_write_json(queue_file, final_jobs)

    result = {
        "current_queue_count": len(current_jobs),
        "unfinished_queue_count": len(eligible_unfinished_jobs),
        "pre_prune_unfinished_queue_count": len(unfinished_jobs),
        "proposed_retired_topic_ids": retired_topic_ids,
        "proposed_unvalidated_topic_ids_pruned": pruned_unvalidated_topic_ids,
        "unvalidated_topic_prune_count": len(pruned_unvalidated_topic_ids),
        "empty_queue_prune_blocked": empty_queue_prune_blocked,
        "target_size": target_size,
        "validated_ideas_considered": len(candidates) + len(source_holds),
        "candidate_jobs_built": len(candidates),
        "proposed_additions": len(proposal["added"]),
        "proposed_topic_ids": list(proposal["added"]),
        "held": proposal["held"],
        "source_or_schema_holds": source_holds,
        "proposed_queue_count": len(final_jobs),
        "empty_queue_write_blocked": empty_queue_prune_blocked,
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
