"""Run a bounded, keyless pass that validates only trusted vendor pricing pages."""
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from src.approved_sources import KNOWN_VENDOR_PUBLISHER_DOMAINS, vendor_brand_terms
from src.official_sources import normalize_hostname
from src.topic_idea_audit import append_audit_events, load_audit_log
from src.topic_idea_catalog import load_catalog, save_catalog
from src.topic_idea_lifecycle import transition_idea_status
from src.topic_idea_verification import (
    COMMUNITY_PATH_SEGMENTS,
    verify_idea_vendor_sources,
)

CATALOG_PATH = Path("data/topic_ideas.json")
AUDIT_PATH = Path("data/topic_idea_audit.json")
MAX_IDEAS_PER_PASS = 50
FAILED_RETRY_AFTER = timedelta(days=7)
TRANSIENT_RETRY_AFTER = timedelta(hours=6)
VALIDATED_RECHECK_AFTER = timedelta(days=30)
GENERIC_TERMS = {
    "saas", "software", "pricing", "price", "prices", "plan", "plans",
    "cost", "costs", "compare", "comparison", "best", "guide", "2026", "2027",
    "and", "the", "for", "with", "from", "what", "how", "in", "of", "blog",
}


def _trusted_vendor_domains():
    roots = sorted({normalize_hostname(domain) for domain in KNOWN_VENDOR_PUBLISHER_DOMAINS})
    return {domain: domain for domain in roots}


def _topic_terms(idea):
    words = re.findall(
        r"[a-z0-9]+",
        (idea.get("title", "") + " " + idea.get("primary_keyword", "")).casefold(),
    )
    return {word for word in words if len(word) >= 3 and word not in GENERIC_TERMS}


def _matching_vendor_terms(vendor_terms, value):
    """Match single- and multi-word vendor aliases as whole normalized phrases."""
    normalized_value = " ".join(re.findall(r"[a-z0-9]+", str(value or "").casefold()))
    matches = set()
    for term in vendor_terms:
        normalized_term = " ".join(re.findall(r"[a-z0-9]+", term.casefold()))
        if normalized_term and re.search(
            rf"(?<![a-z0-9]){re.escape(normalized_term)}(?![a-z0-9])",
            normalized_value,
        ):
            matches.add(normalized_term)
    return matches


def _vendor_root_for_url(url):
    hostname = normalize_hostname(urlparse(url).hostname or "")
    matches = [
        root for root in KNOWN_VENDOR_PUBLISHER_DOMAINS
        if hostname == root or hostname.endswith("." + root)
    ]
    if len(matches) != 1:
        raise ValueError("Candidate does not map to one curated vendor root.")
    return normalize_hostname(matches[0])


def _relevance_checked_fetcher(idea, fetcher):
    terms = _topic_terms(idea)
    topic_text = idea.get("title", "") + " " + idea.get("primary_keyword", "")

    def fetch(url, approved_domains):
        vendor_root = _vendor_root_for_url(url)
        vendor_terms = vendor_brand_terms(vendor_root)
        matched_vendor_terms = _matching_vendor_terms(vendor_terms, topic_text)
        if not matched_vendor_terms:
            raise ValueError("Idea title or keyword does not identify the candidate vendor.")
        page = fetcher(url, approved_domains)
        content = page.get("content", "")
        lowered = content.casefold() if isinstance(content, str) else ""
        if not _matching_vendor_terms(matched_vendor_terms, content):
            raise ValueError("Fetched page does not identify the candidate vendor.")
        vendor_tokens = {
            token for term in matched_vendor_terms for token in term.split()
        }
        subject_terms = terms - vendor_tokens
        matched_subject_terms = {term for term in subject_terms if term in lowered}
        path_terms = set(re.findall(r"[a-z0-9]+", urlparse(url).path.casefold()))
        if len(matched_subject_terms) < 2 and not (matched_subject_terms & path_terms):
            raise ValueError("Fetched vendor page does not contain enough topic-specific terms.")
        return page

    return fetch


