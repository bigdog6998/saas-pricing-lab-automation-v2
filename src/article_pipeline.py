
import copy
import hashlib
import os
import re

from datetime import datetime, timezone
from urllib.parse import urlparse

from . import config
from .research_pipeline import (
    research_official_source,
    validate_topic_id,
    valid_https_url,
    valid_timestamp,
    valid_publisher_date_signals,
    cache_is_fresh,
    MAX_RESEARCH_CONTENT,
    MAX_SOURCE_CONTENT,
    MAX_COMBINED_SOURCE_CONTENT,
    validate_claim_evidence_map,
    validate_research_readiness,
    validate_research_claim_ledger_snapshot,
)
from .research_policy import build_research_policy
from .source_discovery import DISCOVERY_POLICY_VERSION
from .pipeline_contract import (
    build_pipeline_contract,
    validate_pipeline_contract,
    validate_word_target,
    make_gate_result,
    aggregate_gate_results,
)
from .approved_sources import (
    expand_approved_domains,
    distinct_source_domain_count,
    distinct_independent_source_domain_count,
    source_role,
    SOURCE_ROLE_VERSION,
    MIN_DISTINCT_SOURCE_DOMAINS,
)
from .official_sources import (
    normalize_approved_domains,
    normalize_hostname,
    validate_source_url,
)
from .article_writer import (
    write_article,
    PublishedQuotationLedgerMismatchError,
    validate_published_quotations,
    validate_no_direct_quotations,
    add_missing_direct_quote_links,
    remove_unapproved_quote_marks,
    validate_repair_quotation_continuity,
)
from .evidence_assistant import (
    article_sentences,
    audit_article_claims,
    audit_article_claims_incremental,
)
from .fact_check_assistant import (
    build_fact_check_report,
    attach_deterministic_number_findings,
)
from .article_preflight_agent import analyze_article_draft
from .article_repair_agent import repair_article
from .assistant_suite import run_assistant_suite
from .ai_controls import (
    EmergencyStopError,
    GeminiBudgetExceeded,
    assert_not_stopped,
)
from .gemini_retry import (
    GeminiAuthenticationError,
    GeminiConfigurationError,
    GeminiRunUnavailableError,
)
from .run_deadline import ArticleDeadlineExceeded
from .quality_checks import check_article_for_publication
from .topic_manager import (
    find_duplicate_topic,
    find_topic_overlaps,
    get_registered_topic,
    normalize_text,
    register_topic,
    TopicRegistryError,
)
from .progress_store import (
    DEFAULT_PATH,
    get_topic_progress,
    load_progress,
    load_topic_content,
    save_progress,
)


MAX_ARTICLE_CONTENT = 100_000
MIN_RESEARCH_SOURCES = 1
MAX_RESEARCH_SOURCES = 10


RUN_WIDE_PIPELINE_ERRORS = (
    EmergencyStopError,
    GeminiBudgetExceeded,
    GeminiAuthenticationError,
    GeminiConfigurationError,
    GeminiRunUnavailableError,
    TopicRegistryError,
    PermissionError,
)
GLOBAL_PIPELINE_STATE_ERROR_PREFIXES = (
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
    "The topic registry",
    "A saved topic",
    "Topic registry path must not",
    "Topic registry lock path must not",
)


def _is_run_wide_pipeline_error(error):
    if isinstance(error, RUN_WIDE_PIPELINE_ERRORS):
        return True
    return (
        isinstance(error, ValueError)
        and str(error).startswith(GLOBAL_PIPELINE_STATE_ERROR_PREFIXES)
    )


def _validate_article_quote_integrity(article_text, research_record):
    """Re-run exact source and DIRECT-ledger quote checks at every pipeline handoff."""
    sources = research_record.get("sources")
    if not isinstance(sources, list) or not sources:
        sources = [{
            "source_url": research_record.get("source_url"),
            "content": research_record.get("source_content"),
        }]
    validate_published_quotations(
        article_text, sources, research_record.get("claim_evidence_map")
    )

def _collect_quote_integrity_errors(article_text, research_record):
    """Collect every original quotation defect so one repair can address them all."""
    sources = research_record.get("sources")
    if not isinstance(sources, list) or not sources:
        sources = [{
            "source_url": research_record.get("source_url"),
            "content": research_record.get("source_content"),
        }]
    working_article = article_text
    errors = []
    quote_delimiters = (('"', '"'), ("“", "”"), ("„", "”"), ("‘", "’"), ("'", "'"))
    for _ in range(100):
        try:
            validate_published_quotations(
                working_article, sources, research_record.get("claim_evidence_map")
            )
            return errors
        except PublishedQuotationLedgerMismatchError as error:
            errors.append(error)
            masked = False
            for left, right in quote_delimiters:
                wrapped = left + error.quotation + right
                if wrapped in working_article:
                    working_article = working_article.replace(
                        wrapped, error.quotation, 1
                    )
                    masked = True
                    break
            if not masked:
                raise ValueError(
                    "An invalid quotation could not be isolated for targeted repair."
                ) from error
    raise ValueError("Article contains too many quotation-integrity failures.")


def _attach_quote_integrity_failure(article_text, evidence_audit, error):
    """Route all original quote defects into targeted repair without approving them."""
    if not isinstance(evidence_audit, dict):
        raise ValueError("Quotation repair handoff is invalid.")
    quote_errors = error if isinstance(error, list) else [error]
    if not quote_errors or not all(
        isinstance(item, PublishedQuotationLedgerMismatchError)
        for item in quote_errors
    ):
        raise ValueError("Quotation repair handoff is invalid.")

    article_items = article_sentences(article_text)
    matched_indexes = set()
    for quote_error in quote_errors:
        normalized_quote = " ".join(quote_error.quotation.split()).casefold()
        matched_index = next(
            (
                index for index, sentence in enumerate(article_items)
                if normalized_quote in " ".join(sentence.split()).casefold()
            ),
            None,
        )
        if matched_index is None:
            raise ValueError(
                "An invalid original quotation could not be mapped to an exact article sentence."
            )
        matched_indexes.add(matched_index)

    records = evidence_audit.get("sentences")
    if not isinstance(records, list) or any(index >= len(records) for index in matched_indexes):
        raise ValueError(
            "An invalid original quotation has no matching evidence-audit sentence."
        )
    # Never assume the model-backed auditor preserved article sentence order.
    # Before mutating a record, prove that the record at that index is the exact
    # sentence containing the invalid quotation; otherwise fail closed.
    for matched_index in matched_indexes:
        record = records[matched_index]
        if (
            not isinstance(record, dict)
            or not isinstance(record.get("text"), str)
            or " ".join(record["text"].split()).casefold()
            != " ".join(article_items[matched_index].split()).casefold()
        ):
            raise ValueError(
                "Quotation repair was blocked because the evidence-audit sentence mapping is inconsistent."
            )
    errors = evidence_audit.setdefault("errors", [])
    diagnostics = evidence_audit.setdefault("failure_diagnostics", [])
    counts = evidence_audit.setdefault("failure_issue_counts", {})
    if not isinstance(errors, list) or not isinstance(diagnostics, list) or not isinstance(counts, dict):
        raise ValueError("Evidence-audit diagnostics are malformed.")

    for matched_index in sorted(matched_indexes):
        record = records[matched_index]
        if not isinstance(record, dict):
            raise ValueError("A quotation's evidence-audit record is malformed.")
        record["verdict"] = "unsupported"
        record["source_url"] = ""
        record["quote"] = ""
        record["reason"] = (
            "Original quotation failed exact source, DIRECT-ledger, or citation validation."
        )
        diagnostics.append({
            "sentence_index": matched_index + 1,
            "audit_record_index": matched_index + 1,
            "issue_code": "quote_integrity_failure",
        })
    evidence_audit["passed"] = False
    errors.append(
        "One or more original article quotations failed exact source, DIRECT-ledger, or citation validation."
    )
    counts["quote_integrity_failure"] = (
        counts.get("quote_integrity_failure", 0) + len(matched_indexes)
    )
    return evidence_audit

REQUIRED_QUALITY_FIELDS = (
    "errors",
    "warnings",
    "unsupported_numbers",
)

OPTIONAL_QUALITY_FIELDS = (
    "unsupported_claim_phrases",
    "missing_evidence_sections",
    "duplicate_article_ids",
    "unsupported_number_contexts",
    "unsupported_claim_contexts",
)


