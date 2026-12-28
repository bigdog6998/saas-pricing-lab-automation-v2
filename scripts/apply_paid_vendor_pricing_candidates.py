"""Apply paid-search candidates through the existing deterministic verifier.

This job has no Gemini credentials. A search result never changes status unless
the official page is fetched and passes the normal vendor, topic, and pricing
evidence checks.
"""
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from src.approved_sources import KNOWN_VENDOR_PUBLISHER_DOMAINS
from src.official_sources import fetch_official_page, normalize_hostname
from src.topic_idea_audit import append_audit_events
from src.topic_idea_catalog import load_catalog, save_catalog
from src.topic_idea_lifecycle import transition_idea_status
from src.topic_idea_verification import verify_idea_vendor_sources
from src.source_discovery import validate_discovered_source_url
from scripts.paid_vendor_pricing_search import _vendor_roots_for_idea
from scripts.verify_topic_ideas import (
    _relevance_checked_fetcher,
    _vendor_root_for_url,
)

CATALOG_PATH = Path("data/topic_ideas.json")
AUDIT_PATH = Path("data/topic_idea_audit.json")
INPUT_PATH = Path("artifacts/paid_vendor_pricing_candidates.json")


def apply_candidates(input_path=INPUT_PATH, catalog_path=CATALOG_PATH,
                     audit_path=AUDIT_PATH, fetcher=None, checked_at=None):
    payload = json.loads(Path(input_path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        raise ValueError("Paid vendor candidate artifact has an invalid structure.")
    if len(payload["items"]) > 500:
        raise ValueError("Paid vendor candidate artifact exceeds the 500-topic limit.")

    catalog = load_catalog(catalog_path)
    by_id = {
        idea.get("idea_id"): idea
        for idea in catalog["ideas"]
        if isinstance(idea, dict) and isinstance(idea.get("idea_id"), str)
    }
    page_fetcher = fetcher or fetch_official_page
    stamp = checked_at or datetime.now(timezone.utc).isoformat()
    events = []
    checked = validated = failed = skipped = fetched = 0
    failures_by_reason = {}

    for item in payload["items"]:
        if not isinstance(item, dict):
            skipped += 1
            continue
        idea_id = item.get("idea_id")
        idea = by_id.get(idea_id)
        if idea is None or idea.get("status") != "needs_sources":
            skipped += 1
            continue

        roots = _vendor_roots_for_idea(idea)
        expected_root = item.get("vendor_root")
        if len(roots) != 1 or expected_root not in roots:
            skipped += 1
            events.append({
                "event_type": "idea_paid_vendor_pricing_search",
                "idea_id": idea_id,
                "searched_at": stamp,
                "outcome": "skipped_vendor_identity_changed",
                "candidate_urls": [],
            })
            continue

        checked += 1
        candidate_urls = item.get("candidate_urls", [])
        if not isinstance(candidate_urls, list):
            candidate_urls = []
        candidate_urls = [
            url for url in candidate_urls
            if isinstance(url, str) and url.strip()
        ][:3]

        verified = None
        item_failures = []
        for url in candidate_urls:
            try:
                parsed = validate_discovered_source_url(url)
                actual_root = _vendor_root_for_url(url)
                host = normalize_hostname(parsed.hostname or "")
                if actual_root != expected_root or not (
                    host == expected_root or host.endswith("." + expected_root)
                ):
                    raise ValueError("Candidate URL does not match the curated vendor root.")
                candidate_idea = dict(idea)
                candidate_idea["candidate_source_urls"] = [url]
                report = verify_idea_vendor_sources(
                    candidate_idea,
                    {expected_root: expected_root},
                    fetcher=_relevance_checked_fetcher(idea, page_fetcher),
                )
                fetched += len(report.get("results", [])) + len(report.get("failures", []))
                if report.get("passed") is True:
                    verified = report
                    break
                item_failures.extend(
                    failure.get("reason", "deterministic_verification_failed")
                    for failure in report.get("failures", [])
                    if isinstance(failure, dict)
                )
            except (TypeError, ValueError, OSError) as error:
                item_failures.append(str(error)[:180])

        if verified is not None:
            updated, needs_event = transition_idea_status(
                catalog,
                idea_id,
                "needs_sources",
                "Grounded official vendor pricing candidate is undergoing deterministic validation.",
                stamp,
            ) if idea.get("status") == "proposed" else (catalog, None)
            if needs_event:
                events.append(needs_event)
            current = next(x for x in updated["ideas"] if x.get("idea_id") == idea_id)
            current["official_source_urls"] = list(verified["official_source_urls"])
            catalog, transition_event = transition_idea_status(
                updated,
                idea_id,
                "validated",
                "Grounded search candidate was fetched from the curated vendor domain, identified the vendor, matched topic terms, and passed deterministic pricing-content checks.",
                stamp,
                source_validation={
                    "passed": True,
                    "official_source_urls": list(verified["official_source_urls"]),
                    "checked_at": verified["checked_at"],
                },
            )
            events.append(transition_event)
            validated += 1
            outcome = "validated"
        else:
            failed += 1
            for reason in item_failures or [item.get("outcome", "no_grounded_official_url")]:
                key = str(reason)[:180]
                failures_by_reason[key] = failures_by_reason.get(key, 0) + 1
            outcome = (
                "no_verified_candidate" if candidate_urls
                else item.get("outcome", "no_grounded_official_url")
            )

        events.append({
            "event_type": "idea_paid_vendor_pricing_search",
            "idea_id": idea_id,
            "searched_at": stamp,
            "vendor_root": expected_root,
            "candidate_urls": candidate_urls,
            "outcome": outcome,
            "failure_reasons": item_failures[:5],
            "model": str(item.get("model", ""))[:100],
        })

    save_catalog(catalog, catalog_path)
    if events:
        append_audit_events(events, audit_path)

    return {
        "ideas_received": len(payload["items"]),
        "ideas_checked": checked,
        "ideas_validated": validated,
        "ideas_not_validated": failed,
        "ideas_skipped_as_stale_or_changed": skipped,
        "candidate_pages_checked": fetched,
        "failures_by_reason": failures_by_reason,
        "catalogue_size": len(catalog["ideas"]),
        "paid_model_calls": int(payload.get("paid_model_calls", 0)),
        "article_jobs_created": 0,
        "wordpress_actions": 0,
    }


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default=str(INPUT_PATH))
    args = parser.parse_args()
    print(json.dumps(apply_candidates(input_path=args.input), indent=2))


if __name__ == "__main__":
    main()
