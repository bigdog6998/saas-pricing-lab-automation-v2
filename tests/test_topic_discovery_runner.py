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


def test_search_outage_uses_only_explicit_curated_pricing_url_as_unverified_lead(tmp_path):
    seeds = {
        "version": 1,
        "categories": [
            {"id": "vendor-pricing", "queries": [
                "site:acme.example/pricing Acme CRM pricing plans",
                "CRM seat pricing",
                "CRM usage pricing",
                "analytics event pricing",
                "email marketing pricing",
                "SaaS annual billing terms",
                "project management pricing",
                "AI SaaS credit pricing",
            ]},
        ],
    }

    result = run_discovery_batch(
        lambda query: (_ for _ in ()).throw(RuntimeError("search providers unavailable")),
        seeds=seeds,
        catalog_path=tmp_path / "ideas.json",
        audit_path=tmp_path / "audit.json",
        state_path=tmp_path / "state.json",
        discovered_at="2026-12-26T12:00:00Z",
    )

    catalogue = json.loads((tmp_path / "ideas.json").read_text())
    audit = json.loads((tmp_path / "audit.json").read_text())
    assert result["queries_succeeded"] == 0
    assert result["curated_seed_url_fallbacks"] == 1
    assert result["all_queries_failed"] is True
    assert result["no_usable_discovery_leads"] is False
    assert result["ideas_added"] == 1
    assert catalogue["ideas"][0]["candidate_source_urls"] == [
        "https://acme.example/pricing"
    ]
    assert catalogue["ideas"][0]["status"] == "proposed"
    assert any(
        event["event"]["event_type"] == "curated_seed_url_fallback"
        for event in audit["events"]
    )
    assert result["article_jobs_created"] == 0
    assert result["paid_model_calls"] == 0
    assert result["wordpress_actions"] == 0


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



def test_discovery_rejects_non_pricing_titles_before_catalogue_admission(tmp_path):
    calls = []

    def searcher(query):
        calls.append(query)
        return [
            {
                "title": "Acme CRM Pricing and Plans",
                "href": "https://acme.example/pricing",
            },
            {
                "title": "Acme CRM Product Overview",
                "href": "https://acme.example/product",
            },
            {
                "title": "Acme CRM Customer Stories",
                "href": "https://acme.example/customers",
            },
        ]

    result = run_discovery_batch(
        searcher, seeds=SEEDS,
        catalog_path=tmp_path / "ideas.json",
        audit_path=tmp_path / "audit.json",
        state_path=tmp_path / "state.json",
        discovered_at="2026-12-25T12:00:00Z",
    )

    catalogue = json.loads((tmp_path / "ideas.json").read_text())
    assert len(calls) == 8
    assert result["ideas_proposed"] == 8
    assert result["ideas_added"] == 1
    assert result["pricing_intent_rejections"] == 16
    assert result["candidate_conversion_rejections"] == 0
    assert [idea["title"] for idea in catalogue["ideas"]] == [
        "Acme CRM Pricing and Plans"
    ]
    assert result["article_jobs_created"] == 0
    assert result["paid_model_calls"] == 0


def test_discovery_advances_cursor_after_only_relative_redirects(tmp_path):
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
    assert result["next_cursor"] == 8
    assert len(result["query_failures"]) == 8
    assert json.loads((tmp_path / "state.json").read_text())["cursor"] == 8


def test_discovery_advances_past_failed_query_and_audits_it_for_later_retry(tmp_path):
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
    assert result["next_cursor"] == 8
    assert json.loads((tmp_path / "state.json").read_text())["cursor"] == 8
    assert result["query_failures"][0]["query"] == "analytics event pricing"

    next_calls = []
    run_discovery_batch(
        lambda query: next_calls.append(query) or [],
        seeds=SEEDS,
        catalog_path=tmp_path / "ideas.json",
        audit_path=tmp_path / "audit.json",
        state_path=tmp_path / "state.json",
        discovered_at="2026-12-25T12:05:00Z",
    )
    assert next_calls[4] == "analytics event pricing"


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
    assert result["next_cursor"] == 8
    assert json.loads((tmp_path / "state.json").read_text())["cursor"] == 8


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
            for item in range(8)
        ]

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
    assert result["search_results_seen"] == 64
    assert result["search_results_usable"] == 64
    assert result["next_cursor"] == 8
    assert json.loads((tmp_path / "state.json").read_text())["cursor"] == 8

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
        "commerce platform transaction fees",
        "security software pricing",
        "CRM seat pricing",
        "CRM usage pricing",
        "analytics event pricing",
        "email marketing pricing",
        "SaaS annual billing terms",
        "project management pricing",
    ]
    assert second["queries_attempted"] == 8