def validate_research_checkpoint(
    research_record: dict,
    topic_id: str,
    research_prompt: str,
    source_url: str,
    approved_domains: list[str] = None,
    check_prompt: bool = True,
    additional_source_urls: list[str] = None,
    vendor_domains: list[str] = None,
) -> None:
    """Validate saved research before allowing it to be reused."""

    if not isinstance(research_record, dict):
        raise ValueError("Saved research checkpoint is invalid.")

    required_fields = (
        "topic_id",
        "prompt",
        "source_url",
        "checked_at",
        "research",
        "source_content",
        "model",
    )

    if not all(field in research_record for field in required_fields):
        raise ValueError(
            "Saved research checkpoint is missing required information."
        )

    if research_record["topic_id"] != topic_id:
        raise ValueError(
            "Saved research checkpoint belongs to a different topic."
        )

    prompt = research_record["prompt"]

    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError(
            "Saved research checkpoint contains an invalid prompt."
        )

    if check_prompt and prompt != research_prompt:
        raise ValueError(
            "Saved research checkpoint does not match the current prompt."
        )

    requested_url = research_record.get(
        "requested_source_url",
        research_record["source_url"],
    )

    if requested_url != source_url:
        raise ValueError(
            "Saved research checkpoint does not match the requested source."
        )

    title = research_record.get("title")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Saved research checkpoint is missing its original topic title.")
    policy = build_research_policy(title=title, prompt=prompt)
    saved_policy = research_record.get("research_policy")
    if not isinstance(saved_policy, dict) or saved_policy != policy:
        raise ValueError(
            "Saved research checkpoint has a missing or invalid topic-adaptive evidence policy."
        )

    if (
        research_record.get("source_role_version") != SOURCE_ROLE_VERSION
        or research_record.get("discovery_policy_version") != DISCOVERY_POLICY_VERSION
    ):
        raise ValueError("Saved research checkpoint uses outdated publisher-role or discovery rules.")

    saved_vendor_domains = research_record.get("vendor_domains")
    if (
        not isinstance(saved_vendor_domains, list)
        or not all(isinstance(domain, str) and domain.strip() for domain in saved_vendor_domains)
    ):
        raise ValueError("Saved research checkpoint has invalid vendor-domain identity.")
    if vendor_domains is not None:
        if (
            not isinstance(vendor_domains, list)
            or not all(isinstance(domain, str) and domain.strip() for domain in vendor_domains)
            or (
                normalize_approved_domains(saved_vendor_domains)
                if saved_vendor_domains else set()
            ) != (
                normalize_approved_domains(vendor_domains)
                if vendor_domains else set()
            )
        ):
            raise ValueError("Saved research checkpoint vendor identity does not match the current topic.")
    vendor_domains = saved_vendor_domains

    expected_source_urls = [source_url] + list(additional_source_urls or [])
    if research_record.get("seed_source_urls") != expected_source_urls:
        raise ValueError(
            "Saved research checkpoint does not match the configured source seeds."
        )
    requested_source_urls = research_record.get("requested_source_urls")
    if (
        not isinstance(requested_source_urls, list)
        or not policy["minimum_sources"] <= len(requested_source_urls) <= MAX_RESEARCH_SOURCES
        or not isinstance(research_record.get("sources"), list)
        or len(research_record["sources"]) < policy["minimum_sources"]
        or distinct_source_domain_count(research_record["sources"]) < policy["minimum_domains"]
        or distinct_independent_source_domain_count(research_record["sources"]) < policy["minimum_independent_domains"]
    ):
        raise ValueError("Saved research checkpoint does not meet this topic's evidence minimums.")

    saved_source_url = research_record["source_url"]

    if not valid_https_url(saved_source_url):
        raise ValueError(
            "Saved research checkpoint contains an invalid source URL."
        )

    if approved_domains is not None:
        try:
            normalized_domains = set(expand_approved_domains(approved_domains))

            saved_domains = research_record.get("approved_domains")
            normalized_saved_domains = (
                normalize_approved_domains(saved_domains)
                if saved_domains is not None else normalized_domains
            )
            if not normalized_domains.issubset(normalized_saved_domains):
                raise ValueError("Saved source domains do not include the current approved catalogue.")
            saved_hosts = {
                normalize_hostname(urlparse(item["source_url"]).hostname)
                for item in research_record.get("sources", [])
                if isinstance(item, dict)
                and isinstance(item.get("source_url"), str)
                and urlparse(item["source_url"]).hostname
            }
            extra_domains = normalized_saved_domains - normalized_domains
            if not extra_domains.issubset(saved_hosts):
                raise ValueError("Saved research checkpoint contains unrelated discovered domains.")
            validate_source_url(saved_source_url, normalized_saved_domains)

        except (TypeError, ValueError) as error:
            raise ValueError(
                "Saved research checkpoint uses a source domain "
                "that is not currently approved."
            ) from error

        saved_domains = research_record.get("approved_domains")

        if saved_domains is not None:
            try:
                normalized_saved_domains = normalize_approved_domains(
                    saved_domains
                )
            except (TypeError, ValueError) as error:
                raise ValueError(
                    "Saved research checkpoint contains invalid "
                    "approved domains."
                ) from error

            if not normalized_domains.issubset(normalized_saved_domains):
                raise ValueError(
                    "Saved research checkpoint approved domains "
                    "do not include the current approved domains."
                )

    if not valid_timestamp(research_record["checked_at"]):
        raise ValueError(
            "Saved research checkpoint contains an invalid verification date."
        )
    if not cache_is_fresh(research_record["checked_at"]):
        raise ValueError(
            "Saved research checkpoint is older than the 24-hour evidence freshness window."
        )

    research = research_record["research"]

    if (
        not isinstance(research, str)
        or not research.strip()
        or len(research) > MAX_RESEARCH_CONTENT
    ):
        raise ValueError(
            "Saved research checkpoint contains invalid research content."
        )

    try:
        parsed_readiness = validate_research_readiness(research)
    except (TypeError, ValueError) as error:
        raise ValueError(
            "Saved research checkpoint has an invalid Research Readiness decision."
        ) from error
    if research_record.get("research_readiness") != parsed_readiness:
        raise ValueError(
            "Saved research checkpoint Research Readiness snapshot is missing or inconsistent."
        )

    source_content = research_record["source_content"]

    if (
        not isinstance(source_content, str)
        or not source_content.strip()
        or len(source_content) > MAX_COMBINED_SOURCE_CONTENT
        or research_record.get("source_content_length") != len(source_content)
    ):
        raise ValueError(
            "Saved research checkpoint contains invalid official source evidence."
        )

    source_records = research_record.get("sources")
    if (
        not isinstance(source_records, list)
        or not policy["minimum_sources"] <= len(source_records) <= MAX_RESEARCH_SOURCES
        or len(source_records) != len(requested_source_urls)
        or research_record.get("source_urls")
        != [item.get("source_url") for item in source_records if isinstance(item, dict)]
    ):
        raise ValueError(
            "Saved research checkpoint has an invalid multi-source record."
        )
    try:
        for index, item in enumerate(source_records):
            if (
                not isinstance(item, dict)
                or item.get("requested_source_url") != requested_source_urls[index]
                or not isinstance(item.get("content"), str)
                or not item["content"].strip()
                or len(item["content"]) > MAX_SOURCE_CONTENT
                or not valid_timestamp(item.get("checked_at"))
                or not cache_is_fresh(item.get("checked_at"))
                or not valid_publisher_date_signals(item.get("publisher_date_signals"))
                or item.get("publisher_date_signals_verified") is not False
            ):
                raise ValueError("Invalid source evidence.")
            validate_source_url(
                item.get("source_url"),
                normalized_saved_domains if approved_domains is not None else normalize_approved_domains(research_record.get("approved_domains", [])),
            )
            if item.get("source_role") != source_role(item["source_url"], vendor_domains):
                raise ValueError("Source publisher role does not match its URL and vendor identity.")
        rebuilt_evidence = "\n\n".join(
            f"VERIFIED SOURCE {index + 1}: {item['source_url']}\n"
            f"SOURCE ROLE: {item.get('source_role', 'unclassified_publisher')}\n"
            f"FETCHED AT (UTC; retrieval time only, not publisher publication date): {item['checked_at']}\n{item['content']}"
            for index, item in enumerate(source_records)
        )
        if rebuilt_evidence != source_content:
            raise ValueError("Source evidence does not match its records.")
    except (TypeError, ValueError) as error:
        raise ValueError(
            "Saved research checkpoint contains invalid additional source evidence."
        ) from error

    model = research_record["model"]

    if not isinstance(model, str) or not model.strip():
        raise ValueError(
            "Saved research checkpoint contains an invalid model."
        )

    if "approved_domains" in research_record:
        domains = research_record["approved_domains"]

        if (
            not isinstance(domains, list)
            or not domains
            or not all(
                isinstance(domain, str) and domain.strip()
                for domain in domains
            )
        ):
            raise ValueError(
                "Saved research checkpoint contains invalid approved domains."
            )

    # Saved progress checkpoints must retain the same validated claim ledger
    # that was produced from the original fetched source records.
    source_records = research_record.get("sources")
    if not isinstance(source_records, list) or not source_records:
        source_records = [{
            "source_url": saved_source_url,
            "content": source_content,
        }]
    try:
        parsed_claim_map = validate_claim_evidence_map(research, source_records)
    except (TypeError, ValueError) as error:
        raise ValueError(
            "Saved research checkpoint has an invalid claim-level evidence map."
        ) from error
    if research_record.get("claim_evidence_map") != parsed_claim_map:
        raise ValueError(
            "Saved research checkpoint claim-level evidence map is missing or inconsistent."
        )


