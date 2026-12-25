"""Prepare a review-only article queue proposal from audited validated ideas.

The script never writes config/article_jobs.json, topic registry, progress, or
WordPress. Its sole output is a review artifact under artifacts/.
"""
import json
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
OUTPUT_PATH = Path("artifacts/topic_queue_proposal.json")


def prepare_queue_proposal(
    catalog_path=CATALOG_PATH,
    audit_path=AUDIT_PATH,
    queue_path=QUEUE_PATH,
    topics_path=TOPICS_PATH,
    progress_path=PROGRESS_PATH,
    output_path=OUTPUT_PATH,
    target_size=DEFAULT_QUEUE_TARGET,
):
    catalog = load_catalog(catalog_path)
    audit_log = load_audit_log(audit_path)
    current_jobs = load_article_jobs(Path(queue_path).read_text(encoding="utf-8"))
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
    added_ids = set(proposal["added"])
    added_jobs = [
        job for job in proposal["jobs"]
        if job["topic_id"] in added_ids
    ]
    result = {
        "current_queue_count": len(current_jobs),
        "queue_target": target_size,
        "validated_ideas_considered": len(candidates) + len(source_holds),
        "candidate_jobs_built": len(candidates),
        "proposed_additions": len(added_jobs),
        "proposed_topic_ids": [job["topic_id"] for job in added_jobs],
        "proposed_jobs": added_jobs,
        "source_or_schema_holds": source_holds,
        "duplicate_or_queue_holds": proposal["held"],
        "proposed_queue_count": len(proposal["jobs"]),
        "target_reached": proposal["target_reached"],
        "article_queue_written": False,
        "catalogue_statuses_changed": False,
        "article_jobs_executed": 0,
        "paid_model_calls": 0,
        "wordpress_actions": 0,
        "publishing_actions": 0,
    }

    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return result


def main():
    result = prepare_queue_proposal()
    print(json.dumps({
        key: value for key, value in result.items()
        if key != "proposed_jobs"
    }, indent=2))
    print(f"Review artifact: {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
