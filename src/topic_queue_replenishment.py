"""Pure selection of validated idea-to-job promotions.

This module performs no discovery, network access, model calls, file writes, or
WordPress actions. Inputs must already be converted to full article jobs and
validated against current official-source policy.
"""
import re

from .job_runner import (
    validate_article_job,
    validate_queue_topic_distinctness,
)
from .topic_manager import find_topic_overlaps


DEFAULT_QUEUE_TARGET = 1000

GENERIC_KEYWORD_TERMS = {
    "a", "an", "and", "best", "compare", "comparison", "explained",
    "for", "from", "guide", "how", "of", "on", "or", "plan", "plans",
    "price", "prices", "pricing", "review", "reviews", "the", "to",
    "what", "with",
}


def _intent_terms(value):
    return {
        term for term in re.findall(r"[a-z0-9]+", value.casefold())
        if term not in GENERIC_KEYWORD_TERMS
    }


def _has_active_queue_intent_overlap(job, queued_topics, queued_jobs_by_id):
    """Check one candidate against the current queue without rescanning all pairs."""
    title_overlaps = find_topic_overlaps(job["title"], queued_topics)
    candidate_keyword = job["primary_keyword"]
    candidate_terms = _intent_terms(candidate_keyword)
    comparison_markers = {"vs", "versus", "comparison", "compare"}
    candidate_is_comparison = bool(
        comparison_markers & set(re.findall(r"[a-z0-9]+", job["title"].casefold()))
    )
    for saved_id in title_overlaps:
        saved_job = queued_jobs_by_id[saved_id]
        saved_keyword = saved_job["primary_keyword"]
        same_keyword = _keyword_key(candidate_keyword) == _keyword_key(saved_keyword)
        shared_intent_terms = candidate_terms & _intent_terms(saved_keyword)
        saved_is_comparison = bool(
            comparison_markers & set(re.findall(r"[a-z0-9]+", saved_job["title"].casefold()))
        )
        different_intent_shape = candidate_is_comparison != saved_is_comparison
        if same_keyword or (
            not different_intent_shape and len(shared_intent_terms) >= 2
        ):
            return True
    return False




def _keyword_key(value):
    return " ".join(re.findall(r"[a-z0-9]+", value.casefold()))


def replenish_queue(
    current_jobs,
    candidate_jobs,
    topics,
    progress,
    target_size=DEFAULT_QUEUE_TARGET,
):
    """Return a queue proposal; never mutates inputs or persists state."""
    if not isinstance(current_jobs, list) or not isinstance(candidate_jobs, list):
        raise ValueError("Current and candidate article jobs must be lists.")
    if not isinstance(topics, dict) or not isinstance(topics.get("topics"), dict):
        raise ValueError("A validated topic registry is required.")
    if not isinstance(progress, dict) or not isinstance(progress.get("topics"), dict):
        raise ValueError("A validated progress record is required.")
    if (
        not isinstance(target_size, int)
        or isinstance(target_size, bool)
        or target_size < 1
    ):
        raise ValueError("Queue target must be a positive integer.")

    queue = [validate_article_job(job) for job in current_jobs]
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
    queued_topics = {
        "version": 1,
        "topics": {
            job["topic_id"]: {"title": job["title"], "status": "new"}
            for job in queue
        },
    }
    queued_jobs_by_id = {job["topic_id"]: job for job in queue}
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

        if _has_active_queue_intent_overlap(job, queued_topics, queued_jobs_by_id):
            held.append({"topic_id": topic_id, "reason": "active_queue_intent_overlap"})
            continue

        queue.append(job)
        added.append(topic_id)
        queued_ids.add(topic_id)
        queued_keywords.add(_keyword_key(job["primary_keyword"]))
        queued_titles.add(job["title"].casefold().strip())
        queued_topics["topics"][topic_id] = {
            "title": job["title"], "status": "new"
        }
        queued_jobs_by_id[topic_id] = job

    if queue:
        validate_queue_topic_distinctness(queue)
    return {
        "jobs": queue,
        "added": added,
        "held": held,
        "target_reached": len(queue) >= target_size,
    }
