import json

from src import hubspot_source_preflight


def test_hubspot_source_preflight_requires_two_distinct_readable_pages(tmp_path):
    jobs_path = tmp_path / "jobs.json"
    jobs_path.write_text(json.dumps([{
        "topic_id": "hubspot-pricing",
        "source_url": "https://www.hubspot.com/pricing/suite",
        "approved_domains": ["hubspot.com", "knowledge.hubspot.com"],
        "additional_source_urls": [
            "https://www.hubspot.com/products/marketing",
            "https://www.hubspot.com/products/sales",
        ],
    }]), encoding="utf-8")

    def fake_fetch(url, domains):
        if url.endswith("/pricing/suite"):
            return {"source_url": url, "content": "JavaScript"}
        return {
            "source_url": url,
            "content": f"Official HubSpot pricing page for plan details and limits. {url}",
        }

    report = hubspot_source_preflight.audit_hubspot_sources(
        jobs_path=jobs_path,
        fetcher=fake_fetch,
    )

    assert report["status"] == "pass"
    assert report["accepted_count"] == 2
    assert report["paid_model_calls"] == 0
    assert report["wordpress_actions"] == 0
    assert [item["status"] for item in report["outcomes"]] == [
        "unusable", "accepted", "accepted"
    ]


def test_hubspot_source_preflight_fails_closed_when_only_one_page_is_readable(tmp_path):
    jobs_path = tmp_path / "jobs.json"
    jobs_path.write_text(json.dumps([{
        "topic_id": "hubspot-pricing",
        "source_url": "https://www.hubspot.com/pricing/suite",
        "approved_domains": ["hubspot.com"],
        "additional_source_urls": [
            "https://www.hubspot.com/products/marketing",
        ],
    }]), encoding="utf-8")

    def fake_fetch(url, domains):
        content = (
            "Official HubSpot pricing page with plan descriptions, costs, billing terms, "
            "and feature limits."
            if url.endswith("/pricing/suite") else "Enable JavaScript"
        )
        return {"source_url": url, "content": content}

    report = hubspot_source_preflight.audit_hubspot_sources(
        jobs_path=jobs_path,
        fetcher=fake_fetch,
    )

    assert report["status"] == "fail"
    assert report["accepted_count"] == 1
