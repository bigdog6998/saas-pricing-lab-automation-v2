"""Read-only preflight audit for potentially unusable topic ideas.

This command never fetches URLs, changes catalogue state, appends audit events,
deletes ideas, creates article jobs, or calls paid models. It identifies only
deterministic policy mismatches and routes all ambiguous cases to review.
"""
import json
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

from src.approved_sources import KNOWN_VENDOR_PUBLISHER_DOMAINS
from src.topic_idea_catalog import load_catalog
from src.topic_idea_verification import idea_has_pricing_intent, is_non_pricing_source_url


CATALOG_PATH = Path("data/topic_ideas.json")
REPORT_PATH = Path("artifacts/topic_idea_cleanup_preflight.json")


def audit_catalog(catalog_path=CATALOG_PATH):
    catalog = load_catalog(catalog_path)
    known_roots = tuple(
        str(domain).lower().removeprefix("www.").rstrip(".")
        for domain in KNOWN_VENDOR_PUBLISHER_DOMAINS
    )
    records = []
    counts = Counter()

    for idea in catalog["ideas"]:
        urls = list(idea.get("candidate_source_urls", []))
        urls += list(idea.get("official_source_urls", []))
        reasons = []
        if not idea_has_pricing_intent(idea):
            reasons.append("primary_keyword_does_not_meet_pricing_intent_policy")

        if not urls:
            classification = "needs_source_discovery"
            reasons.append("no_candidate_or_official_source_urls")
        else:
            structurally_eligible = []
            for url in urls:
                parsed = urlparse(url)
                host = (parsed.hostname or "").lower().removeprefix("www.").rstrip(".")
                trusted = any(host == root or host.endswith("." + root) for root in known_roots)
                if is_non_pricing_source_url(url):
                    reasons.append("community_or_non_authoritative_url")
                elif not trusted:
                    reasons.append("url_not_on_curated_vendor_domain")
                else:
                    structurally_eligible.append(url)

            if structurally_eligible and not reasons:
                classification = "requires_live_source_verification"
            elif structurally_eligible:
                classification = "mixed_signals_requires_review"
            else:
                classification = "all_saved_urls_fail_structural_preflight"

        counts[classification] += 1
        records.append({
            "idea_id": idea["idea_id"],
            "title": idea["title"],
            "status": idea["status"],
            "classification": classification,
            "reasons": sorted(set(reasons)),
            "candidate_source_urls": list(idea.get("candidate_source_urls", [])),
            "official_source_urls": list(idea.get("official_source_urls", [])),
            "deletion_authorized": False,
        })

    return {
        "catalogue_size": len(records),
        "classification_counts": dict(sorted(counts.items())),
        "records": records,
        "read_only": True,
        "url_fetches": 0,
        "catalogue_writes": 0,
        "audit_log_writes": 0,
        "deletions": 0,
        "article_jobs_created": 0,
        "paid_model_calls": 0,
        "wordpress_actions": 0,
    }


def main():
    report = audit_catalog()
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, indent=2) + "\\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "records"}, indent=2))


if __name__ == "__main__":
    main()
