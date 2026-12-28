"""No-cost fetchability check for the HubSpot pricing evidence used by live runs."""
import hashlib
import json
from pathlib import Path

from .official_sources import fetch_official_page
from .research_pipeline import source_content_quality_problem


DEFAULT_JOBS_PATH = Path("config/article_jobs.json")
TARGET_TOPIC_ID = "hubspot-pricing"
MINIMUM_READABLE_PAGES = 2


def audit_hubspot_sources(jobs_path=DEFAULT_JOBS_PATH, fetcher=None):
    """Fetch the configured HubSpot evidence URLs without Gemini or WordPress."""
    if fetcher is None:
        fetcher = fetch_official_page
    try:
        jobs = json.loads(Path(jobs_path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("Unable to read the configured article job queue.") from error
    if not isinstance(jobs, list):
        raise ValueError("The configured article job queue must be a list.")
    job = next(
        (item for item in jobs if isinstance(item, dict) and item.get("topic_id") == TARGET_TOPIC_ID),
        None,
    )
    if job is None:
        raise ValueError("The HubSpot pricing job is missing from the configured queue.")
    domains = job.get("approved_domains")
    if not isinstance(domains, list) or not domains:
        raise ValueError("The HubSpot pricing job has no approved source domains.")
    urls = [job.get("source_url"), *(job.get("additional_source_urls") or [])]
    if (
        not urls
        or len(urls) > 10
        or any(not isinstance(url, str) or not url.startswith("https://") for url in urls)
    ):
        raise ValueError("The HubSpot pricing job contains an invalid source URL list.")

    outcomes = []
    accepted = []
    seen_hashes = set()
    for url in urls:
        try:
            source = fetcher(url, domains)
        except Exception as error:
            outcomes.append({
                "url": url,
                "status": "fetch_failed",
                "error_type": type(error).__name__,
            })
            continue
        content = source.get("content") if isinstance(source, dict) else None
        problem = source_content_quality_problem(content)
        if problem:
            outcomes.append({
                "url": url,
                "status": "unusable",
                "reason": problem,
            })
            continue
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        if digest in seen_hashes:
            outcomes.append({"url": url, "status": "duplicate_content"})
            continue
        seen_hashes.add(digest)
        final_url = source.get("source_url", url)
        accepted.append({"url": final_url, "characters": len(content)})
        outcomes.append({
            "url": url,
            "status": "accepted",
            "characters": len(content),
        })

    return {
        "topic_id": TARGET_TOPIC_ID,
        "status": "pass" if len(accepted) >= MINIMUM_READABLE_PAGES else "fail",
        "minimum_readable_pages": MINIMUM_READABLE_PAGES,
        "accepted_count": len(accepted),
        "accepted_sources": accepted,
        "outcomes": outcomes,
        "paid_model_calls": 0,
        "wordpress_actions": 0,
    }


def main():
    report = audit_hubspot_sources()
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    if report["status"] != "pass":
        raise SystemExit(
            "HubSpot source preflight failed: fewer than two distinct readable official pages. "
            "No Gemini calls or WordPress actions were performed."
        )


if __name__ == "__main__":
    main()
