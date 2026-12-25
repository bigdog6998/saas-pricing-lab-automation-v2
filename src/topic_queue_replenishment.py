"""Pure, bounded selection of validated idea-to-job promotions.

This module performs no discovery, network access, model calls, file writes, or
WordPress actions. Inputs must already be converted to full article jobs and
validated against current official-source policy.
"""
import re

from .job_runner import (
    MAX_QUEUE_JOBS,
    validate_article_job,
    validate_queue_topic_distinctness,
)
from .topic_manager import find_topic_overlaps


DEFAULT_QUEUE_TARGET = 120


def _keyword_key(value):
    return " ".join(re.findall(r"[a-z0-9]+", value.casefold()))


def replenish_queue(
    current_jobs,
    candidate_jobs,
    topics,
    progress,
    target_size=DEFAULT_QUEUE_TARGET,
):
    """Return a bounded queue proposal; never mutates inputs or persists state."""
    if not isinstance(current_jobs, list) or not isinstance(candidate_jobs, list):
        raise ValueError("Current and candidate article jobs must be lists.")
    if not isinstance(topics, dict) or not isinstance(topics.get("topics"), dict):
        raise ValueError("A validated topic registry is required.")
    if not isinstance(progress, dict) or not isinstance(progress.get("topics"), dict):
        raise ValueError("A validated progress record is required.")
    if (
        not isinstance(target_size, int)
        or isinstance(target_size, bool)
        or not 1 <= target_size <= MAX_QUEUE_JOBS
    ):
        raise ValueError("Queue target must be between 1 and the hard queue limit.")

    queue = [validate_article_job(job) for job in current_jobs]
    if len(queue) > MAX_QUEUE_JOBS:
        raise ValueError("Current article queue exceeds the hard queue limit.")
    ids = [job["topic_id"] for job in queue]
    if len(ids) != len(set(ids)):
        raise ValueError("Current article queue contains duplicate topic IDs.")
    if queue:
        validate_queue_topic_distinctness(queue)

    if len(queue) >= target_size:
        return {"jobs": queue, "added": [], "held": [], "target_reached": True}

    queued_ids = set(ids)
    queued_keywords = {_keyword_key(job["primary_keyword"]) for job in queue}
    queued_titles = {job["title"].casefold().strip() for job in queue}
    saved_topics = topics
    saved_progress = progress["topics"]
    added = []
    held = []

    for raw_job in candidate_jobs:
        if len(queue) >= target_size:
            break
        try:
            job = validate_article_job(raw_job)
        except (TypeError, ValueError) as error:
            held.append({"topic_id": None, "reason": f"invalid_job: {error}"})
            continue

        topic_id = job["topic_id"]
        if topic_id in queued_ids or topic_id in saved_progress:
            held.append({"topic_id": topic_id, "reason": "already_queued_or_has_progress"})
            continue
        if topic_id in saved_topics["topics"]:
            held.append({"topic_id": topic_id, "reason": "already_in_topic_registry"})
            continue
        if _keyword_key(job["primary_keyword"]) in queued_keywords:
            held.append({"topic_id": topic_id, "reason": "duplicate_primary_keyword"})
            continue
        if job["title"].casefold().strip() in queued_titles:
            held.append({"topic_id": topic_id, "reason": "duplicate_title"})
            continue
        overlaps = find_topic_overlaps(job["title"], saved_topics)
        if overlaps:
            held.append({
                "topic_id": topic_id,
                "reason": "topic_registry_overlap",
                "overlaps": overlaps,
            })
            continue

        try:
            validate_queue_topic_distinctness(queue + [job])
        except ValueError:
            held.append({"topic_id": topic_id, "reason": "active_queue_intent_overlap"})
            continue

        queue.append(job)
        added.append(topic_id)
        queued_ids.add(topic_id)
        queued_keywords.add(_keyword_key(job["primary_keyword"]))
        queued_titles.add(job["title"].casefold().strip())

    return {
        "jobs": queue,
        "added": added,
        "held": held,
        "target_reached": len(queue) >= target_size,
    }