def validate_article_checkpoint(
    article_record: dict,
    title: str = None,
    primary_keyword: str = None,
    research_record: dict = None,
) -> None:
    """Validate saved article content and its relationship to the job."""

    if not isinstance(article_record, dict):
        raise ValueError("Saved article checkpoint is invalid.")

    article = article_record.get("article")

    if (
        not isinstance(article, str)
        or not article.strip()
        or len(article) > MAX_ARTICLE_CONTENT
    ):
        raise ValueError(
            "Saved article checkpoint contains invalid article content."
        )

    saved_title = article_record.get("title")

    if not isinstance(saved_title, str) or not saved_title.strip():
        raise ValueError(
            "Saved article checkpoint contains an invalid title."
        )

    if title is not None and saved_title != title:
        raise ValueError(
            "Saved article checkpoint does not match the current title."
        )

    saved_keyword = article_record.get("primary_keyword")

    if not isinstance(saved_keyword, str) or not saved_keyword.strip():
        raise ValueError(
            "Saved article checkpoint contains an invalid primary keyword."
        )

    if (
        primary_keyword is not None
        and saved_keyword != primary_keyword
    ):
        raise ValueError(
            "Saved article checkpoint does not match the current keyword."
        )

    model = article_record.get("model")

    if not isinstance(model, str) or not model.strip():
        raise ValueError(
            "Saved article checkpoint contains an invalid model."
        )

    source_url = article_record.get("source_url")

    if not valid_https_url(source_url):
        raise ValueError(
            "Saved article checkpoint contains an invalid source URL."
        )

    if research_record is not None:
        research_url = research_record.get("source_url")

        if source_url != research_url:
            raise ValueError(
                "Saved article checkpoint does not match the research source."
            )
        expected_source_urls = research_record.get(
            "source_urls",
            [research_url],
        )
        if article_record.get("source_urls", [source_url]) != expected_source_urls:
            raise ValueError(
                "Saved article checkpoint source list does not match research."
            )

    word_count = article_record.get("word_count")

    if (
        not isinstance(word_count, int)
        or isinstance(word_count, bool)
        or word_count <= 0
        or word_count != len(article.split())
    ):
        raise ValueError(
            "Saved article checkpoint contains an invalid word count."
        )


def checkpoint_matches_title(checkpoint: dict, title: str) -> bool:
    """Check whether saved work belongs to the requested article title."""

    if not isinstance(checkpoint, dict):
        return False

    pipeline_inputs = checkpoint.get("pipeline_inputs")

    if isinstance(pipeline_inputs, dict):
        if pipeline_inputs.get("title") == title:
            return True

    article = checkpoint.get("article")

    if isinstance(article, dict) and article.get("title") == title:
        return True

    registration = checkpoint.get("registration")

    if isinstance(registration, dict):
        if registration.get("title") == title:
            return True

    return False
def validate_quality_result(
    quality_result: dict,
    expected_contract_id: str = None,
    expected_article_sha256: str = None,
) -> None:
    """Reject malformed, incomplete, or contradictory final quality results."""

    if not isinstance(quality_result, dict):
        raise ValueError("Article quality checker returned invalid results.")

    if not isinstance(quality_result.get("passed"), bool):
        raise ValueError("Article quality checker returned invalid results.")

    for field in REQUIRED_QUALITY_FIELDS:
        values = quality_result.get(field)

        if (
            not isinstance(values, list)
            or not all(isinstance(value, str) for value in values)
        ):
            raise ValueError(
                f"Article quality checker returned invalid {field}."
            )

    for field in OPTIONAL_QUALITY_FIELDS:
        if field not in quality_result:
            continue

        values = quality_result[field]

        if (
            not isinstance(values, list)
            or not all(isinstance(value, str) for value in values)
        ):
            raise ValueError(
                f"Article quality checker returned invalid {field}."
            )

    blocking_fields = (
        "errors",
        "unsupported_numbers",
        "unsupported_claim_phrases",
        "missing_evidence_sections",
        "duplicate_article_ids",
    )

    if quality_result["passed"] and any(
        quality_result.get(field, [])
        for field in blocking_fields
    ):
        raise ValueError(
            "Article quality checker returned inconsistent results."
        )

    article_digest = quality_result.get("article_sha256")
    # Intermediate quality reports may be validated before the final article
    # digest is attached. At the approval/handoff boundary, callers provide an
    # expected digest and its presence plus exact equality become mandatory.
    if expected_article_sha256 is not None or article_digest is not None:
        if (
            not isinstance(article_digest, str)
            or re.fullmatch(r"[0-9a-f]{64}", article_digest) is None
            or (
                expected_article_sha256 is not None
                and article_digest != expected_article_sha256
            )
        ):
            raise ValueError("Article quality result is not bound to the exact reviewed article.")

    # Final approval is impossible without the complete, current gate report.
    gate_report = quality_result.get("gate_report")
    if not isinstance(gate_report, dict):
        raise ValueError("Article quality checker returned a missing or invalid gate report.")

    contract_id = quality_result.get("pipeline_contract_id")
    if (
        not isinstance(contract_id, str)
        or re.fullmatch(r"[0-9a-f]{64}", contract_id) is None
        or (
            expected_contract_id is not None
            and contract_id != expected_contract_id
        )
    ):
        raise ValueError("Article quality checker returned a missing or stale pipeline contract ID.")

    try:
        raw_gate_results = gate_report.get("gate_results")
        recomputed_gates = aggregate_gate_results(raw_gate_results)
    except (TypeError, ValueError) as error:
        raise ValueError("Article quality checker returned an invalid gate report.") from error

    if (
        raw_gate_results != recomputed_gates["gate_results"]
        or gate_report.get("gate_results") != recomputed_gates["gate_results"]
        or gate_report.get("disposition") != recomputed_gates["disposition"]
        or gate_report.get("passed") is not recomputed_gates["passed"]
        or quality_result["passed"] is not recomputed_gates["passed"]
    ):
        raise ValueError("Article quality checker returned incomplete or inconsistent gate results.")


def validate_registration(registration: dict, title: str) -> None:
    """Check that a saved registration belongs to the current title."""

    if not isinstance(registration, dict):
        raise ValueError("Topic registration returned invalid data.")

    if registration.get("title") != title:
        raise ValueError(
            "Topic registration does not match the current article title."
        )

    topic_id = registration.get("topic_id")

    if not isinstance(topic_id, str) or not topic_id.strip():
        raise ValueError(
            "Topic registration contains an invalid topic ID."
        )