def _parse_timestamp(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _last_idea_check_times(audit_log):
    latest = {}
    for record in audit_log["events"]:
        event = record["event"]
        if event.get("event_type") in {
            "idea_source_verification_failed",
            "idea_source_reverification_passed",
        }:
            # A retryable failure that left a validated record unchanged must
            # not start its 30-day successful-validation cooldown.
            if (
                event.get("event_type") == "idea_source_verification_failed"
                and event.get("status_preserved_after_retryable_failure") is True
            ):
                continue
            timestamp = _parse_timestamp(event.get("checked_at"))
        elif (
            event.get("event_type") == "idea_status_transition"
            and event.get("to_status") in {"needs_sources", "held", "validated"}
        ):
            timestamp = _parse_timestamp(event.get("changed_at"))
        else:
            continue
        idea_id = event.get("idea_id")
        if isinstance(idea_id, str) and timestamp is not None:
            if idea_id not in latest or timestamp > latest[idea_id]:
                latest[idea_id] = timestamp
    return latest


def _last_idea_retryability(audit_log):
    """Return whether each idea's latest failed check was transient/retryable.

    Missing classification is treated as retryable so an unknown fetch failure
    cannot lock a new idea out of verification for a full week.
    """
    latest = {}
    for record in audit_log.get("events", []):
        event = record.get("event", {})
        if event.get("event_type") != "idea_source_verification_failed":
            continue
        idea_id = event.get("idea_id")
        timestamp = _parse_timestamp(event.get("checked_at"))
        if not isinstance(idea_id, str) or timestamp is None:
            continue
        failures = event.get("failures", [])
        retryable = (
            not isinstance(failures, list)
            or not failures
            or any(
                not isinstance(failure, dict)
                or failure.get("retryable", True) is True
                for failure in failures
            )
            or int(event.get("retryable_failures", 0) or 0) > 0
        )
        previous = latest.get(idea_id)
        if previous is None or timestamp >= previous[0]:
            latest[idea_id] = (timestamp, retryable)
    return {idea_id: value[1] for idea_id, value in latest.items()}


def _has_community_official_source(idea):
    """Force a recheck when a saved 'official' URL is actually community content."""
    for url in idea.get("official_source_urls", []):
        if not isinstance(url, str):
            continue
        segments = {
            segment.casefold()
            for segment in urlparse(url).path.split("/")
            if segment
        }
        if segments & COMMUNITY_PATH_SEGMENTS:
            return True
    return False


def _eligible_ideas(catalog, last_checked, now, retryable_failures=None):
    # New and unverified ideas must not be starved by repeated checks of
    # already-validated candidates. Successful validations are rechecked
    # periodically; failed/held candidates retain the shorter retry cooldown.
    # Known non-authoritative saved sources bypass the successful recheck cooldown.
    priority = {"proposed": 0, "needs_sources": 1, "held": 2, "validated": 3}
    eligible = []
    skipped_recent_failures = 0
    skipped_recent_reverifications = 0

    for idea in catalog["ideas"]:
        status = idea.get("status")
        if status not in priority:
            continue
        last_time = last_checked.get(idea.get("idea_id"))

        if status in {"held", "needs_sources"} and last_time:
            is_retryable = (retryable_failures or {}).get(idea.get("idea_id"), True)
            cooldown = TRANSIENT_RETRY_AFTER if is_retryable else FAILED_RETRY_AFTER
            if now - last_time < cooldown:
                skipped_recent_failures += 1
                continue
        if (
            status == "validated"
            and last_time
            and now - last_time < VALIDATED_RECHECK_AFTER
            and not _has_community_official_source(idea)
        ):
            skipped_recent_reverifications += 1
            continue
        eligible.append(idea)

    eligible.sort(key=lambda idea: (
        priority[idea["status"]],
        idea.get("discovered_at", ""),
        idea.get("idea_id", ""),
    ))
    return eligible, skipped_recent_failures, skipped_recent_reverifications


def _report_has_retryable_failures(report):
    """Unknown or explicitly transient failures must not demote validated ideas."""
    failures = report.get("failures", [])
    return any(
        not isinstance(failure, dict) or failure.get("retryable", True) is True
        for failure in failures
    )


def run_verification_pass(
    catalog_path=CATALOG_PATH,
    audit_path=AUDIT_PATH,
    fetcher=None,
    checked_at=None,
):
    """Validate or revalidate up to 60 ideas; persist only catalogue and audit state."""
    catalog = load_catalog(catalog_path)
    audit_log = load_audit_log(audit_path)
    trusted_domains = _trusted_vendor_domains()
    stamp = checked_at or datetime.now(timezone.utc).isoformat()
    now = _parse_timestamp(stamp)
    if now is None:
        raise ValueError("A valid verification timestamp is required.")

    if fetcher is None:
        from src.official_sources import fetch_official_page
        page_fetcher = fetch_official_page
    else:
        page_fetcher = fetcher

    checked = validated = awaiting_sources = rejected_candidates = 0
    events = []
    eligible, skipped_recent_failures, skipped_recent_reverifications = _eligible_ideas(
        catalog,
        _last_idea_check_times(audit_log),
        now,
        _last_idea_retryability(audit_log),
    )

    for idea in eligible[:MAX_IDEAS_PER_PASS]:
        checked += 1
        report = verify_idea_vendor_sources(
            idea,
            trusted_domains,
            fetcher=_relevance_checked_fetcher(idea, page_fetcher),
        )

        if report["passed"]:
            if idea["status"] == "validated":
                events.append({
                    "event_type": "idea_source_reverification_passed",
                    "idea_id": idea["idea_id"],
                    "checked_at": report["checked_at"],
                    "official_source_urls": list(report["official_source_urls"]),
                })
                validated += 1
                continue

            updated = catalog
            if idea["status"] == "proposed":
                updated, needs_event = transition_idea_status(
                    updated, idea["idea_id"], "needs_sources",
                    "Candidate matched a trusted vendor root; fetched page is undergoing official-source validation.",
                    stamp,
                )
                events.append(needs_event)
            current_idea = next(item for item in updated["ideas"] if item["idea_id"] == idea["idea_id"])
            current_idea["official_source_urls"] = list(report["official_source_urls"])
            updated, validated_event = transition_idea_status(
                updated, idea["idea_id"], "validated",
                "Fetched HTTPS page matched a curated vendor root, identified the vendor, matched multiple topic terms, and passed pricing-content checks.",
                stamp,
                source_validation={
                    "passed": True,
                    "official_source_urls": list(report["official_source_urls"]),
                    "checked_at": report["checked_at"],
                },
            )
            catalog = updated
            events.append(validated_event)
            validated += 1
        else:
            rejected_candidates += len(report["failures"])
            retryable_failure = _report_has_retryable_failures(report)
            if idea["status"] in {"proposed", "held", "validated"}:
                # A timeout, DNS failure, rate limit, or unknown fetch error is
                # not evidence that a previously validated idea became invalid.
                preserve_validated = idea["status"] == "validated" and retryable_failure
                if not preserve_validated:
                    next_status = "held" if idea["status"] == "validated" else "needs_sources"
                    catalog, transition_event = transition_idea_status(
                        catalog, idea["idea_id"], next_status,
                        "Previous source check did not meet the current authoritative vendor-source policy.",
                        stamp,
                    )
                    events.append(transition_event)
            awaiting_sources += 1
            events.append({
                "event_type": "idea_source_verification_failed",
                "idea_id": idea["idea_id"],
                "checked_at": stamp,
                "failures": report["failures"][:10],
                "retryable_failures": sum(
                    1 for failure in report["failures"]
                    if isinstance(failure, dict) and failure.get("retryable", True)
                ),
                "status_preserved_after_retryable_failure": (
                    idea["status"] == "validated" and retryable_failure
                ),
            })

    save_catalog(catalog, catalog_path)
    if events:
        append_audit_events(events, audit_path)

    return {
        "ideas_checked": checked,
        "ideas_validated": validated,
        "ideas_awaiting_sources": awaiting_sources,
        "ideas_skipped_recent_failures": skipped_recent_failures,
        "ideas_skipped_recent_reverifications": skipped_recent_reverifications,
        "candidate_failures": rejected_candidates,
        "catalogue_size": len(catalog["ideas"]),
        "audit_events_added": len(events),
        "article_jobs_created": 0,
        "article_queue_written": False,
        "paid_model_calls": 0,
        "wordpress_actions": 0,
    }


def main():
    result = run_verification_pass()
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
