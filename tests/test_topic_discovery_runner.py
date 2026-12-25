import json

from scripts.discover_topic_ideas import run_discovery_batch


SEEDS = {
    "version": 1,
    "categories": [
        {"id": "crm-sales", "queries": ["CRM seat pricing", "CRM usage pricing"]},
        {"id": "analytics-data", "queries": ["analytics event pricing"]},
        {"id": "marketing", "queries": ["email marketing pricing"]},
        {"id": "buyer-guides", "queries": ["SaaS annual billing terms"]},
        {"id": "work-management", "queries": ["project management pricing"]},
        {"id": "vendor-pricing", "queries": ["vendor pricing changes"]},
        {"id": "ai-software", "queries": ["AI SaaS credit pricing"]},
        {"id": "commerce", "queries": ["commerce platform transaction fees"]},
        {"id": "security-compliance", "queries": ["security software pricing"]},
    ],
}


def test_discovery_batch_persists_cursor_catalogue_and_audit(tmp_path):
    calls = []
    def searcher(query):
        calls.append(query)
        return [{
            "title": "Acme CRM Pricing and Plans",
            "href": "https://acme.example/pricing",
            "body": "Untrusted snippet",
        }]

    result = run_discovery_batch(
        searcher, seeds=SEEDS,
        catalog_path=tmp_path / "ideas.json",
        audit_path=tmp_path / "audit.json",
        state_path=tmp_path / "state.json",
        discovered_at="2026-12-25T12:00:00Z",
    )
    assert len(calls) == 8
    assert result["queries_attempted"] == 8
    assert result["queries_succeeded"] == 8
    assert result["search_results_usable"] == 8
    assert result["ideas_added"] == 1
    assert result["candidate_conversion_rejections"] == 0
    assert result["search_result_samples"][0]["url"] == "https://acme.example/pricing"
    assert result["article_jobs_created"] == 0
    assert result["paid_model_calls"] == 0
    assert json.loads((tmp_path / "state.json").read_text())["cursor"] == 8
    assert len(json.loads((tmp_path / "ideas.json").read_text())["ideas"]) == 1
    audit = json.loads((tmp_path / "audit.json").read_text())
    assert len(audit["events"]) == 1


def test_discovery_pass_preserves_cursor_when_provider_returns_only_relative_redirects(tmp_path):
    calls = []

    def searcher(query):
        calls.append(query)
        return [{
            "title": "Accounting Software Pricing",
            "href": "/go/v1/opaque-search-redirect-token",
            "body": "Search snippet is not evidence.",
        }]

    result = run_discovery_batch(
        searcher, seeds=SEEDS,
        catalog_path=tmp_path / "ideas.json",
        audit_path=tmp_path / "audit.json",
        state_path=tmp_path / "state.json",
        discovered_at="2026-12-25T12:00:00Z",
    )

    assert len(calls) == 8
    assert result["queries_succeeded"] == 0
    assert result["all_queries_failed"] is True
    assert result["search_results_seen"] == 8
    assert result["search_results_usable"] == 0
    assert result["ideas_added"] == 0
    assert result["next_cursor"] == 0
    assert len(result["query_failures"]) == 8
    assert json.loads((tmp_path / "state.json").read_text())["cursor"] == 0


def test_discovery_retries_first_failed_query_instead_of_skipping_it(tmp_path):
    calls = []

    def searcher(query):
        calls.append(query)
        if len(calls) == 3:
            return [{"title": "Bad link", "href": "/go/v1/token"}]
        return [{
            "title": f"Vendor {len(calls)} CRM Pricing",
            "href": f"https://vendor-{len(calls)}.example/pricing",
        }]

    result = run_discovery_batch(
        searcher, seeds=SEEDS,
        catalog_path=tmp_path / "ideas.json",
        audit_path=tmp_path / "audit.json",
        state_path=tmp_path / "state.json",
        discovered_at="2026-12-25T12:00:00Z",
    )
    assert result["queries_succeeded"] == 7
    assert result["next_cursor"] == 2
    assert json.loads((tmp_path / "state.json").read_text())["cursor"] == 2
    assert result["query_failures"][0]["query"] == "analytics event pricing"


def test_discovery_pass_does_not_fail_when_search_provider_fails(tmp_path):
    def searcher(query):
        raise RuntimeError("temporary provider failure")

    result = run_discovery_batch(
        searcher, seeds=SEEDS,
        catalog_path=tmp_path / "ideas.json",
        audit_path=tmp_path / "audit.json",
        state_path=tmp_path / "state.json",
        discovered_at="2026-12-25T12:00:00Z",
    )
    assert result["ideas_added"] == 0
    assert len(result["query_failures"]) == 8
    assert result["queries_succeeded"] == 0
    assert result["all_queries_failed"] is True
    assert result["next_cursor"] == 0
    assert json.loads((tmp_path / "state.json").read_text())["cursor"] == 0


def test_result_cap_does_not_skip_unattempted_queries(tmp_path):
    calls = []

    def searcher(query):
        calls.append(query)
        index = len(calls)
        return [
            {
                "title": f"Vendor {index}-{item} Pricing Plans",
                "href": f"https://vendor-{index}-{item}.example/pricing",
            }
            for item in range(5)
        ]

    result = run_discovery_batch(
        searcher, seeds=SEEDS,
        catalog_path=tmp_path / "ideas.json",
        audit_path=tmp_path / "audit.json",
        state_path=tmp_path / "state.json",
        discovered_at="2026-12-25T12:00:00Z",
    )

    assert len(calls) == 6
    assert result["queries_attempted"] == 6
    assert result["queries_succeeded"] == 6
    assert result["search_results_seen"] == 30
    assert result["search_results_usable"] == 30
    assert result["next_cursor"] == 6
    assert json.loads((tmp_path / "state.json").read_text())["cursor"] == 6

    next_calls = []
    second = run_discovery_batch(
        lambda query: next_calls.append(query) or [],
        seeds=SEEDS,
        catalog_path=tmp_path / "ideas.json",
        audit_path=tmp_path / "audit.json",
        state_path=tmp_path / "state.json",
        discovered_at="2026-12-25T12:05:00Z",
    )
    assert next_calls == [
        "AI SaaS credit pricing",
        "commerce platform transaction fees",
        "security software pricing",
        "CRM seat pricing",
        "CRM usage pricing",
        "analytics event pricing",
        "email marketing pricing",
        "SaaS annual billing terms",
    ]
    assert second["queries_attempted"] == 8
