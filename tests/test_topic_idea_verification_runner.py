from src.topic_idea_catalog import save_catalog, load_catalog
from src.topic_idea_audit import verify_audit_log
from scripts.verify_topic_ideas import run_verification_pass


def _idea(url="https://www.hubspot.com/pricing", status="proposed"):
    return {
        "idea_id": "hubspot-crm-pricing-123456789abc",
        "title": "HubSpot CRM Pricing and Plans",
        "primary_keyword": "hubspot crm pricing",
        "category": "crm-sales",
        "discovered_at": "2026-12-25T00:00:00Z",
        "status": status,
        "candidate_source_urls": [url],
        "official_source_urls": [],
        "status_reason": "unverified",
    }


def _fetch(url, approved_domains):
    return {
        "source_url": url,
        "checked_at": "2026-12-25T12:00:00Z",
        "content": (
            "HubSpot CRM pricing plans include monthly and annual billing. "
            "Review available customer relationship management features."
        ),
    }


def test_runner_validates_official_vendor_page_and_keeps_queue_inert(tmp_path):
    catalog_path = tmp_path / "catalog.json"
    audit_path = tmp_path / "audit.json"
    save_catalog({"version": 1, "ideas": [_idea()]}, catalog_path)

    result = run_verification_pass(
        catalog_path, audit_path, fetcher=_fetch,
        checked_at="2026-12-25T12:00:00Z",
    )

    saved = load_catalog(catalog_path)
    assert result["ideas_checked"] == 1
    assert result["ideas_validated"] == 1
    assert saved["ideas"][0]["status"] == "validated"
    assert saved["ideas"][0]["official_source_urls"] == ["https://www.hubspot.com/pricing"]
    assert result["article_jobs_created"] == 0
    assert result["article_queue_written"] is False
    assert result["paid_model_calls"] == 0
    assert result["wordpress_actions"] == 0
    assert len(verify_audit_log(audit_path)["events"]) == 2


def test_runner_does_not_promote_third_party_pages_to_official_sources(tmp_path):
    catalog_path = tmp_path / "catalog.json"
    audit_path = tmp_path / "audit.json"
    save_catalog(
        {"version": 1, "ideas": [_idea("https://www.g2.com/categories/crm/pricing")]},
        catalog_path,
    )

    result = run_verification_pass(
        catalog_path, audit_path, fetcher=_fetch,
        checked_at="2026-12-25T12:00:00Z",
    )

    saved = load_catalog(catalog_path)
    assert result["ideas_validated"] == 0
    assert saved["ideas"][0]["status"] == "needs_sources"
    assert saved["ideas"][0]["official_source_urls"] == []
    assert result["article_jobs_created"] == 0
    assert len(verify_audit_log(audit_path)["events"]) == 2


def test_runner_rejects_official_domain_page_without_topic_relevance(tmp_path):
    catalog_path = tmp_path / "catalog.json"
    audit_path = tmp_path / "audit.json"
    save_catalog({"version": 1, "ideas": [_idea()]}, catalog_path)

    def irrelevant_fetch(url, approved_domains):
        return {
            "source_url": url,
            "checked_at": "2026-12-25T12:00:00Z",
            "content": "Generic subscription pricing plans and monthly billing options.",
        }

    result = run_verification_pass(
        catalog_path, audit_path, fetcher=irrelevant_fetch,
        checked_at="2026-12-25T12:00:00Z",
    )
    saved = load_catalog(catalog_path)
    assert result["ideas_validated"] == 0
    assert saved["ideas"][0]["status"] == "needs_sources"
    assert saved["ideas"][0]["official_source_urls"] == []
