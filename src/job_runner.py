"""One-job-per-run orchestrator with explicit, fail-closed activation gates."""
import json
import os

from . import config
from .article_pipeline import create_article
from .progress_store import DEFAULT_PATH
from .research_pipeline import validate_topic_id
from .wordpress_publisher import create_wordpress_draft


MAX_JOB_JSON_BYTES = 20_000
MAX_APPROVED_DOMAINS = 10
REQUIRED_JOB_FIELDS = {
    "topic_id",
    "title",
    "research_prompt",
    "source_url",
    "approved_domains",
    "primary_keyword",
}
OPTIONAL_JOB_FIELDS = {"word_target"}


def _reject_json_constant(value):
    raise ValueError("Article job contains invalid JSON data.")


def validate_article_job(job):
    """Validate one bounded article job before any API call or network access."""
    if not isinstance(job, dict):
        raise ValueError("Article job must be a JSON object.")

    keys = set(job)
    if not REQUIRED_JOB_FIELDS.issubset(keys):
        raise ValueError("Article job is missing required fields.")
    if keys - REQUIRED_JOB_FIELDS - OPTIONAL_JOB_FIELDS:
        raise ValueError("Article job contains unsupported fields.")

    try:
        validate_topic_id(job["topic_id"])
    except (TypeError, ValueError) as error:
        raise ValueError("Article job topic ID is invalid.") from error

    text_limits = {
        "title": 300,
        "research_prompt": 5_000,
        "source_url": 2_048,
        "primary_keyword": 120,
    }
    for field, limit in text_limits.items():
        value = job.get(field)
        if (
            not isinstance(value, str)
            or not value.strip()
            or len(value) > limit
        ):
            raise ValueError(f"Article job {field} is invalid.")

    domains = job.get("approved_domains")
    if (
        not isinstance(domains, list)
        or not 1 <= len(domains) <= MAX_APPROVED_DOMAINS
        or not all(
            isinstance(domain, str)
            and domain.strip()
            and len(domain) <= 253
            for domain in domains
        )
    ):
        raise ValueError("Article job approved domains are invalid.")

    word_target = job.get("word_target", 1800)
    if (
        not isinstance(word_target, int)
        or isinstance(word_target, bool)
        or not 500 <= word_target <= 3_000
    ):
        raise ValueError("Article job word target must be between 500 and 3000.")

    return {
        "topic_id": job["topic_id"],
        "title": job["title"].strip(),
        "research_prompt": job["research_prompt"].strip(),
        "source_url": job["source_url"].strip(),
        "approved_domains": [domain.strip() for domain in domains],
        "primary_keyword": job["primary_keyword"].strip(),
        "word_target": word_target,
    }


def load_article_job(raw_job=None):
    """Load one JSON job from an explicit value or environment variable."""
    if raw_job is None:
        raw_job = os.getenv("ARTICLE_JOB_JSON", "")

    if not isinstance(raw_job, str):
        raise ValueError("ARTICLE_JOB_JSON is not configured.")
    if len(raw_job.encode("utf-8")) > MAX_JOB_JSON_BYTES:
        raise ValueError("ARTICLE_JOB_JSON exceeds the allowed size.")
    if not raw_job.strip():
        raise ValueError("ARTICLE_JOB_JSON is not configured.")

    try:
        job = json.loads(
            raw_job,
            parse_constant=_reject_json_constant,
        )
    except (json.JSONDecodeError, RecursionError, ValueError) as error:
        raise ValueError("ARTICLE_JOB_JSON is not valid JSON.") from error

    return validate_article_job(job)


def run_configured_job(raw_job=None, progress_path=DEFAULT_PATH, client=None):
    """Run at most one reviewed article job; never publicly publish a post."""
    if not config.AUTOMATION_ENABLED:
        raise PermissionError("Article automation is disabled.")

    if config.ALLOW_AUTOPUBLISH:
        raise PermissionError(
            "Public auto-publishing is not implemented and must remain disabled."
        )

    job = load_article_job(raw_job)
    article_result = create_article(
        **job,
        progress_path=progress_path,
    )

    if not isinstance(article_result, dict):
        raise RuntimeError("Article pipeline returned an invalid result.")

    if article_result.get("approved_for_review") is not True:
        return {
            "topic_id": job["topic_id"],
            "status": "review_failed",
            "draft_created": False,
            "published": False,
        }

    if not config.ALLOW_WORDPRESS_DRAFTS:
        return {
            "topic_id": job["topic_id"],
            "status": "review_passed",
            "draft_created": False,
            "published": False,
        }

    draft = create_wordpress_draft(
        job["topic_id"],
        article_result,
        progress_path=progress_path,
        client=client,
    )

    return {
        "topic_id": job["topic_id"],
        "status": "draft_created",
        "draft_created": True,
        "wordpress_post_id": draft["post_id"],
        "published": False,
    }