def find_duplicate_progress_titles(title, current_topic_id, progress_path):
    """Find the same normalized title under another saved progress record.

    The topic registry intentionally records topics only after a successful
    quality review. Progress checkpoints also contain attempted topics, so
    consult them before spending more research or model requests. The current
    topic ID is excluded to allow a failed run to resume safely.
    """
    normalized_title = normalize_text(title)
    saved_progress = load_progress(
        progress_path,
        include_content=False,
        recover_invalid_topics=True,
    )
    duplicate_ids = []

    for saved_topic_id, record in saved_progress["topics"].items():
        if saved_topic_id == current_topic_id:
            continue

        checkpoint = record.get("checkpoint_data", {})
        if not isinstance(checkpoint, dict):
            continue

        pipeline_inputs = checkpoint.get("pipeline_inputs", {})
        saved_title = (
            pipeline_inputs.get("title")
            if isinstance(pipeline_inputs, dict) else None
        )

        if not isinstance(saved_title, str) or not saved_title.strip():
            # Large article records are externalized by progress_store. Load
            # only this topic's content rather than assuming it remains inline.
            saved_content = load_topic_content(
                saved_topic_id,
                progress_path,
                record,
            )
            saved_article = saved_content.get("article", {})
            saved_title = (
                saved_article.get("title")
                if isinstance(saved_article, dict) else None
            )

        if isinstance(saved_title, str) and saved_title.strip():
            try:
                if normalize_text(saved_title) == normalized_title:
                    duplicate_ids.append(saved_topic_id)
            except ValueError:
                continue

    return sorted(set(duplicate_ids))


def _record_stage_failure(topic_id, stage, error, checkpoint, inputs, path):
    """Persist a minimal, secret-safe failure marker without losing checkpoints."""

    failure_checkpoint = copy.deepcopy(checkpoint)

    # A stage may fail after a later checkpoint write has externalized bulky
    # research/article content. Re-read the durable record before writing the
    # failure marker so a transient in-memory checkpoint cannot discard the
    # verified research snapshot needed to resume the repaired article.
    try:
        durable_progress = get_topic_progress(topic_id, path)
        durable_checkpoint = (
            durable_progress.get("checkpoint_data", {})
            if isinstance(durable_progress, dict) else {}
        )
        if (
            stage != "research"
            and isinstance(durable_checkpoint, dict)
            and durable_checkpoint.get("pipeline_inputs") == inputs
        ):
            for content_key in ("research", "article"):
                if (
                    content_key not in failure_checkpoint
                    and isinstance(durable_checkpoint.get(content_key), dict)
                ):
                    failure_checkpoint[content_key] = copy.deepcopy(
                        durable_checkpoint[content_key]
                    )
    except Exception:
        # Failure reporting must never mask the original pipeline exception.
        pass

    failure_checkpoint["pipeline_inputs"] = inputs
    previous_failure = failure_checkpoint.get("failure", {})
    previous_attempts = (
        previous_failure.get("attempt_count", 0)
        if isinstance(previous_failure, dict) else 0
    )
    if (
        not isinstance(previous_attempts, int)
        or isinstance(previous_attempts, bool)
        or previous_attempts < 0
    ):
        previous_attempts = 0
    failure_details = {
        "stage": stage,
        "error_type": type(error).__name__[:100],
        "occurred_at": datetime.now(timezone.utc).isoformat(),
        "attempt_count": previous_attempts + 1,
    }
    diagnostics = getattr(error, "diagnostics", None)
    if isinstance(diagnostics, dict):
        # Research diagnostics contain bounded URLs, source roles, and counts;
        # they deliberately exclude request headers, credentials, and API keys.
        failure_details["diagnostics"] = copy.deepcopy(diagnostics)
    failure_checkpoint["failure"] = failure_details

    try:
        save_progress(
            topic_id,
            [],
            status="failed",
            checkpoint_data=failure_checkpoint,
            replace_checkpoint=True,
            path=path,
        )
    except Exception:
        # Preserve the original pipeline exception if progress cannot be saved.
        print("Warning: the pipeline failure marker could not be saved.")




SINGLE_SOURCE_DISCLOSURE_PATTERN = re.compile(
    r"\b(?:single[- ]source|one (?:independent )?(?:source|publisher)|"
    r"only one (?:independent )?(?:source|publisher)|"
    r"not independently corroborated|no independent corroboration|"
    r"limited (?:independent )?(?:source|evidence) base)\b",
    re.IGNORECASE,
)


def _single_source_disclosure_report(article, research_record, source_quality_audit):
    """Require a plain-language limitation whenever only one source is used."""
    policy = research_record.get("research_policy", {}) if isinstance(research_record, dict) else {}
    source_count = (
        source_quality_audit.get("source_count")
        if isinstance(source_quality_audit, dict) else None
    )
    required = (
        isinstance(policy, dict)
        and isinstance(source_count, int)
        and not isinstance(source_count, bool)
        and source_count == 1
    )
    if not required:
        return {
            "required": False,
            "passed": True,
            "status": "not_required",
            "errors": [],
        }

    disclosed = (
        isinstance(article, str)
        and bool(SINGLE_SOURCE_DISCLOSURE_PATTERN.search(article))
    )
    errors = [] if disclosed else [
        "Single-source article must disclose that it relies on one source and is not independently corroborated; first-party articles must identify the source as the vendor's own information."
    ]
    return {
        "required": True,
        "passed": disclosed,
        "status": "pass" if disclosed else "review",
        "errors": errors,
    }


def _pricing_conflicts_omitted_from_article(article, source_quality_audit):
    """Return true only when the draft avoids every audited disputed price.

    This does not resolve the source conflict. It permits a focused article
    only when none of the conflicting amounts are repeated as the plan's
    price for the same billing period.
    """
    if not isinstance(article, str) or not article.strip():
        return False
    audit = source_quality_audit if isinstance(source_quality_audit, dict) else {}
    conflicts = list(audit.get("contradictions", []) or [])
    conflicts.extend(audit.get("same_source_price_variants", []) or [])
    if not conflicts:
        return False

    paragraphs = [part for part in re.split(r"\\n\\s*\\n", article) if part.strip()]
    for conflict in conflicts:
        if not isinstance(conflict, dict):
            return False
        plan = conflict.get("plan")
        amounts = conflict.get("amounts", [])
        currency = str(conflict.get("currency", "USD")).upper()
        period = str(conflict.get("billing_period", "")).casefold()
        if not isinstance(plan, str) or not plan.strip() or not isinstance(amounts, list) or not amounts:
            return False
        plan_pattern = re.compile(r"\\b" + re.escape(plan.strip()) + r"\\b", re.IGNORECASE)
        period_pattern = None
        if period in {"monthly", "month"}:
            period_pattern = re.compile(r"\\b(?:monthly|month|per month)\\b|/mo\\b", re.IGNORECASE)
        elif period in {"annual", "annually", "yearly", "year"}:
            period_pattern = re.compile(r"\\b(?:annual|annually|yearly|year|per year)\\b|/yr\\b", re.IGNORECASE)

        for amount in amounts:
            if not isinstance(amount, (int, float)) or isinstance(amount, bool):
                return False
            amount_forms = {format(amount, "g"), f"{amount:.2f}"}
            amount_pattern = re.compile(
                r"(?:\\$\\s*|\\b" + re.escape(currency) + r"\\s*)"
                + r"(?:" + "|".join(re.escape(value) for value in sorted(amount_forms, key=len, reverse=True)) + r")"
                + r"(?![\\d.])",
                re.IGNORECASE,
            )
            for paragraph in paragraphs:
                if not plan_pattern.search(paragraph):
                    continue
                if not amount_pattern.search(paragraph):
                    continue
                if period_pattern is None or period_pattern.search(paragraph):
                    return False
    return True


