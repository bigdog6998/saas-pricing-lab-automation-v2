from src.topic_idea_catalog import save_catalog, load_catalog
from src.topic_idea_audit import verify_audit_log
from scripts.verify_topic_ideas import run_verification_pass


def _idea(url="https://www.hubspot.com/pricing", status="proposed"):
    return {
        "idea_id": "hubspot-crm-pricing-123456789abc",
        "title": "HubSpot CRM Customer Relationship Management Pricing and Plans",
        "primary_keyword": "hubspot crm customer relationship management pricing",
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
            "Starter costs $20 per user per month. Review available customer relationship management features."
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


def test_runner_demotes_previously_validated_community_page(tmp_path):
    from src.topic_idea_audit import append_audit_event

    catalog_path = tmp_path / "catalog.json"
    audit_path = tmp_path / "audit.json"
    community_url = "https://learn.microsoft.com/en-us/answers/questions/123/mau-billing"
    idea = _idea(community_url, status="validated")
    idea["idea_id"] = "hubspot-crm-pricing-123456789abc"
    idea["official_source_urls"] = [community_url]
    save_catalog({"version": 1, "ideas": [idea]}, catalog_path)
    append_audit_event({
        "event_type": "idea_status_transition",
        "idea_id": idea["idea_id"],
        "from_status": "needs_sources",
        "to_status": "validated",
        "reason": "previous check",
        "changed_at": "2026-12-25T11:00:00Z",
    }, audit_path)

    result = run_verification_pass(
        catalog_path, audit_path, fetcher=_fetch,
        checked_at="2026-12-25T12:00:00Z",
    )
    saved = load_catalog(catalog_path)
    assert result["ideas_checked"] == 1
    assert result["ideas_validated"] == 0
    assert saved["ideas"][0]["status"] == "held"
    assert saved["ideas"][0]["official_source_urls"] == [community_url]
    assert result["article_queue_written"] is False
    assert len(verify_audit_log(audit_path)["events"]) == 3


def test_runner_accepts_quickbooks_product_alias_on_intuit_vendor_domain(tmp_path):
    catalog_path = tmp_path / "catalog.json"
    audit_path = tmp_path / "audit.json"
    url = "https://quickbooks.intuit.com/r/accounting/accounting-software-cost/"
    idea = _idea(url)
    idea["idea_id"] = "quickbooks-accounting-pricing-123456789abc"
    idea["title"] = "QuickBooks Accounting Software Pricing and Costs"
    idea["primary_keyword"] = "quickbooks accounting software pricing"
    idea["category"] = "finance-operations"
    save_catalog({"version": 1, "ideas": [idea]}, catalog_path)

    def quickbooks_fetch(source_url, approved_domains):
        return {
            "source_url": source_url,
            "checked_at": "2026-12-25T12:00:00Z",
            "content": (
                "QuickBooks accounting software pricing includes monthly and "
                "annual plans for small business accounting. Starter costs "
                "$35 per month. Review billing options, costs, and included accounting features."
            ),
        }

    result = run_verification_pass(
        catalog_path, audit_path, fetcher=quickbooks_fetch,
        checked_at="2026-12-25T12:00:00Z",
    )
    saved = load_catalog(catalog_path)
    assert result["ideas_validated"] == 1
    assert saved["ideas"][0]["status"] == "validated"
    assert saved["ideas"][0]["official_source_urls"] == [url]



def test_runner_accepts_multiword_new_relic_vendor_alias(tmp_path):
    catalog_path = tmp_path / "catalog.json"
    audit_path = tmp_path / "audit.json"
    url = "https://docs.newrelic.com/docs/licenses/license-information/product-definitions/new-relic-one-pricing-definitions/"
    idea = _idea(url)
    idea["idea_id"] = "new-relic-usage-based-pricing-123456789abc"
    idea["title"] = "New Relic usage-based pricing definitions"
    idea["primary_keyword"] = "New Relic usage based pricing definitions"
    idea["category"] = "analytics-data"
    save_catalog({"version": 1, "ideas": [idea]}, catalog_path)

    def new_relic_fetch(source_url, approved_domains):
        return {
            "source_url": source_url,
            "checked_at": "2026-12-28T20:00:00Z",
            "content": (
                "New Relic usage-based pricing definitions describe the platform. "
                "Plans include monthly billing. Usage costs $0.30 per GB per month, "
                "and a free plan is available for eligible users."
            ),
        }

    result = run_verification_pass(
        catalog_path, audit_path, fetcher=new_relic_fetch,
        checked_at="2026-12-28T20:00:00Z",
    )

    saved = load_catalog(catalog_path)
    assert result["ideas_checked"] == 1
    assert result["ideas_validated"] == 1
    assert saved["ideas"][0]["status"] == "validated"
    assert saved["ideas"][0]["official_source_urls"] == [url]