def test_ddgs_searcher_falls_back_one_backend_at_a_time():
    from scripts.discover_topic_ideas import make_ddgs_searcher

    class FakeClient:
        def __init__(self):
            self.backends = []

        def text(self, query, **kwargs):
            backend = kwargs["backend"]
            self.backends.append(backend)
            if backend == "bing":
                raise RuntimeError("HTTP 403")
            if backend in ("duckduckgo", "startpage"):
                return []
            if backend == "yahoo":
                return [{"title": "Vendor pricing", "href": "https://vendor.example/pricing"}]
            raise AssertionError("Fallback should stop after the first usable backend.")

    client = FakeClient()
    results = make_ddgs_searcher(client)("vendor pricing")

    assert [item["href"] for item in results] == ["https://vendor.example/pricing"]
    assert client.backends == ["brave", "duckduckgo", "startpage", "yahoo"]
    assert all("," not in backend for backend in client.backends)


def test_ddgs_searcher_reports_each_backend_failure():
    from scripts.discover_topic_ideas import make_ddgs_searcher

    class FakeClient:
        def text(self, query, **kwargs):
            if kwargs["backend"] == "bing":
                raise RuntimeError("HTTP 403")
            return []

    searcher = make_ddgs_searcher(FakeClient(), backends=("bing", "duckduckgo"))
    try:
        searcher("vendor pricing")
    except RuntimeError as error:
        message = str(error)
    else:
        raise AssertionError("Expected a diagnostic failure when all backends fail.")

    assert "bing: RuntimeError: HTTP 403" in message
    assert "duckduckgo: returned no usable absolute HTTPS publisher URLs" in message


def test_fallback_search_query_removes_site_path_but_keeps_vendor_terms():
    from scripts.discover_topic_ideas import _fallback_search_query

    assert _fallback_search_query(
        "site:pipedrive.com/en/pricing official CRM pricing tiers"
    ) == "pipedrive.com official CRM pricing tiers"
    assert _fallback_search_query("vendor pricing plans") is None


def test_ddgs_searcher_retries_restrictive_query_without_site_operator():
    from scripts.discover_topic_ideas import SEARCH_BACKENDS, make_ddgs_searcher

    class FakeClient:
        def __init__(self):
            self.calls = []

        def text(self, query, **kwargs):
            self.calls.append((query, kwargs["backend"]))
            if query.startswith("site:"):
                return []
            if kwargs["backend"] == "brave":
                return [{
                    "title": "Pipedrive official pricing",
                    "href": "https://www.pipedrive.com/en/pricing",
                }]
            return []

    client = FakeClient()
    results = make_ddgs_searcher(client)(
        "site:pipedrive.com/en/pricing official CRM pricing tiers"
    )

    assert results[0]["href"] == "https://www.pipedrive.com/en/pricing"
    assert len(client.calls) == len(SEARCH_BACKENDS) + 1
    assert all(query.startswith("site:") for query, _ in client.calls[:len(SEARCH_BACKENDS)])
    assert client.calls[-1] == (
        "pipedrive.com official CRM pricing tiers",
        SEARCH_BACKENDS[0],
    )


def test_ddgs_searcher_rejects_comma_delimited_backend_list():
    from scripts.discover_topic_ideas import make_ddgs_searcher

    class FakeClient:
        def text(self, query, **kwargs):
            raise AssertionError("Invalid backend configuration must fail before search.")

    try:
        make_ddgs_searcher(FakeClient(), backends=("bing,duckduckgo",))
    except ValueError as error:
        assert "individual engine names" in str(error)
    else:
        raise AssertionError("Expected comma-delimited backend names to be rejected.")