def _build_pipeline_gate_report(
    research_record,
    source_quality_audit,
    preflight_report,
    evidence_audit,
    fact_check_report,
    assistant_report,
    quality_result,
    editorial_quality_passed,
    article_text=None,
):
    """Apply the shared, monotonic gate contract to the final article attempt."""
    from .research_guardrails import pricing_only_review_can_continue

    source_status = source_quality_audit.get("status")
    pricing_review_adjudicated = (
        source_status == "review"
        and pricing_only_review_can_continue(source_quality_audit)
        and _pricing_conflicts_omitted_from_article(article_text, source_quality_audit)
    )
    source_gate = (
        "PASS" if source_status == "pass" or pricing_review_adjudicated
        else ("REVIEW" if source_status == "review" else "BLOCKED")
    )
    source_warnings = (
        ["Pricing-only source review remains unresolved; all disputed price claims were omitted and the article is scoped to undisputed evidence."]
        if pricing_review_adjudicated else []
    )
    readiness = research_record.get("research_readiness", {})
    readiness_gate = (
        "PASS" if isinstance(readiness, dict) and readiness.get("decision") == "READY"
        else "BLOCKED"
    )
    ledger_validation_errors = []
    try:
        validate_research_claim_ledger_snapshot(research_record)
        ledger_gate = "PASS"
    except (TypeError, ValueError) as error:
        ledger_gate = "BLOCKED"
        ledger_validation_errors.append(
            "Original research brief and fetched sources do not validate the saved claim ledger."
        )

    preflight_status = preflight_report.get("status") if isinstance(preflight_report, dict) else None
    preflight_gate = (
        "PASS" if preflight_status == "pass"
        else ("REVIEW" if preflight_status == "review" else "NOT_RUN")
    )
    evidence_gate = (
        "PASS" if isinstance(evidence_audit, dict) and evidence_audit.get("passed") is True
        else "BLOCKED"
    )
    fact_check_issues = (
        fact_check_report.get("audit_issues")
        if isinstance(fact_check_report, dict) else None
    )
    fact_check_errors = (
        fact_check_report.get("audit_errors")
        if isinstance(fact_check_report, dict) else None
    )
    fact_check_integrity_ok = (
        isinstance(fact_check_report, dict)
        and fact_check_report.get("passed") is True
        and isinstance(fact_check_issues, list)
        and isinstance(fact_check_errors, list)
        and not fact_check_errors
        and all(
            isinstance(issue, dict)
            and issue.get("type") == "duplicate_article_sentences"
            for issue in fact_check_issues
        )
    )
    fact_check_gate = "PASS" if fact_check_integrity_ok else "BLOCKED"
    citation = assistant_report.get("citation_integrity", {}) if isinstance(assistant_report, dict) else {}
    citation_gate = (
        "PASS" if isinstance(citation, dict) and citation.get("status") == "pass"
        else ("BLOCKED" if isinstance(citation, dict) and citation.get("status") == "blocked" else "NOT_RUN")
    )
    specialist_disposition = assistant_report.get("disposition") if isinstance(assistant_report, dict) else None
    specialist_gate = {
        "pass": "PASS",
        "review": "REVIEW",
        "blocked": "BLOCKED",
    }.get(specialist_disposition, "NOT_RUN")

    duplicate_ids = quality_result.get("duplicate_article_ids", [])
    duplicate_gate = "BLOCKED" if duplicate_ids else "PASS"
    editorial_gate = "PASS" if editorial_quality_passed is True else "REVIEW"

    reports = [
        make_gate_result(
            "source_evidence",
            source_gate,
            errors=source_quality_audit.get("errors", []),
            warnings=source_warnings,
        ),
        make_gate_result("research_readiness", readiness_gate),
        make_gate_result("claim_ledger", ledger_gate, errors=ledger_validation_errors),
        make_gate_result("article_preflight", preflight_gate, errors=preflight_report.get("errors", []) if isinstance(preflight_report, dict) else []),
        make_gate_result("independent_evidence_audit", evidence_gate, errors=evidence_audit.get("errors", []) if isinstance(evidence_audit, dict) else []),
        make_gate_result(
            "fact_check_integrity",
            fact_check_gate,
            errors=(
                fact_check_report.get("audit_errors", [])
                + [
                    issue.get("type", "Fact-check audit-integrity issue.")
                    for issue in fact_check_report.get("audit_issues", [])
                    if isinstance(issue, dict)
                    and issue.get("type") != "duplicate_article_sentences"
                ]
            ) if isinstance(fact_check_report, dict) else ["Fact-check report is missing or invalid."],
        ),
        make_gate_result("citation_integrity", citation_gate, errors=citation.get("errors", []) if isinstance(citation, dict) else []),
        make_gate_result("specialist_review", specialist_gate),
        make_gate_result("editorial_quality", editorial_gate, errors=quality_result.get("errors", [])),
        make_gate_result("duplicate_check", duplicate_gate, errors=duplicate_ids),
    ]
    return aggregate_gate_results(reports)


