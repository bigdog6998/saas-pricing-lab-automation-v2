"""One-job-per-run orchestrator with explicit, fail-closed activation gates."""
import copy
import json
import re
import os
from datetime import datetime, timezone
from pathlib import Path

from . import config
from .article_pipeline import create_article
from .progress_store import (
    DEFAULT_PATH,
    get_topic_progress,
    load_progress,
    save_progress,
)
from .ai_controls import EmergencyStopError, GeminiBudgetExceeded
from .gemini_retry import (
    GeminiAuthenticationError,
    GeminiConfigurationError,
    GeminiRunUnavailableError,
)
from .run_deadline import ArticleDeadlineExceeded, article_deadline
from .official_sources import normalize_approved_domains, validate_source_url
from .research_pipeline import InsufficientResearchEvidenceError, validate_topic_id
from .wordpress_inventory import WordPressInventoryError
from .wordpress_publisher import create_wordpress_draft
from .wordpress_live_publisher import create_wordpress_published_post
from .topic_discovery import discover_comparison_jobs
from .topic_manager import find_topic_overlaps
from .approved_sources import expand_approved_domains, SOURCE_ROLE_VERSION
from .source_discovery import DISCOVERY_POLICY_VERSION
from .pipeline_contract import DEFAULT_WORD_TARGET, validate_word_target, build_pipeline_contract


