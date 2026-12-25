"""Run a bounded, keyless pass that validates only trusted vendor pricing pages.

This workflow updates the idea catalogue and audit log only. It does not build
article jobs, modify the article queue, call a model, or contact WordPress.
"""
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from src.approved_sources import KNOWN_VENDOR_PUBLISHER_DOMAINS
from src.official_sources import normalize_hostname
from src.topic_idea_audit import append_audit_event
from src.topic_idea_catalog import load_catalog, save_catalog
from src.topic_idea_lifecycle import transition_idea_status
from src.topic_idea_verification import verify_idea_vendor_sources


CATALOG_PATH = Path("data/topic_ideas.json")
AUDIT_PATH = Path("data/topic_idea_audit.json")
MAX_IDEAS_PER_PASS = 30
GENERIC_TERMS = {
    "saas", "software", "pricing", "price", "prices", "plan", "plans",
    "cost", "costs", "compare", "comparison", "best", "guide", "2026", "2027",
}


def _trusted_vendor_domains():
    """Build roots only from the repository's curated vendor-publisher registry."""
    roots = sorted({
        normalize_hostname(domain)
        for domain in KNOWN_VENDOR_PUBLISHER_DOMAINS
    })
    return {domain: domain for domain in roots}


def _topic_terms(idea):
    words = re.findall(
        r"[a-z0-9]+",
        (idea.get("title", "") + " " + idea.get("primary_keyword", "")).casefold(),
    )
    return {word for word in words if len(word) >= 3 and word not in GENERIC_TERMS}


def _relevance_checked_fetcher(idea, fetcher):
    terms = _topic_terms(idea)

    def fetch(url, approved_domains):
        page = fetcher(url, approved_domains)
        content = page.get("content", "")
        lowered = content.casefold() if isinstance(content, str) else ""
        if not terms or not any(term in lowered for term in terms):
            raise ValueError("Fetched vendor page does not contain a meaningful topic term.")
        return page

    return fetch


def run_verification_pass(
    catalog_path=CATALOG_PATH,
    audit_path=AUDIT_PATH,
    fetcher=None,
    checked_at=None,
):
    """Validate up to 30 eligible ideas; persist only catalogue and audit state."""
    catalog = load_catalog(catalog_path)
    trusted_domains = _trusted_vendor_domains()
    stamp = checked_at or datetime.now(timezone.utc).isoformat()
    if not isinstance(stamp, str) or not stamp.strip():
        raise ValueError("A verification timestamp is required.")

    checked = 0
    validated = 0
    awaiting_sources = 0
    rejected_candidates = 0
    events = []

    for idea in catalog["ideas"]:
        if checked >= MAX_IDEAS_PER_PASS:
            break
        if idea["status"] not in {"proposed", "needs_sources", "held"}:
            continue
        checked += 1
        report = verify_idea_vendor_sources(
            idea,
            trusted_domains,
            fetcher=_relevance_checked_fetcher(idea, fetcher)
            if fetcher is not None else _relevance_checked_fetcher(
                idea,
                __import__("src.official_sources", fromlist=["fetch_official_page"]).fetch_official_page,
            ),
        )

        if report["passed"]:
            updated = catalog
            if idea["status"] == "proposed":
                updated, needs_event = transition_idea_status(
                    updated,
                    idea["idea_id"],
                    "needs_sources",
                    "Candidate matched a trusted vendor root; fetched page is undergoing official-source validation.",
                    stamp,
                )
                events.append(needs_event)
            current_idea = next(
                item for item in updated["ideas"]
                if item["idea_id"] == idea["idea_id"]
            )
            current_idea["official_source_urls"] = list(report["official_source_urls"])
            updated, validated_event = transition_idea_status(
                updated,
                idea["idea_id"],
                "validated",
                "Fetched HTTPS page matched a curated vendor root and passed pricing and topic-relevance checks.",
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
            if idea["status"] == "proposed":
                catalog, needs_event = transition_idea_status(
                    catalog,
                    idea["idea_id"],
                    "needs_sources",
                    "Search lead is not yet verified against a trusted official vendor pricing page.",
                    stamp,
                )
                events.append(needs_event)
            elif idea["status"] == "held":
                catalog, needs_event = transition_idea_status(
                    catalog,
                    idea["idea_id"],
                    "needs_sources",
                    "Held idea returned to source review; official vendor evidence is still required.",
                    stamp,
                )
                events.append(needs_event)
            awaiting_sources += 1
            events.append({
                "event_type": "idea_source_verification_failed",
                "idea_id": idea["idea_id"],
                "checked_at": stamp,
                "failures": report["failures"][:10],
            })

    save_catalog(catalog, catalog_path)
    for event in events:
        append_audit_event(event, audit_path)

    return {
        "ideas_checked": checked,
        "ideas_validated": validated,
        "ideas_awaiting_sources": awaiting_sources,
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