def create_article(
    topic_id: str,
    title: str,
    research_prompt: str,
    source_url: str,
    approved_domains: list[str],
    primary_keyword: str,
    word_target: int = 2200,
    progress_path=DEFAULT_PATH,
    additional_source_urls: list[str] = None,
    vendor_domains: list[str] = None,
) -> dict:
    """Research, draft, check, and register without publishing."""

    assert_not_stopped()
    try:
        validate_topic_id(topic_id)
    except (TypeError, ValueError) as error:
        raise ValueError("A valid topic ID is required.") from error

    if not isinstance(title, str) or not title.strip():
        raise ValueError("A valid article title is required.")

    if not isinstance(research_prompt, str) or not research_prompt.strip():
        raise ValueError("A research prompt is required.")

    if not valid_https_url(source_url):
        raise ValueError("A valid official source URL is required.")

    if (
        not isinstance(approved_domains, list)
        or not approved_domains
        or not all(
            isinstance(domain, str) and domain.strip()
            for domain in approved_domains
        )
    ):
        raise ValueError("Approved source domains are required.")

    if additional_source_urls is None:
        additional_source_urls = []
    if (
        not isinstance(additional_source_urls, list)
        or len(additional_source_urls) > 9
        or any(not valid_https_url(url) for url in additional_source_urls)
        or len(set([source_url] + additional_source_urls)) != 1 + len(additional_source_urls)
    ):
        raise ValueError("Additional official source URLs are invalid.")

    if vendor_domains is None:
        vendor_domains = []
    if (
        not isinstance(vendor_domains, list)
        or not all(isinstance(domain, str) and domain.strip() for domain in vendor_domains)
    ):
        raise ValueError("Vendor source domains are invalid.")

    try:
        normalized_domains = expand_approved_domains(approved_domains)
        normalized_vendor_domains = (
            sorted(normalize_approved_domains(vendor_domains))
            if vendor_domains else []
        )
    except (TypeError, ValueError) as error:
        raise ValueError("Approved or vendor source domains are invalid.") from error
    if not set(normalized_vendor_domains).issubset(set(normalized_domains)):
        raise ValueError("Vendor domains must also be approved source domains.")
    try:
        for requested_url in [source_url] + additional_source_urls:
            validate_source_url(requested_url, set(normalized_domains))
    except (TypeError, ValueError) as error:
        raise ValueError(
            "A requested source URL is not on the approved-domain list."
        ) from error

    if not isinstance(primary_keyword, str) or not primary_keyword.strip():
        raise ValueError("A primary keyword is required.")

    validate_word_target(word_target)
    pipeline_contract = build_pipeline_contract(title, research_prompt, word_target)
    validate_pipeline_contract(pipeline_contract)

    current_inputs = {
        "title": title,
        "research_prompt": research_prompt,
        "source_url": source_url,
        "additional_source_urls": additional_source_urls,
        "approved_domains": normalized_domains,
        "vendor_domains": normalized_vendor_domains,
        "source_role_version": SOURCE_ROLE_VERSION,
        "discovery_policy_version": DISCOVERY_POLICY_VERSION,
        "primary_keyword": primary_keyword,
        "word_target": word_target,
        "pipeline_contract_id": pipeline_contract["contract_id"],
        "research_policy_id": pipeline_contract["research_policy_id"],
        "editorial_policy_id": pipeline_contract["editorial_policy_id"],
    }

    research_input_keys = (
        "research_prompt",
        "source_url",
        "additional_source_urls",
        "approved_domains",
        "vendor_domains",
        "source_role_version",
        "discovery_policy_version",
        "pipeline_contract_id",
    )

    article_input_keys = (
        "title",
        "primary_keyword",
        "word_target",
        "editorial_policy_id",
    )

    progress = get_topic_progress(topic_id, progress_path)

    if progress is not None and not isinstance(progress, dict):
        raise ValueError("Saved topic progress has an invalid format.")

    duplicate_progress_ids = find_duplicate_progress_titles(
        title,
        topic_id,
        progress_path,
    )
    if duplicate_progress_ids:
        raise ValueError(
            "This topic was already attempted under another saved progress "
            "record and requires review: "
            + ", ".join(duplicate_progress_ids)
        )

    checkpoint = (
        copy.deepcopy(progress.get("checkpoint_data", {}))
        if progress
        else {}
    )

    if not isinstance(checkpoint, dict):
        raise ValueError("Saved article checkpoints have an invalid format.")

    previous_inputs = checkpoint.get("pipeline_inputs")

    if previous_inputs is not None:
        if not isinstance(previous_inputs, dict):
            raise ValueError("Saved pipeline inputs have an invalid format.")

        research_changed = any(
            previous_inputs.get(
                key,
                [] if key == "additional_source_urls" else None,
            ) != current_inputs[key]
            for key in research_input_keys
        )

        article_changed = any(
            previous_inputs.get(key) != current_inputs[key]
            for key in article_input_keys
        )

        if research_changed:
            # Retain the previous verified source snapshot so the pricing and
            # product monitor can compare it with newly fetched evidence.
            prior_research = checkpoint.get("research")
            if isinstance(prior_research, dict):
                checkpoint["previous_research"] = copy.deepcopy(prior_research)
            for key in (
                "research",
                "article",
                "quality",
                "registration",
            ):
                checkpoint.pop(key, None)
            checkpoint.pop("failure", None)

        elif article_changed:
            for key in (
                "article",
                "quality",
                "registration",
            ):
                checkpoint.pop(key, None)
            checkpoint.pop("failure", None)

    if find_duplicate_topic(title):
        if not progress or not checkpoint_matches_title(checkpoint, title):
            raise ValueError("This topic has already been registered.")

    # A successful earlier run registers topics by normalized title, which
    # may differ from the job's configured topic_id. Exclude that exact
    # existing registration when resuming or reprocessing the same article;
    # otherwise the article can incorrectly flag itself as an overlap.
    existing_registration = get_registered_topic(title)
    overlap_exclusion_id = topic_id
    if (
        isinstance(existing_registration, dict)
        and existing_registration.get("title") == title
        and isinstance(existing_registration.get("topic_id"), str)
    ):
        overlap_exclusion_id = existing_registration["topic_id"]

    # Flag likely subject overlap before any research or model request.
    # Exclude only this exact registered topic; other similar topics remain
    # subject to the normal review gate.
    overlapping_topic_ids = find_topic_overlaps(
        title,
        exclude_topic_id=overlap_exclusion_id,
    )
    if overlapping_topic_ids:
        raise ValueError(
            "This topic may overlap existing registered content and requires review: "
            + ", ".join(overlapping_topic_ids)
        )

    # When the automation is enabled, inspect the live site's public content
    # before any Gemini request. This client uses unauthenticated GET requests
    # only; private drafts are not visible through the public WordPress API.
    wordpress_inventory = []
    if config.AUTOMATION_ENABLED:
        # Import the read-only WordPress inventory only for enabled automation.
        # Isolated smoke tests therefore do not load WordPress integration code.
        from .wordpress_inventory import WordPressPublicInventory

        # Keep production duplicate detection independent from the staging-only
        # WP_URL used by the draft publisher. Never let a staging destination
        # silently narrow the public inventory used to prevent live-site duplicates.
        inventory_url = (
            os.getenv("WP_INVENTORY_URL", "https://saaspricinglab.com").strip()
            or "https://saaspricinglab.com"
        )
        wordpress_inventory = WordPressPublicInventory(inventory_url).fetch()
        remote_topics = {
            "version": 1,
            "topics": {
                f"wordpress-{item['type']}-{item['id']}": {
                    "title": item["title"],
                    "status": "published",
                }
                for item in wordpress_inventory
            },
        }
        if find_duplicate_topic(title, remote_topics):
            raise ValueError(
                "This topic already exists in the published WordPress inventory."
            )
        remote_overlaps = find_topic_overlaps(title, remote_topics)
        if remote_overlaps:
            raise ValueError(
                "This topic may overlap published WordPress content and requires review: "
                + ", ".join(remote_overlaps)
            )

    # Stage 1: Recover or perform research. Legacy or malformed research
    # checkpoints are discarded and re-researched; they cannot bypass the
    # current topic-specific evidence floor after an upgrade.
    research_record = checkpoint.get("research")
    if research_record is not None:
        try:
            validate_research_checkpoint(
                research_record,
                topic_id,
                research_prompt,
                source_url,
                approved_domains=normalized_domains,
                additional_source_urls=additional_source_urls,
                vendor_domains=normalized_vendor_domains,
            )
        except (TypeError, ValueError):
            research_record = None
            for key in ("research", "article", "quality", "registration"):
                checkpoint.pop(key, None)
            # Evidence expiry invalidates the saved research, not the retry
            # history for this unchanged job configuration.

    if research_record is None:
        checkpoint["pipeline_inputs"] = current_inputs
        try:
            research_record = research_official_source(
                topic_id=topic_id,
                prompt=research_prompt,
                source_url=source_url,
                approved_domains=normalized_domains,
                additional_source_urls=additional_source_urls,
                title=title,
                vendor_domains=normalized_vendor_domains,
                pipeline_contract=pipeline_contract,
            )
            research_record["pipeline_contract_id"] = pipeline_contract["contract_id"]

            validate_research_checkpoint(
                research_record,
                topic_id,
                research_prompt,
                source_url,
                approved_domains=normalized_domains,
                check_prompt=False,
                additional_source_urls=additional_source_urls,
                vendor_domains=normalized_vendor_domains,
            )
            if research_record.get("research_policy") != pipeline_contract["research_policy"]:
                raise ValueError("Saved research policy does not match the current pipeline contract.")
            if research_record.get("pipeline_contract_id") != pipeline_contract["contract_id"]:
                raise ValueError("Research stage did not preserve the mandatory pipeline contract ID.")
        except Exception as error:
            if _is_run_wide_pipeline_error(error):
                raise
            _record_stage_failure(
                topic_id, "research", error, checkpoint,
                current_inputs, progress_path,
            )
            raise

        research_record["pipeline_contract"] = pipeline_contract
        checkpoint["research"] = research_record

        save_progress(
            topic_id,
            ["research"],
            checkpoint_data=checkpoint,
            replace_checkpoint=True,
            path=progress_path,
        )

    else:
        validate_research_checkpoint(
            research_record,
            topic_id,
            research_prompt,
            source_url,
            approved_domains=normalized_domains,
            additional_source_urls=additional_source_urls,
            vendor_domains=normalized_vendor_domains,
        )
        if research_record.get("research_policy") != pipeline_contract["research_policy"]:
            raise ValueError("Saved research policy does not match the current pipeline contract.")
        if research_record.get("pipeline_contract_id") != pipeline_contract["contract_id"]:
            raise ValueError("Saved research checkpoint has a missing or stale pipeline contract ID.")

    research_record["pipeline_contract"] = pipeline_contract
    # Re-verify even recovered research before any article-writing request.
    from .research_guardrails import (
        evaluate_research_sources,
        pricing_only_review_can_continue,
    )
    source_quality_audit = evaluate_research_sources(research_record)
    pricing_review_for_writer = pricing_only_review_can_continue(source_quality_audit)
    if source_quality_audit.get("status") != "pass" and not pricing_review_for_writer:
        error = ValueError("Research source audit requires review; article drafting is stopped.")
        _record_stage_failure(topic_id, "source_verification", error, checkpoint, current_inputs, progress_path)
        raise error
    if pricing_review_for_writer:
        print(
            "[ARTICLE PIPELINE] Passing narrowly eligible pricing-only review "
            "to the writer; disputed price claims must be omitted unless reconciled."
        )
    assistant_research_record = {
        **research_record,
        "source_quality_audit": source_quality_audit,
        "pipeline_contract": pipeline_contract,
    }
    # Stage 2: Recover or write the article. Old article checkpoints that
    # do not retain the complete policy-required source inventory are regenerated.
    article_record = checkpoint.get("article")
    if article_record is not None:
        try:
            validate_article_checkpoint(
                article_record,
                title,
                primary_keyword,
                research_record,
            )
        except (TypeError, ValueError):
            article_record = None
            for key in ("article", "quality", "registration"):
                checkpoint.pop(key, None)

    if article_record is None:
        try:
            article_record = write_article(
                title=title,
                research_record=assistant_research_record,
                primary_keyword=primary_keyword,
                word_target=word_target,
            )
            if (
                isinstance(article_record, dict)
                and "source_urls" not in article_record
                and isinstance(research_record.get("source_urls"), list)
            ):
                article_record["source_urls"] = list(research_record["source_urls"])

            validate_article_checkpoint(
                article_record,
                title,
                primary_keyword,
                research_record,
            )
        except Exception as error:
            if _is_run_wide_pipeline_error(error):
                raise
            _record_stage_failure(
                topic_id, "draft", error, checkpoint,
                current_inputs, progress_path,
            )
            raise

        checkpoint["article"] = article_record
        checkpoint["pipeline_inputs"] = current_inputs

        save_progress(
            topic_id,
            ["draft"],
            checkpoint_data=checkpoint,
            replace_checkpoint=True,
            path=progress_path,
        )

    else:
        validate_article_checkpoint(
            article_record,
            title,
            primary_keyword,
            research_record,
        )

    # Enforce the finished-article policy on new and recovered drafts alike.
    # Source verification is retained for repair diagnostics, but never waives
    # the prohibition on direct quotations in an approved article.
    try:
        validate_no_direct_quotations(article_record["article"])
    except Exception as error:
        _record_stage_failure(
            topic_id, "draft", error, checkpoint,
            current_inputs, progress_path,
        )
        raise

    # Stage 3: Always run current quality checks, including on recovered drafts.
    try:
        saved_progress = load_progress(
            progress_path,
            include_content=False,
            recover_invalid_topics=True,
        )

        def iter_existing_articles():
            for saved_topic_id, saved_record in saved_progress["topics"].items():
                if saved_topic_id == topic_id:
                    continue
                saved_content = load_topic_content(
                    saved_topic_id,
                    progress_path,
                    saved_record,
                )
                saved_article = saved_content.get("article", {})
                saved_text = (
                    saved_article.get("article")
                    if isinstance(saved_article, dict) else None
                )
                if isinstance(saved_text, str) and saved_text.strip():
                    yield {
                        "topic_id": saved_topic_id,
                        "article": saved_text,
                    }

            for remote_item in wordpress_inventory:
                remote_text = remote_item.get("content_text")
                if isinstance(remote_text, str) and remote_text.strip():
                    yield {
                        "topic_id": (
                            f"wordpress-{remote_item['type']}-{remote_item['id']}"
                        ),
                        "article": remote_text,
                    }

        existing_articles = list(iter_existing_articles())

        # Pre-review runs before the model-backed evidence audit. It flags
        # mixed advice/factual language and enforces the contract's minimum
        # completeness floor and tiered heading requirements. There is no
        # maximum article word count in the editorial policy.
        editorial_policy = pipeline_contract["editorial_policy"]
        preflight_report = analyze_article_draft(
            article_record["article"],
            minimum_words=editorial_policy["minimum_words"],
            maximum_words=editorial_policy["maximum_words"],
        )
        single_source_disclosure_report = _single_source_disclosure_report(
            article_record["article"], research_record, source_quality_audit
        )
        if not single_source_disclosure_report["passed"]:
            preflight_report.setdefault("errors", []).extend(
                single_source_disclosure_report["errors"]
            )
            if preflight_report.get("status") == "pass":
                preflight_report["status"] = "review"
        # Detect original quotation defects before model review, but route a
        # specific mismatch into the correction-only repair stage. Final quote
        # validation remains mandatory after repair and before approval.
        quote_integrity_errors = _collect_quote_integrity_errors(
            article_record["article"], research_record
        )

        # Independent claim-by-claim evidence audit remains authoritative.
        evidence_audit = audit_article_claims(
            article_record["article"],
            research_record,
            preflight_report=preflight_report,
        )
        if quote_integrity_errors:
            evidence_audit = _attach_quote_integrity_failure(
                article_record["article"], evidence_audit, quote_integrity_errors
            )
        fact_check_report = build_fact_check_report(
            article_record["article"], evidence_audit, research_record
        )

        quality_result = check_article_for_publication(
            article=article_record["article"],
            primary_keyword=primary_keyword,
            research_record=research_record,
            existing_articles=existing_articles,
        )
        fact_check_report = attach_deterministic_number_findings(
            fact_check_report, article_record["article"], quality_result
        )
        editorial_quality_passed = quality_result.get("passed") is True

        quality_result["article_preflight"] = preflight_report
        quality_result["single_source_disclosure"] = single_source_disclosure_report
        if preflight_report.get("status") != "pass":
            quality_result["errors"].extend(preflight_report.get("errors", []))
            quality_result["passed"] = False
        quality_result["evidence_audit"] = evidence_audit
        quality_result["fact_check_report"] = fact_check_report
        if not evidence_audit.get("passed"):
            quality_result["errors"].append(
                "Independent evidence audit rejected one or more article claims."
            )
            quality_result["passed"] = False
        if not fact_check_report.get("passed"):
            quality_result["errors"].append(
                "Fact-check report detected unsupported claims or audit-integrity failures."
            )
            quality_result["passed"] = False

        # Run the coordinated specialist assistants after independent factual
        # verification and before topic registration. Review/blocked results
        # prevent approval; the assistants make no network or WordPress calls.
        assistant_report = run_assistant_suite(
            article=article_record["article"],
            title=article_record["title"],
            primary_keyword=primary_keyword,
            research_record=assistant_research_record,
            evidence_audit=evidence_audit,
            previous_research=checkpoint.get("previous_research"),
        )
        quality_result["assistant_suite"] = assistant_report
        if not assistant_report.get("passed"):
            quality_result["errors"].append(
                "Specialist assistant suite requires review or blocked the article."
            )
            quality_result["passed"] = False
        gate_report = _build_pipeline_gate_report(
            research_record, source_quality_audit, preflight_report,
            evidence_audit, fact_check_report, assistant_report, quality_result,
            editorial_quality_passed, article_text=article_record["article"],
        )
        quality_result["gate_report"] = gate_report
        quality_result["pipeline_contract_id"] = pipeline_contract["contract_id"]
        quality_result["passed"] = gate_report["passed"]

        # Continue evidence-bounded correction passes until every independent gate
        # passes or the repairer cannot make a safe, verifiable improvement.
        # Each changed version is fully re-audited; no fixed pass ceiling applies.
        repair_history = []
        repair_attempt = 0
        while not quality_result["passed"]:
            repair_attempt += 1

            try:
                repair_report = repair_article(
                    article=article_record["article"],
                    research_record=assistant_research_record,
                    diagnostics={
                        "quality": quality_result,
                        "evidence_audit": evidence_audit,
                        "fact_check_report": fact_check_report,
                        "assistant_suite": assistant_report,
                        "preflight": preflight_report,
                    },
                    title=article_record["title"],
                    primary_keyword=primary_keyword,
                    word_target=word_target,
                )
            except Exception as error:
                if _is_run_wide_pipeline_error(error):
                    raise
                # A failed repair must not crash the entire article run or
                # accidentally approve the draft. Preserve the original/current
                # article, record the failure, and continue to the normal
                # final checkpoint with every quality gate still closed.
                failure_type = type(error).__name__[:100]
                failure_message = str(error).replace("\\n", " ")[:400]
                repair_history.append({
                    "attempt": repair_attempt,
                    "model": "repair-failed",
                    "patch_count": 0,
                    "failed": True,
                    "failure_type": failure_type,
                    "failure_message": failure_message,
                    "approval_granted": False,
                })
                article_record = {
                    **article_record,
                    "repair": {
                        "agent": "article_repair",
                        "status": "failed",
                        "attempts": repair_attempt,
                        "history": repair_history,
                        "approval_granted": False,
                    },
                }
                quality_result["repair_agent"] = {
                    "agent": "article_repair",
                    "status": "failed",
                    "attempts": repair_attempt,
                    "history": repair_history,
                    "approval_granted": False,
                }
                quality_result.setdefault("errors", []).append(
                    "Targeted repair failed; the article was preserved for review and was not approved."
                )
                print(
                    "[ARTICLE REPAIR FAILED SAFELY] "
                    f"attempt={repair_attempt} type={failure_type} "
                    f"message={failure_message[:200]}"
                )
                break
            if repair_report.get("repair_required") is False:
                repair_history.append({
                    "attempt": repair_attempt,
                    "model": "not-run",
                    "word_count": repair_report["word_count"],
                    "patch_count": 0,
                    "skipped": True,
                    "skip_reason": repair_report["skip_reason"],
                    "approval_granted": False,
                })
                # The failed quality gates remain failed. Do not ask an AI to
                # polish or rewrite an article when no sentence-level FIX exists.
                break

            repaired_text = repair_report["article"]
            if repaired_text == article_record["article"]:
                repair_history.append({
                    "attempt": repair_attempt,
                    "model": repair_report.get("model", "unknown"),
                    "word_count": repair_report.get("word_count", len(repaired_text.split())),
                    "patch_count": repair_report.get("patch_count", 0),
                    "unresolved_finding_numbers": repair_report.get("unresolved_finding_numbers", []),
                    "no_progress": True,
                    "approval_granted": False,
                })
                # Preserve the no-progress outcome in the returned article
                # and quality report, while keeping every approval gate closed.
                article_record = {
                    **article_record,
                    "repair": {
                        "agent": "article_repair",
                        "model": repair_report.get("model", "unknown"),
                        "attempts": repair_attempt,
                        "history": repair_history,
                        "approval_granted": False,
                    },
                }
                quality_result["repair_agent"] = {
                    "agent": "article_repair",
                    "attempts": repair_attempt,
                    "history": repair_history,
                    "approval_granted": False,
                }
                # Repeating the same failed correction cannot improve the
                # article and would only spend more model budget.
                break
            # Compare repaired quotations with the original draft first.
            # A repair must not alter, reconstruct, or conceal quotation text.
            validate_repair_quotation_continuity(
                article_record["article"],
                repaired_text,
                research_record.get("sources", []),
                research_record.get("claim_evidence_map", []),
            )
            # Enforce the finished-article policy on the raw repair output,
            # before citation handling or any other transformation.
            validate_no_direct_quotations(repaired_text)
            # Retain citation repair as a safety net for source-linked claims.
            repaired_text = add_missing_direct_quote_links(
                repaired_text,
                research_record.get("sources", []),
                research_record.get("claim_evidence_map", []),
            )
            repaired_count = len(repaired_text.split())
            repair_history.append({
                "attempt": repair_attempt,
                "model": repair_report["model"],
                "word_count": repair_report["word_count"],
                "patch_count": repair_report.get("patch_count", 0),
                "unresolved_finding_numbers": repair_report.get("unresolved_finding_numbers", []),
                "approval_granted": False,
            })
            article_record = {
                **article_record,
                "article": repaired_text,
                "word_count": repaired_count,
                "repair": {
                    "agent": "article_repair",
                    "model": repair_report["model"],
                    "attempts": repair_attempt,
                    "history": repair_history,
                    "approval_granted": False,
                },
            }
            validate_article_checkpoint(
                article_record, title, primary_keyword, research_record
            )

            # Persist the corrected article in the in-memory recovery checkpoint
            # before independent re-review. If a later gate raises, the failure
            # handler must preserve this correction rather than the original draft.
            checkpoint["article"] = copy.deepcopy(article_record)
            checkpoint["pipeline_inputs"] = current_inputs
            save_progress(
                topic_id,
                ["draft"],
                checkpoint_data=checkpoint,
                replace_checkpoint=True,
                path=progress_path,
            )

            # Repairs are untrusted: verify original-source continuity first.
            _validate_article_quote_integrity(repaired_text, research_record)
            # A source-verified quotation is still prohibited in finished prose.
            validate_no_direct_quotations(repaired_text)

            # Every repaired version must pass the same fresh independent gates.
            preflight_report = analyze_article_draft(
                repaired_text,
                minimum_words=editorial_policy["minimum_words"],
                maximum_words=editorial_policy["maximum_words"],
            )
            single_source_disclosure_report = _single_source_disclosure_report(
                repaired_text, research_record, source_quality_audit
            )
            if not single_source_disclosure_report["passed"]:
                preflight_report.setdefault("errors", []).extend(
                    single_source_disclosure_report["errors"]
                )
                if preflight_report.get("status") == "pass":
                    preflight_report["status"] = "review"
            evidence_audit = audit_article_claims_incremental(
                repaired_text, research_record, evidence_audit,
                preflight_report=preflight_report,
            )
            fact_check_report = build_fact_check_report(
                repaired_text, evidence_audit, research_record
            )
            quality_result = check_article_for_publication(
                article=repaired_text,
                primary_keyword=primary_keyword,
                research_record=research_record,
                existing_articles=existing_articles,
            )
            fact_check_report = attach_deterministic_number_findings(
                fact_check_report, repaired_text, quality_result
            )
            editorial_quality_passed = quality_result.get("passed") is True
            quality_result["article_preflight"] = preflight_report
            quality_result["single_source_disclosure"] = single_source_disclosure_report
            if preflight_report.get("status") != "pass":
                quality_result["errors"].extend(preflight_report.get("errors", []))
                quality_result["passed"] = False
            quality_result["evidence_audit"] = evidence_audit
            quality_result["fact_check_report"] = fact_check_report
            if not evidence_audit.get("passed"):
                quality_result["errors"].append(
                    "Independent evidence audit rejected one or more repaired article claims."
                )
                quality_result["passed"] = False
            if not fact_check_report.get("passed"):
                quality_result["errors"].append(
                    "Post-repair fact-check detected unsupported claims or audit-integrity failures."
                )
                quality_result["passed"] = False
            assistant_report = run_assistant_suite(
                article=repaired_text,
                title=article_record["title"],
                primary_keyword=primary_keyword,
                research_record=assistant_research_record,
                evidence_audit=evidence_audit,
                previous_research=checkpoint.get("previous_research"),
            )
            quality_result["assistant_suite"] = assistant_report
            if not assistant_report.get("passed"):
                quality_result["errors"].append(
                    "Specialist assistant suite requires review or blocked the repaired article."
                )
                quality_result["passed"] = False
            gate_report = _build_pipeline_gate_report(
                research_record, source_quality_audit, preflight_report,
                evidence_audit, fact_check_report, assistant_report, quality_result,
                editorial_quality_passed, article_text=repaired_text,
            )
            quality_result["gate_report"] = gate_report
            quality_result["pipeline_contract_id"] = pipeline_contract["contract_id"]
            quality_result["passed"] = gate_report["passed"]
            quality_result["repair_agent"] = {
                "agent": "article_repair",
                "attempts": repair_attempt,
                "history": repair_history,
                "approval_granted": False,
            }

        quality_result["article_sha256"] = hashlib.sha256(
            article_record["title"].encode("utf-8")
            + b"\0"
            + article_record["article"].encode("utf-8")
        ).hexdigest()
        validate_quality_result(
            quality_result,
            expected_contract_id=pipeline_contract["contract_id"],
            expected_article_sha256=quality_result["article_sha256"],
        )
    except Exception as error:
        if _is_run_wide_pipeline_error(error):
            raise
        _record_stage_failure(
            topic_id, "quality_check", error, checkpoint,
            current_inputs, progress_path,
        )
        raise

    # Stage 4: Recover an existing registration or create one only after
    # the article passes all blocking quality checks.
    registration = checkpoint.get("registration")

    if registration is not None:
        validate_registration(registration, title)

    if quality_result["passed"] and registration is None:
        try:
            registration = get_registered_topic(title)

            if registration is None:
                registration = register_topic(title)

            validate_registration(registration, title)
        except Exception as error:
            if _is_run_wide_pipeline_error(error):
                raise
            _record_stage_failure(
                topic_id, "registration", error, checkpoint,
                current_inputs, progress_path,
            )
            raise

    # Stage 5: Save final review and recovery information.
    final_checkpoint = {
        **checkpoint,
        "research": research_record,
        "source_quality_audit": source_quality_audit,
        "article": article_record,
        "quality": quality_result,
        "evidence_audit": evidence_audit,
        "pipeline_inputs": current_inputs,
    }

    final_checkpoint.pop("failure", None)

    if registration is not None:
        final_checkpoint["registration"] = registration
    else:
        final_checkpoint.pop("registration", None)

    if progress and progress.get("status") == "published":
        final_status = "published"
    else:
        final_status = (
            "completed" if quality_result["passed"] else "needs_review"
        )

    save_progress(
        topic_id,
        ["quality_check"],
        status=final_status,
        checkpoint_data=final_checkpoint,
        replace_checkpoint=True,
        path=progress_path,
    )

    return {
        "topic_id": topic_id,
        "title": article_record["title"],
        "primary_keyword": primary_keyword,
        "research": research_record,
        "article": article_record,
        "quality": quality_result,
        "approved_for_review": quality_result["passed"],
        "pipeline_contract": pipeline_contract,
        "article_sha256": hashlib.sha256(
            article_record["title"].encode("utf-8")
            + b"\0"
            + article_record["article"].encode("utf-8")
        ).hexdigest(),
        "registration": registration,
        "published": False,
    }




