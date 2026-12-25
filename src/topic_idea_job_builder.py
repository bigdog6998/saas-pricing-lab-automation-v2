"""Convert only audited, validated vendor ideas into inert article-job candidates."""
import re
from urllib.parse import urlparse

from src.approved_sources import (
    KNOWN_VENDOR_PUBLISHER_DOMAINS,
    registrable_domain,
    vendor_brand_terms,
)
from src.job_runner import validate_article_job
from src.official_sources import normalize_hostname


COMMUNITY_PATH_SEGMENTS = {
    "answers", "community", "forum", "forums", "questions", "discussions",
    "q-and-a", "q&a",
}
GENERIC_TITLE_MARKS = ("...", "…", " | ")


def _latest_audited_status(audit_log):
    latest = {}
    if not isinstance(audit_log, dict) or not isinstance(audit_log.get("events"), list):
        raise ValueError("A verified topic-idea audit log is required.")
    for record in audit_log["events"]:
        event = record.get("event") if isinstance(record, dict) else None
        if not isinstance(event, dict):
            raise ValueError("The topic-idea audit log contains an invalid event.")
        if event.get("event_type") == "idea_status_transition":
            idea_id = event.get("idea_id")
            status = event.get("to_status")
            if isinstance(idea_id, str) and isinstance(status, str):
                latest[idea_id] = status
    return latest


def _job_from_idea(idea):
    title = idea["title"].strip()
    if any(mark in title for mark in GENERIC_TITLE_MARKS):
        raise ValueError("Search-result title is truncated or concatenated.")
    urls = idea.get("official_source_urls", [])
    if not isinstance(urls, list) or not urls:
        raise ValueError("Validated idea has no official source URLs.")
    if len(urls) > 10:
        raise ValueError("Validated idea has too many official source URLs.")

    approved_domains = set()
    vendor_domains = set()
    vendor_brand_sets = []
    for url in urls:
        parsed = urlparse(url)
        if parsed.scheme.lower() != "https" or not parsed.hostname:
            raise ValueError("Official source URL must use HTTPS.")
        path_segments = {part.casefold() for part in parsed.path.split("/") if part}
        if path_segments & COMMUNITY_PATH_SEGMENTS:
            raise ValueError("Community Q&A and forum pages cannot support article jobs.")
        host = normalize_hostname(parsed.hostname)
        root = registrable_domain(host)
        if root not in KNOWN_VENDOR_PUBLISHER_DOMAINS:
            raise ValueError("Official source is not in the curated vendor registry.")
        approved_domains.add(host)
        approved_domains.add(root)
        vendor_domains.add(root)
        vendor_brand_sets.append(vendor_brand_terms(root))

    idea_terms = set(re.findall(
        r"[a-z0-9]+",
        (title + " " + idea["primary_keyword"]).casefold(),
    ))
    if any(not aliases.intersection(idea_terms) for aliases in vendor_brand_sets):
        raise ValueError("The idea title or keyword does not identify its official vendor.")

    source_urls = list(dict.fromkeys(urls))
    prompt = (
        f"Prepare an evidence-led US buyer's pricing and licensing guide for {title}. "
        f"Category: {idea['category']}. Use the supplied official vendor page(s) "
        "as primary evidence. Extract publicly documented plan names, USD prices, "
        "billing frequency, per-user or per-seat basis, minimum commitments, free "
        "plan or trial terms, included feature and usage limits, add-ons, overage "
        "charges, discounts, and material conditions. Distinguish monthly billing "
        "from annual-billing monthly equivalents and state the actual commitment "
        "where published. Verify that displayed prices are US dollars; do not "
        "silently use another currency. Record the date checked. If a price, limit, "
        "or term is not clearly published, say it is not publicly specified rather "
        "than estimating. Do not invent comparisons, discounts, features, renewal "
        "terms, or usage estimates. Explain who each plan appears suited for using "
        "only supported differences. Include a concise buyer checklist and disclose "
        "important limitations, add-ons, and usage-based costs."
    )
    job = {
        "topic_id": idea["idea_id"],
        "title": title,
        "research_prompt": prompt,
        "source_url": source_urls[0],
        "additional_source_urls": source_urls[1:],
        "approved_domains": sorted(approved_domains),
        "vendor_domains": sorted(vendor_domains),
        "primary_keyword": idea["primary_keyword"],
        "word_target": 2200,
    }
    return validate_article_job(job)


def build_validated_article_jobs(catalog, audit_log):
    """Return runnable-schema candidates only for currently validated, audited ideas."""
    if not isinstance(catalog, dict) or not isinstance(catalog.get("ideas"), list):
        raise ValueError("A validated topic idea catalogue is required.")
    latest_status = _latest_audited_status(audit_log)
    jobs = []
    held = []
    for idea in catalog["ideas"]:
        if idea.get("status") != "validated":
            continue
        idea_id = idea.get("idea_id")
        if latest_status.get(idea_id) != "validated":
            held.append({"idea_id": idea_id, "reason": "missing_current_validated_audit_transition"})
            continue
        try:
            jobs.append(_job_from_idea(idea))
        except (TypeError, ValueError) as error:
            held.append({"idea_id": idea_id, "reason": str(error)[:240]})
    return jobs, held