def test_ddgs_searcher_falls_through_backend_with_only_unsafe_redirects():
    from scripts.discover_topic_ideas import make_ddgs_searcher

    class FakeClient:
        def __init__(self):
            self.backends = []

        def text(self, query, **kwargs):
            backend = kwargs["backend"]
            self.backends.append(backend)
            if backend == "bing":
                return [{"title": "Redirect", "href": "/go/v1/opaque-token"}]
            if backend == "duckduckgo":
                return [{"title": "Vendor pricing", "href": "https://vendor.example/pricing"}]
            raise AssertionError("Fallback should stop after a usable publisher URL.")

    client = FakeClient()
    results = make_ddgs_searcher(client)("vendor pricing")

    assert client.backends == ["brave", "duckduckgo"]
    assert results[0]["href"] == "https://vendor.example/pricing"


def test_default_ddgs_backends_are_supported_by_pinned_version():
    from scripts.discover_topic_ideas import SEARCH_BACKENDS

    # DDGS 9.16.1 exposes these engines in its active text-engine registry.
    assert SEARCH_BACKENDS == ("brave", "duckduckgo", "startpage", "yahoo", "mojeek")
    assert "bing" not in SEARCH_BACKENDS
    assert "google" not in SEARCH_BACKENDS
    assert "yandex" not in SEARCH_BACKENDS


def test_real_curated_seed_pool_recovers_explicit_pricing_urls_during_search_outage(tmp_path):
    result = run_discovery_batch(
        lambda query: (_ for _ in ()).throw(RuntimeError("search providers unavailable")),
        catalog_path=tmp_path / "ideas.json",
        audit_path=tmp_path / "audit.json",
        state_path=tmp_path / "state.json",
        discovered_at="2026-12-26T12:00:00Z",
    )

    catalogue = json.loads((tmp_path / "ideas.json").read_text())
    assert result["queries_attempted"] == 8
    assert result["queries_succeeded"] == 0
    assert result["curated_seed_url_fallbacks"] > 0
    assert result["all_queries_failed"] is True
    assert result["no_usable_discovery_leads"] is False
    assert result["ideas_added"] == result["curated_seed_url_fallbacks"]
    assert all(
        "/pricing" in idea["candidate_source_urls"][0]
        for idea in catalogue["ideas"]
    )
    assert all(idea["status"] == "proposed" for idea in catalogue["ideas"])
    assert result["article_jobs_created"] == 0
    assert result["paid_model_calls"] == 0
    assert result["wordpress_actions"] == 0




def test_site_scoped_discovery_rejects_third_party_results_and_keeps_vendor_pages(tmp_path):
    seeds = {
        "version": 1,
        "categories": [
            {"id": "crm-sales", "queries": [
                "site:acme.example/pricing Acme CRM pricing plans",
                "site:acme.example/pricing Acme CRM seat pricing",
                "site:acme.example/pricing Acme CRM annual pricing",
                "site:acme.example/pricing Acme CRM usage pricing",
                "site:acme.example/pricing Acme CRM add-on pricing",
                "site:acme.example/pricing Acme CRM plan limits",
                "site:acme.example/pricing Acme CRM billing",
                "site:acme.example/pricing Acme CRM price tiers",
            ]},
        ],
    }

    def searcher(query):
        return [
            {
                "title": "Acme CRM Pricing Plans",
                "href": "https://www.g2.com/products/acme/pricing",
            },
            {
                "title": "Acme CRM Pricing Plans",
                "href": "https://www.acme.example/pricing",
            },
        ]

    result = run_discovery_batch(
        searcher, seeds=seeds,
        catalog_path=tmp_path / "ideas.json",
        audit_path=tmp_path / "audit.json",
        state_path=tmp_path / "state.json",
        discovered_at="2026-12-28T12:00:00Z",
    )
    catalogue = json.loads((tmp_path / "ideas.json").read_text())

    assert result["queries_succeeded"] == 8
    assert result["search_results_seen"] == 16
    assert result["search_results_usable"] == 8
    assert result["site_domain_rejections"] == 8
    assert result["ideas_added"] == 1
    assert catalogue["ideas"][0]["candidate_source_urls"] == [
        "https://www.acme.example/pricing"
    ]
    assert result["article_jobs_created"] == 0
    assert result["paid_model_calls"] == 0
    assert result["wordpress_actions"] == 0
