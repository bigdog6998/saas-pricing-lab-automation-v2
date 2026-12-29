import json

from scripts.free_vendor_source_repair import (
    _candidate_urls,
    _recent_searches,
    run_repair_batch,
    vendor_roots_for_idea,
)


class FakeSearch:
    def __init__(self, results):
        self.results = results
        self.calls = []

    def text(self, query, **kwargs):
        self.calls.append((query, kwargs))
        return self.results


def test_vendor_root_matching_requires_one_curated_brand():
    assert vendor_roots_for_idea({
        "title": "HubSpot Marketing Hub pricing plans",
        "primary_keyword": "hubspot pricing per seat",
    }) == ["hubspot.com"]
    assert vendor_roots_for_idea({
        "title": "Live chat software pricing comparison",
        "primary_keyword": "live chat software cost",
    }) == []


def test_search_candidates_must_be_on_expected_vendor_domain():
    searcher = FakeSearch([
        {"href": "https://g2.com/categories/crm/pricing"},
        {"href": "https://www.hubspot.com/pricing"},
    ])
    urls, diagnostics = _candidate_urls(searcher, {
        "title": "HubSpot CRM pricing plans",
        "primary_keyword": "hubspot pricing",
    }, "hubspot.com")
    assert urls == ["https://www.hubspot.com/pricing"]
    assert diagnostics


def test_official_pricing_paths_are_probed_when_search_has_no_results():
    searcher = FakeSearch([])
    urls, diagnostics = _candidate_urls(searcher, {
        "title": "HubSpot Marketing Hub pricing plans",
        "primary_keyword": "hubspot pricing",
    }, "hubspot.com")
    assert urls == [
        "https://hubspot.com/pricing",
        "https://hubspot.com/plans",
        "https://hubspot.com/pricing-and-packaging",
    ]
    assert diagnostics
    assert len(searcher.calls) == 10


def test_recent_search_history_is_read_from_append_only_audit():
    audit = {"events": [{"event": {
        "event_type": "idea_free_vendor_pricing_search",
        "idea_id": "idea-1",
        "searched_at": "2026-12-28T00:00:00Z",
    }}]}
    recent = _recent_searches(audit, None)
    assert "idea-1" in recent


def test_batch_promotes_only_after_deterministic_page_verification(tmp_path):
    catalog_path = tmp_path / "ideas.json"
    audit_path = tmp_path / "audit.json"
    output_path = tmp_path / "report.json"
    idea = {
        "idea_id": "hubspot-pricing-idea1",
        "title": "HubSpot Marketing Hub pricing plans",
        "primary_keyword": "hubspot pricing plans per user",
        "category": "marketing-automation",
        "discovered_at": "2026-12-27T00:00:00Z",
        "status": "needs_sources",
        "candidate_source_urls": ["https://g2.com/categories/marketing-automation/pricing"],
        "official_source_urls": [],
        "status_reason": "Needs official vendor source.",
    }
    catalog_path.write_text(json.dumps({"version": 1, "ideas": [idea]}))
    audit_path.write_text(json.dumps({"version": 1, "events": []}))
    searcher = FakeSearch([{"href": "https://www.hubspot.com/pricing"}])

    def fetcher(url, approved_domains):
        return {
            "source_url": url,
            "checked_at": "2026-12-28T00:00:00Z",
            "content": (
                "HubSpot pricing plans. Marketing Hub Starter plan costs $20 per seat "
                "per month. Professional plan costs $890 per month. Enterprise plan "
                "pricing is available by quote. Billing options and plan features."
            ),
        }

    result = run_repair_batch(
        1, catalog_path, audit_path, output_path,
        searcher=searcher, fetcher=fetcher, checked_at="2026-12-28T00:00:00Z",
    )
    saved = json.loads(catalog_path.read_text())
    assert result["ideas_validated"] == 1
    assert saved["ideas"][0]["status"] == "validated"
    assert saved["ideas"][0]["official_source_urls"] == ["https://www.hubspot.com/pricing"]
    assert result["paid_model_calls"] == 0
    assert result["wordpress_actions"] == 0


def test_search_failure_never_removes_or_rejects_idea(tmp_path):
    catalog_path = tmp_path / "ideas.json"
    audit_path = tmp_path / "audit.json"
    output_path = tmp_path / "report.json"
    idea = {
        "idea_id": "hubspot-pricing-idea1",
        "title": "HubSpot Marketing Hub pricing plans",
        "primary_keyword": "hubspot pricing plans per user",
        "category": "marketing-automation",
        "discovered_at": "2026-12-27T00:00:00Z",
        "status": "needs_sources",
        "candidate_source_urls": [],
        "official_source_urls": [],
        "status_reason": "Needs official vendor source.",
    }
    catalog_path.write_text(json.dumps({"version": 1, "ideas": [idea]}))
    audit_path.write_text(json.dumps({"version": 1, "events": []}))

    class BrokenSearch:
        def text(self, *args, **kwargs):
            raise RuntimeError("temporary search backend error")

    result = run_repair_batch(
        1, catalog_path, audit_path, output_path,
        searcher=BrokenSearch(), fetcher=lambda *args: {},
        checked_at="2026-12-28T00:00:00Z",
    )
    saved = json.loads(catalog_path.read_text())
    assert result["ideas_not_validated"] == 1
    assert saved["ideas"][0]["status"] == "needs_sources"
    assert result["paid_model_calls"] == 0


def test_search_candidates_accept_generator_results():
    class GeneratorSearch:
        def text(self, query, **kwargs):
            yield {"href": "https://www.hubspot.com/pricing"}

    urls, diagnostics = _candidate_urls(GeneratorSearch(), {
        "title": "HubSpot CRM pricing plans",
        "primary_keyword": "hubspot pricing",
    }, "hubspot.com")
    assert urls == ["https://www.hubspot.com/pricing"]
    assert diagnostics[0]["status"] == "ok"


def test_retryable_searches_use_short_cooldown_and_permanent_misses_use_long():
    from datetime import datetime, timedelta, timezone
    from scripts.free_vendor_source_repair import (
        ERROR_RETRY_COOLDOWN, SEARCH_COOLDOWN, _recent_searches,
    )

    audit = {"events": [
        {"event": {
            "event_type": "idea_free_vendor_pricing_search",
            "idea_id": "retry-me",
            "searched_at": "2026-12-28T00:00:00Z",
            "retryable": True,
        }},
        {"event": {"event_type": "idea_free_vendor_pricing_search",
            "idea_id": "wait-a-week",
            "searched_at": "2026-12-28T00:00:00Z",
            "retryable": False,
        }},
    ]}
    recent = _recent_searches(audit, None)
    assert recent["retry-me"][1] is True
    assert recent["wait-a-week"][1] is False
    assert ERROR_RETRY_COOLDOWN < SEARCH_COOLDOWN