MAX_JOB_JSON_BYTES = 20_000
MAX_QUEUE_JSON_BYTES = 2_000_000
DEFAULT_JOB_QUEUE_PATH = (
    Path(__file__).resolve().parent.parent / "config" / "article_jobs.json"
)
MAX_APPROVED_DOMAINS = 10
MAX_ARTICLE_PROCESSING_SECONDS = 30 * 60
MAX_TOPIC_ATTEMPTS = 3
GLOBAL_PROGRESS_ERROR_PREFIXES = (
    "Saved progress could not be read.",
    "Saved progress file exceeds",
    "Saved progress content directory is unavailable.",
    "Saved progress has an invalid format.",
    "Saved progress contains an invalid topic record.",
    "Saved progress quarantine",
    "Progress path must not",
    "Progress content path must not",
    "Progress content directory must not",
    "Progress lock path must not",
    "This topic has a quarantined progress record",
    "A WordPress site URL is required.",
    "WordPress inventory URL",
    "WordPress inventory timeout",
)
REQUIRED_JOB_FIELDS = {
    "topic_id",
    "title",
    "research_prompt",
    "source_url",
    "approved_domains",
    "primary_keyword",
}
OPTIONAL_JOB_FIELDS = {"word_target", "additional_source_urls", "vendor_domains"}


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

    word_target = job.get("word_target", DEFAULT_WORD_TARGET)
    validate_word_target(word_target)

    vendor_domains = job.get("vendor_domains", [])
    if (
        not isinstance(vendor_domains, list)
        or len(vendor_domains) > MAX_APPROVED_DOMAINS
        or not all(
            isinstance(domain, str)
            and domain.strip()
            and len(domain) <= 253
            for domain in vendor_domains
        )
    ):
        raise ValueError("Article job vendor domains are invalid.")

    additional_source_urls = job.get("additional_source_urls", [])
    if (
        not isinstance(additional_source_urls, list)
        or len(additional_source_urls) > 9
        or any(
            not isinstance(url, str)
            or not url.strip()
            or len(url) > 2048
            for url in additional_source_urls
        )
        or len(set(additional_source_urls)) != len(additional_source_urls)
        or job["source_url"] in additional_source_urls
    ):
        raise ValueError("Article job additional source URLs are invalid.")

    try:
        approved = normalize_approved_domains(domains)
        normalized_vendor_domains = (
            normalize_approved_domains(vendor_domains)
            if vendor_domains else set()
        )
    except (TypeError, ValueError) as error:
        raise ValueError("Article job contains invalid source domains.") from error
    if not normalized_vendor_domains.issubset(approved):
        raise ValueError("Vendor domains must also be approved source domains.")
    try:
        for source_url in [job["source_url"]] + additional_source_urls:
            validate_source_url(source_url, approved)
    except (TypeError, ValueError) as error:
        raise ValueError("Article job contains an unapproved official source URL.") from error

    return {
        "topic_id": job["topic_id"],
        "title": job["title"].strip(),
        "research_prompt": job["research_prompt"].strip(),
        "source_url": job["source_url"].strip(),
        "approved_domains": [domain.strip() for domain in domains],
        "vendor_domains": sorted(normalized_vendor_domains),
        "additional_source_urls": additional_source_urls,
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



def load_article_jobs(raw_jobs=None):
    """Load a queue of distinct article jobs."""
    if raw_jobs is None:
        raw_jobs = os.getenv("ARTICLE_JOBS_JSON") or os.getenv(
            "ARTICLE_JOB_JSON", ""
        )

    if not isinstance(raw_jobs, str):
        raise ValueError("ARTICLE_JOBS_JSON is not configured.")
    if not raw_jobs.strip():
        try:
            with DEFAULT_JOB_QUEUE_PATH.open("rb") as queue_file:
                raw_queue = queue_file.read(MAX_QUEUE_JSON_BYTES + 1)
        except OSError as error:
            raise ValueError("The default article queue is unavailable.") from error
        if len(raw_queue) > MAX_QUEUE_JSON_BYTES:
            raise ValueError("The default article queue exceeds the allowed size.")
        try:
            raw_jobs = raw_queue.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError("The default article queue is not valid UTF-8.") from error

    if len(raw_jobs.encode("utf-8")) > MAX_QUEUE_JSON_BYTES:
        raise ValueError("ARTICLE_JOBS_JSON exceeds the allowed size.")
    if not raw_jobs.strip():
        raise ValueError("ARTICLE_JOBS_JSON is not configured.")

    try:
        parsed = json.loads(
            raw_jobs,
            parse_constant=_reject_json_constant,
        )
    except (json.JSONDecodeError, RecursionError, ValueError) as error:
        raise ValueError("ARTICLE_JOBS_JSON is not valid JSON.") from error

    if isinstance(parsed, dict):
        parsed = [parsed]
    if not isinstance(parsed, list) or not parsed:
        raise ValueError("Article job queue must contain at least one job.")

    jobs = [validate_article_job(item) for item in parsed]
    topic_ids = [job["topic_id"] for job in jobs]
    if len(topic_ids) != len(set(topic_ids)):
        raise ValueError("Article job queue contains duplicate topic IDs.")
    return jobs



def validate_queue_topic_distinctness(jobs):
    """Hold likely same-intent queued topics before research or model calls."""
    if not isinstance(jobs, list) or not jobs:
        raise ValueError("Article queue must be a non-empty list.")

    topics = {
        "version": 1,
        "topics": {
            job["topic_id"]: {
                "title": job["title"],
                "status": "new",
            }
            for job in jobs
        },
    }
    jobs_by_id = {job["topic_id"]: job for job in jobs}
    generic_keyword_terms = {
        "a", "an", "and", "best", "compare", "comparison", "explained",
        "for", "from", "guide", "how", "of", "on", "or", "plan", "plans",
        "price", "prices", "pricing", "review", "reviews", "the", "to",
        "what", "with",
    }

    def intent_terms(value):
        return {
            term for term in re.findall(r"[a-z0-9]+", value.casefold())
            if term not in generic_keyword_terms
        }

    conflicts = []
    for job in jobs:
        title_overlaps = find_topic_overlaps(
            job["title"],
            topics,
            exclude_topic_id=job["topic_id"],
        )
        candidate_keyword = job["primary_keyword"]
        candidate_terms = intent_terms(candidate_keyword)
        for saved_id in title_overlaps:
            saved_job = jobs_by_id[saved_id]
            saved_keyword = saved_job["primary_keyword"]
            same_keyword = (
                " ".join(re.findall(r"[a-z0-9]+", candidate_keyword.casefold()))
                == " ".join(re.findall(r"[a-z0-9]+", saved_keyword.casefold()))
            )
            shared_intent_terms = candidate_terms & intent_terms(saved_keyword)
            # A comparison query and a standalone vendor-pricing query serve
            # different buyer intents. Shared vendor/product words alone must
            # not block the entire queue (for example, "A vs B pricing" versus
            # "B pricing"). Exact duplicate keywords are still rejected.
            comparison_markers = {"vs", "versus", "comparison", "compare"}
            candidate_is_comparison = bool(
                comparison_markers
                & set(re.findall(r"[a-z0-9]+", job["title"].casefold()))
            )
            saved_is_comparison = bool(
                comparison_markers
                & set(re.findall(r"[a-z0-9]+", saved_job["title"].casefold()))
            )
            different_intent_shape = (
                candidate_is_comparison != saved_is_comparison
            )
            # Title-only overlap is insufficient. For matching query shapes,
            # require an exact primary keyword or at least two meaningful
            # subject terms; a comparison-vs-standalone pair is distinct.
            if same_keyword or (
                not different_intent_shape and len(shared_intent_terms) >= 2
            ):
                conflicts.append(f"{job['topic_id']} overlaps {saved_id}")

    if conflicts:
        raise ValueError(
            "Article queue contains likely same-intent topic overlaps requiring editorial review: "
            + "; ".join(sorted(set(conflicts)))
        )

    return True


def _job_inputs_match(job, checkpoint):
    """Return whether saved work belongs to the exact current queue settings."""
    saved = checkpoint.get("pipeline_inputs")
    if not isinstance(saved, dict):
        return False
    try:
        domains = sorted(expand_approved_domains(job["approved_domains"]))
    except (TypeError, ValueError):
        return False
    contract = build_pipeline_contract(
        job["title"], job["research_prompt"], job["word_target"]
    )
    expected = {
        "title": job["title"],
        "research_prompt": job["research_prompt"],
        "source_url": job["source_url"],
        "additional_source_urls": job.get("additional_source_urls", []),
        "approved_domains": domains,
        "vendor_domains": sorted(
            normalize_approved_domains(job.get("vendor_domains", []))
            if job.get("vendor_domains", []) else set()
        ),
        "source_role_version": SOURCE_ROLE_VERSION,
        "discovery_policy_version": DISCOVERY_POLICY_VERSION,
        "primary_keyword": job["primary_keyword"],
        "word_target": job["word_target"],
        "pipeline_contract_id": contract["contract_id"],
        "research_policy_id": contract["research_policy_id"],
        "editorial_policy_id": contract["editorial_policy_id"],
    }
    return all(
        saved.get(
            key,
            [] if key == "additional_source_urls" else None,
        ) == value
        for key, value in expected.items()
    )


def _record_article_failure(topic_id, job, reason, error, progress_path, started_at):
    """Persist one failed topic attempt without overwriting a newer pipeline marker."""
    record = get_topic_progress(topic_id, progress_path)
    if isinstance(record, dict) and record.get("status") == "published":
        raise RuntimeError("A published topic cannot be marked as a failed article.")

    checkpoint = (
        copy.deepcopy(record.get("checkpoint_data", {}))
        if isinstance(record, dict) else {}
    )
    if not isinstance(checkpoint, dict):
        raise ValueError("The selected article checkpoint cannot be safely updated.")

    previous_failure = checkpoint.get("failure", {})
    previous_time = (
        previous_failure.get("occurred_at")
        if isinstance(previous_failure, dict) else None
    )
    if isinstance(previous_time, str):
        try:
            parsed_time = datetime.fromisoformat(previous_time.replace("Z", "+00:00"))
            if parsed_time.tzinfo is not None and parsed_time >= started_at:
                # The article pipeline already persisted this exact attempt.
                return
        except ValueError:
            pass

    contract = build_pipeline_contract(
        job["title"], job["research_prompt"], job["word_target"]
    )
    pipeline_inputs = {
        "title": job["title"],
        "research_prompt": job["research_prompt"],
        "source_url": job["source_url"],
        "additional_source_urls": job.get("additional_source_urls", []),
        "approved_domains": sorted(expand_approved_domains(job["approved_domains"])),
        "vendor_domains": sorted(
            normalize_approved_domains(job.get("vendor_domains", []))
            if job.get("vendor_domains", []) else set()
        ),
        "source_role_version": SOURCE_ROLE_VERSION,
        "discovery_policy_version": DISCOVERY_POLICY_VERSION,
        "primary_keyword": job["primary_keyword"],
        "word_target": job["word_target"],
        "pipeline_contract_id": contract["contract_id"],
        "research_policy_id": contract["research_policy_id"],
        "editorial_policy_id": contract["editorial_policy_id"],
    }
    same_inputs = checkpoint.get("pipeline_inputs") == pipeline_inputs
    previous_attempts = (
        previous_failure.get("attempt_count", 0)
        if same_inputs and isinstance(previous_failure, dict) else 0
    )
    if (
        not isinstance(previous_attempts, int)
        or isinstance(previous_attempts, bool)
        or previous_attempts < 0
    ):
        previous_attempts = 0
    checkpoint["pipeline_inputs"] = pipeline_inputs
    checkpoint["failure"] = {
        "stage": "job_runner",
        "error_type": type(error).__name__[:100],
        "reason": str(reason)[:120],
        "occurred_at": datetime.now(timezone.utc).isoformat(),
        "attempt_count": previous_attempts + 1,
    }
    completed_steps = (
        record.get("completed_steps", [])
        if isinstance(record, dict) else []
    )
    save_progress(
        topic_id,
        completed_steps,
        status="failed",
        path=progress_path,
        checkpoint_data=checkpoint,
        replace_checkpoint=True,
    )


def run_configured_job(raw_job=None, progress_path=DEFAULT_PATH, client=None, include_article_result=False, skip_topic_ids=None, persist_article_failures=False, article_timeout_seconds=None):
    """Run one queued article; live publishing requires both explicit production gates."""
    if not config.AUTOMATION_ENABLED:
        raise PermissionError("Article automation is disabled.")

    if not isinstance(include_article_result, bool):
        raise ValueError("Article result handoff flag must be a boolean.")
    if not isinstance(persist_article_failures, bool):
        raise ValueError("Article failure persistence flag must be a boolean.")
    if article_timeout_seconds is None:
        article_timeout_seconds = MAX_ARTICLE_PROCESSING_SECONDS
    if (
        not isinstance(article_timeout_seconds, (int, float))
        or isinstance(article_timeout_seconds, bool)
        or article_timeout_seconds <= 0
    ):
        raise ValueError("Article timeout must be a positive number of seconds.")
    if include_article_result and (config.ALLOW_WORDPRESS_DRAFTS or config.ALLOW_AUTOPUBLISH):
        raise PermissionError("Article result handoff requires WordPress draft and publishing gates to remain disabled.")

    if config.ALLOW_AUTOPUBLISH and not config.ALLOW_PRODUCTION_PUBLISHING:
        raise PermissionError(
            "Public auto-publishing requires the separate production publishing gate."
        )
    if config.ALLOW_PRODUCTION_PUBLISHING and not config.ALLOW_AUTOPUBLISH:
        raise PermissionError(
            "The production publishing gate cannot be enabled without ALLOW_AUTOPUBLISH."
        )
    if config.ALLOW_AUTOUPDATE or config.ALLOW_OUTREACH:
        raise PermissionError(
            "Automatic updates and outreach are not implemented and must remain disabled."
        )

    jobs = load_article_jobs(raw_job)
    progress = load_progress(
        progress_path, include_content=False, recover_invalid_topics=True
    )
    if raw_job is None and not (
        os.getenv("ARTICLE_JOBS_JSON") or os.getenv("ARTICLE_JOB_JSON")
    ):
        jobs.extend(discover_comparison_jobs(jobs))

    # Generated comparison jobs must pass the same complete schema and
    # source-policy validation as manually configured jobs.
    jobs = [validate_article_job(job) for job in jobs]
    topic_ids = [job["topic_id"] for job in jobs]
    if len(topic_ids) != len(set(topic_ids)):
        raise ValueError("Article job queue contains duplicate topic IDs.")

    # Validate the complete configured/generated queue, not only topics that
    # happen to have been registered by earlier runs. This gate is local and
    # runs before any research, network access, or Gemini reservation.
    validate_queue_topic_distinctness(jobs)

    skipped_for_this_run = set(skip_topic_ids or ())
    selected_job = None
    exhausted_topics = []
    manual_review_topics = []
    quarantined_topics = []
    for job in jobs:
        if job["topic_id"] in skipped_for_this_run:
            continue
        if job["topic_id"] in progress.get("invalid_topics", {}):
            quarantined_topics.append(job["topic_id"])
            continue
        saved = progress["topics"].get(job["topic_id"])
        if not isinstance(saved, dict):
            selected_job = job
            break

        status = saved.get("status")
        checkpoint = saved.get("checkpoint_data", {})
        if not isinstance(checkpoint, dict):
            raise ValueError("Saved article checkpoint has an invalid format.")
        inputs_match = _job_inputs_match(job, checkpoint)

        if status == "published":
            continue
        if status == "needs_review" and inputs_match:
            manual_review_topics.append(job["topic_id"])
            continue
        if status == "failed" and inputs_match:
            failure = checkpoint.get("failure", {})
            attempts = (
                failure.get("attempt_count")
                if isinstance(failure, dict) else None
            )
            # A failed record without a trustworthy positive attempt count
            # cannot safely be treated as a fresh job. Hold it for review.
            if (
                not isinstance(attempts, int)
                or isinstance(attempts, bool)
                or attempts < 1
                or attempts >= MAX_TOPIC_ATTEMPTS
            ):
                exhausted_topics.append(job["topic_id"])
                continue
        if status == "completed" and inputs_match:
            if not config.ALLOW_WORDPRESS_DRAFTS:
                continue
            saved_draft = checkpoint.get("wordpress_draft")
            has_verified_draft = (
                isinstance(saved_draft, dict)
                and isinstance(saved_draft.get("post_id"), int)
                and not isinstance(saved_draft.get("post_id"), bool)
                and saved_draft.get("post_id") > 0
                and saved_draft.get("slug") == "spl-" + job["topic_id"]
                and saved_draft.get("status") == "draft"
            )
            if (
                has_verified_draft
                and checkpoint.get("wordpress_draft_uncertain") is None
            ):
                continue

        selected_job = job
        break

    if selected_job is None:
        held_topics = exhausted_topics + manual_review_topics + quarantined_topics
        return {
            "topic_id": None,
            "status": "queue_needs_review" if held_topics else "queue_empty",
            "exhausted_topics": exhausted_topics,
            "manual_review_topics": manual_review_topics,
            "quarantined_topics": quarantined_topics,
            "draft_created": False,
            "published": False,
        }

    article_started_at = datetime.now(timezone.utc)
    try:
        with article_deadline(article_timeout_seconds):
            article_result = create_article(
                **selected_job,
                progress_path=progress_path,
            )
    except (
        EmergencyStopError,
        GeminiBudgetExceeded,
        GeminiAuthenticationError,
        GeminiConfigurationError,
        GeminiRunUnavailableError,
        WordPressInventoryError,
        PermissionError,
    ):
        # These indicate a run-wide safety, billing, authentication, or service
        # failure. Do not disguise them as a bad topic and continue spending.
        raise
    except ArticleDeadlineExceeded as error:
        if persist_article_failures:
            _record_article_failure(
                selected_job["topic_id"], selected_job, "article_processing_timeout",
                error, progress_path, article_started_at,
            )
        return {
            "topic_id": selected_job["topic_id"],
            "status": "article_failed",
            "failure_reason": "article_processing_timeout",
            "draft_created": False,
            "published": False,
        }
    except InsufficientResearchEvidenceError as error:
        # Insufficient source evidence is an isolated topic failure. Preserve
        # the evidence gate and let the scheduler try another validated idea.
        if persist_article_failures:
            _record_article_failure(
                selected_job["topic_id"], selected_job, "insufficient_research_evidence",
                error, progress_path, article_started_at,
            )
        return {
            "topic_id": selected_job["topic_id"],
            "status": "article_failed",
            "failure_reason": "insufficient_research_evidence",
            "draft_created": False,
            "published": False,
        }
    except ValueError as error:
        if str(error).startswith(GLOBAL_PROGRESS_ERROR_PREFIXES):
            raise
        if str(error) == "Article content record exceeds the allowed size.":
            reason = "article_checkpoint_too_large"
        else:
            # The selected topic itself may contain invalid or unusable inputs.
            reason = "article_processing_value_error"
        if persist_article_failures:
            _record_article_failure(
                selected_job["topic_id"], selected_job, reason,
                error, progress_path, article_started_at,
            )
        return {
            "topic_id": selected_job["topic_id"],
            "status": "article_failed",
            "failure_reason": reason,
            "draft_created": False,
            "published": False,
        }
    except Exception as error:
        # Any exception raised while processing this selected article is
        # isolated to that topic. The scheduler records the failure and tries
        # the next unused idea; research and quality gates are not relaxed.
        if persist_article_failures:
            _record_article_failure(
                selected_job["topic_id"], selected_job, "article_processing_error",
                error, progress_path, article_started_at,
            )
        return {
            "topic_id": selected_job["topic_id"],
            "status": "article_failed",
            "failure_reason": "article_processing_error",
            "failure_type": type(error).__name__,
            "draft_created": False,
            "published": False,
        }

    if not isinstance(article_result, dict):
        if persist_article_failures:
            _record_article_failure(
                selected_job["topic_id"], selected_job, "invalid_article_pipeline_result",
                TypeError("Article pipeline returned a non-object result."),
                progress_path, article_started_at,
            )
        return {
            "topic_id": selected_job["topic_id"],
            "status": "article_failed",
            "failure_reason": "invalid_article_pipeline_result",
            "draft_created": False,
            "published": False,
        }

    if article_result.get("approved_for_review") is not True:
        return {
            "topic_id": selected_job["topic_id"],
            "status": "review_failed",
            "draft_created": False,
            "published": False,
        }

    if config.ALLOW_AUTOPUBLISH:
        published = create_wordpress_published_post(
            selected_job["topic_id"],
            article_result,
            progress_path=progress_path,
        )
        return {
            "topic_id": selected_job["topic_id"],
            "status": "published",
            "draft_created": False,
            "published": True,
            "wordpress_post_id": published["post_id"],
        }

    if not config.ALLOW_WORDPRESS_DRAFTS:
        result = {
            "topic_id": selected_job["topic_id"],
            "status": "review_passed",
            "draft_created": False,
            "published": False,
        }
        if include_article_result:
            result["article_result"] = article_result
        return result

    draft = create_wordpress_draft(
        selected_job["topic_id"],
        article_result,
        progress_path=progress_path,
        client=client,
    )

    return {
        "topic_id": selected_job["topic_id"],
        "status": "draft_created",
        "draft_created": True,
        "wordpress_post_id": draft["post_id"],
        "published": False,
    }
