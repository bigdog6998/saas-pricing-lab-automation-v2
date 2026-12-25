"""Controlled conversion of a source-verified idea into a queue proposal."""
from copy import deepcopy
from urllib.parse import urlparse

from .official_sources import normalize_hostname
from .job_runner import validate_article_job
from .topic_idea_lifecycle import transition_idea_status
from .topic_queue_replenishment import replenish_queue


DEFAULT_WORD_TARGET = 800


def promote_verified_idea(catalog, idea_id, source_report, trusted_vendor_domains,
                          research_prompt, current_jobs, topics, progress,
                          target_size=35):
    """Validate, build, and propose one article job without writing queue state.

    source_report must come from verify_idea_vendor_sources. Trusted vendor
    roots are supplied separately and are never derived from search results.
    """
    if not isinstance(trusted_vendor_domains, dict) or not trusted_vendor_domains:
        raise ValueError("Trusted vendor-domain mapping is required.")
    if not isinstance(research_prompt, str) or not research_prompt.strip() or len(research_prompt) > 5000:
        raise ValueError("A bounded research prompt is required.")
    if not isinstance(source_report, dict):
        raise ValueError("A source-verification report is required.")
    required_report_fields = {"passed", "official_source_urls", "checked_at", "results", "failures"}
    if set(source_report) != required_report_fields:
        raise ValueError("Source-verification report has an invalid structure.")
    if source_report["passed"] is not True or source_report["failures"]:
        raise ValueError("Official vendor-source verification did not pass.")
    urls = source_report["official_source_urls"]
    results = source_report["results"]
    if not isinstance(urls, list) or not urls or len(urls) > 10 or len(results) != len(urls):
        raise ValueError("At least one bounded official vendor source is required.")
    if not isinstance(source_report["checked_at"], str) or not source_report["checked_at"].strip():
        raise ValueError("Source-verification timestamp is missing.")

    current = deepcopy(catalog)
    matches = [item for item in current.get("ideas", []) if item.get("idea_id") == idea_id]
    if len(matches) != 1:
        raise ValueError("The requested idea does not exist exactly once.")
    idea = matches[0]
    if idea["status"] not in {"needs_sources", "held", "validated"}:
        raise ValueError("Only source-pending or validated ideas can be promoted.")

    trusted_roots = {normalize_hostname(domain) for domain in trusted_vendor_domains.values()}
    approved_domains = set()
    vendor_domains = set()
    for url, result in zip(urls, results):
        parsed = urlparse(url)
        if parsed.scheme != "https" or not parsed.hostname:
            raise ValueError("Verified source URL is not a safe HTTPS URL.")
        host = normalize_hostname(parsed.hostname)
        vendor_root = normalize_hostname(result.get("vendor_domain", ""))
        if vendor_root not in trusted_roots or not (host == vendor_root or host.endswith("." + vendor_root)):
            raise ValueError("Verified source is outside the trusted vendor-domain mapping.")
        if result.get("source_url") != url or not result.get("content_sha256") or not result.get("pricing_signals"):
            raise ValueError("Verified source evidence is incomplete.")
        approved_domains.add(host)
        approved_domains.add(vendor_root)
        vendor_domains.add(vendor_root)

    idea["official_source_urls"] = list(urls)
    if idea["status"] != "validated":
        current, validated_event = transition_idea_status(
            current, idea_id, "validated",
            "Official vendor pages were fetched and checked against trusted vendor roots.",
            source_report["checked_at"],
            source_validation={
                "passed": True,
                "official_source_urls": list(urls),
                "checked_at": source_report["checked_at"],
            },
        )
    else:
        validated_event = None

    selected = next(item for item in current["ideas"] if item["idea_id"] == idea_id)
    job = validate_article_job({
        "topic_id": selected["idea_id"],
        "title": selected["title"],
        "research_prompt": research_prompt.strip(),
        "source_url": urls[0],
        "approved_domains": sorted(approved_domains),
        "vendor_domains": sorted(vendor_domains),
        "additional_source_urls": urls[1:],
        "primary_keyword": selected["primary_keyword"],
        "word_target": DEFAULT_WORD_TARGET,
    })
    proposal = replenish_queue(
        current_jobs, [job], topics, progress, target_size=target_size
    )
    events = [validated_event] if validated_event else []
    if selected["idea_id"] in proposal["added"]:
        current, queued_event = transition_idea_status(
            current, idea_id, "queued",
            "Validated article job was accepted into the bounded queue proposal.",
            source_report["checked_at"],
        )
        events.append(queued_event)
    return {
        "catalog": current,
        "queue_proposal": proposal,
        "events": events,
        "promoted": idea_id in proposal["added"],
    }
