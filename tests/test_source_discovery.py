from types import SimpleNamespace

import pytest

from src import source_discovery

@pytest.fixture(autouse=True)
def legacy_single_domain_discovery(monkeypatch):
    # These compatibility tests exercise the Google-grounding fallback.
    # Production uses live search-engine result URLs and fails closed when
    # that search provider returns insufficient coverage.
    monkeypatch.setattr(source_discovery, "MAX_SOURCES_PER_DOMAIN", 10)
    monkeypatch.setenv("SOURCE_DISCOVERY_GEMINI_FALLBACK", "true")
    monkeypatch.setattr(source_discovery, "_search_engine_urls", lambda *args, **kwargs: [])


class FakeClient:
    def __init__(self, api_key, **kwargs):
        self.closed = False

    def close(self):
        self.closed = True


def response_with_urls(*urls, search_queries=None):
    chunks = [
        SimpleNamespace(web=SimpleNamespace(uri=url))
        for url in urls
    ]
    candidate = SimpleNamespace(
        grounding_metadata=SimpleNamespace(
            grounding_chunks=chunks,
            web_search_queries=search_queries or [],
        )
    )
    return SimpleNamespace(candidates=[candidate])



def test_search_engine_registry_covers_major_and_alternative_engines():
    providers = {item[0] for item in source_discovery._SEARCH_ENGINE_ENDPOINTS}
    assert {"google", "bing", "yahoo", "ask", "duckduckgo", "brave", "mojeek", "ecosia"} <= providers


def test_search_result_parser_accepts_anchor_without_result_css_class():
    parser = source_discovery._SearchResultParser()
    parser.feed('<a href="https://vendor.example/pricing">Pricing</a>')
    parser.close()
    assert parser.urls == ["https://vendor.example/pricing"]



def test_discovery_returns_grounded_unique_urls_across_open_web(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(source_discovery.genai, "Client", FakeClient)
    monkeypatch.setattr(
        source_discovery,
        "generate_content_with_fallback",
        lambda *args, **kwargs: (
            response_with_urls(
                "https://www.vendor.example/features",
                "https://vendor.example/limits",
                "https://evil.example/pricing",
                "https://vendor.example/features#details",
                "https://vendor.example/billing",
                "https://vendor.example/credits",
            ),
            "test-model",
        ),
    )

    urls = source_discovery.discover_official_source_urls(
        topic_id="vendor-pricing",
        title="Vendor pricing guide",
        research_prompt="Research prices, features, limits, and billing.",
        seed_urls=["https://vendor.example/pricing"],
        approved_domains=["vendor.example"],
    )

    assert urls == [
        "https://vendor.example/pricing",
        "https://evil.example/pricing",
        "https://www.vendor.example/features",
        "https://vendor.example/limits",
        "https://vendor.example/billing",
        "https://vendor.example/credits",
    ]


def test_candidate_provenance_records_selected_duplicate_and_unsafe_urls(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(source_discovery.genai, "Client", FakeClient)
    monkeypatch.setattr(
        source_discovery,
        "generate_content_with_fallback",
        lambda *args, **kwargs: (
            response_with_urls(
                "https://techcrunch.com/market-report?tracking=private-token",
                "https://127.0.0.1/private",
                "https://techcrunch.com/market-report?tracking=private-token#duplicate",
                search_queries=["Market SaaS pricing benchmarks", "independent SaaS pricing study"],
            ),
            "provenance-test-model",
        ),
    )

    result = source_discovery.discover_official_source_urls(
        topic_id="market-provenance",
        title="Market research provenance",
        research_prompt="Find independent market research.",
        seed_urls=["https://vendor.example/pricing"],
        approved_domains=["vendor.example"],
        max_sources=5,
        target_sources=2,
        target_domains=2,
        target_independent_domains=1,
    )

    records = result.report["candidate_records"]
    assert len(records) == 3
    assert records[0]["outcome"] == "selected"
    assert records[0]["attempt"] == 1
    assert records[0]["model"] == "provenance-test-model"
    assert records[0]["publisher_domain"] == "techcrunch.com"
    assert records[0]["search_queries"] == [
        "Market SaaS pricing benchmarks",
        "independent SaaS pricing study",
    ]
    assert "tracking" not in records[0]["url"]
    assert len(records[0]["candidate_id"]) == 64
    assert records[1]["outcome"] == "rejected_unsafe"
    assert records[1]["reason"]
    assert records[2]["outcome"] == "duplicate"
    assert all("canonical_url" not in item for item in records)
    assert len(records) <= source_discovery.MAX_DISCOVERY_PROVENANCE_RECORDS


def test_one_seed_meets_soft_default_discovery_target_without_extra_search(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(source_discovery.genai, "Client", FakeClient)
    monkeypatch.setattr(
        source_discovery,
        "generate_content_with_fallback",
        lambda *args, **kwargs: (
            response_with_urls("https://vendor.example/features"),
            "test-model",
        ),
    )

    urls = source_discovery.discover_official_source_urls(
        topic_id="vendor-pricing",
        title="Vendor pricing guide",
        research_prompt="Research current vendor pricing.",
        seed_urls=["https://vendor.example/pricing"],
        approved_domains=["vendor.example"],
    )
    assert urls == ["https://vendor.example/pricing"]
    assert urls.report["target_met"] is True
    assert urls.report["target_sources"] == 1
    assert urls.report["target_domains"] == 1
    assert urls.report["target_independent_domains"] == 0


def test_discovery_does_not_count_search_snippets_or_text_urls(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(source_discovery.genai, "Client", FakeClient)
    response = SimpleNamespace(
        candidates=[
            SimpleNamespace(
                grounding_metadata=SimpleNamespace(
                    grounding_chunks=[
                        SimpleNamespace(web=None),
                        SimpleNamespace(web=SimpleNamespace(uri=None)),
                    ]
                )
            )
        ],
        text="https://vendor.example/fabricated-url",
    )
    monkeypatch.setattr(
        source_discovery,
        "generate_content_with_fallback",
        lambda *args, **kwargs: (response, "test-model"),
    )

    urls = source_discovery.discover_official_source_urls(
        topic_id="vendor-pricing",
        title="Vendor pricing guide",
        research_prompt="Research current vendor pricing.",
        seed_urls=["https://vendor.example/pricing"],
        approved_domains=["vendor.example"],
    )
    assert urls == ["https://vendor.example/pricing"]


def test_discovery_prefers_three_independent_publishers(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(source_discovery.genai, "Client", FakeClient)
    monkeypatch.setattr(
        source_discovery,
        "generate_content_with_fallback",
        lambda *args, **kwargs: (
            response_with_urls(
                "https://nist.gov/cyberframework",
                "https://techcrunch.com/example-saas-market",
                "https://g2.com/products/example/reviews",
                "https://nist.gov/publications/another-page",
                "https://techcrunch.com/example-company",
            ),
            "test-model",
        ),
    )
    urls = source_discovery.discover_official_source_urls(
        topic_id="saas-market-research",
        title="SaaS market research",
        research_prompt="Compare the market and software buyer evidence.",
        seed_urls=["https://vendor.example/pricing"],
        approved_domains=[
            "vendor.example", "nist.gov", "techcrunch.com", "g2.com"
        ],
        max_sources=5,
    )
    from src.approved_sources import source_domain
    assert len(urls) == 5
    assert len({source_domain(url) for url in urls}) >= 3




def test_fallback_search_targets_vendor_domain_when_primary_search_is_empty(monkeypatch):
    calls = []

    def fake_search(query, limit=12):
        calls.append(query)
        if query.startswith("site:vendor.example"):
            return ["https://vendor.example/pricing-details"]
        return []

    monkeypatch.setattr(source_discovery, "_search_engine_urls", fake_search)
    result = source_discovery.discover_official_source_urls(
        topic_id="vendor-pricing",
        title="Vendor pricing guide",
        research_prompt="Research the vendor's current pricing and billing terms.",
        seed_urls=[],
        approved_domains=["vendor.example"],
        vendor_domains=["vendor.example"],
        max_sources=5,
        target_sources=1,
        target_domains=1,
        target_independent_domains=0,
    )

    assert result == ["https://vendor.example/pricing-details"]
    assert any(query.startswith("site:vendor.example") for query in calls)
    assert result.report["fallback_used"] is True
    assert len(result.report["attempts"]) == 2
    assert result.report["attempts"][0]["diagnostic_code"] == "primary_search_no_results"
    assert result.report["attempts"][1]["diagnostic_code"] == "fallback_search_results_found"




def test_forced_fallback_search_excludes_failed_first_pass_urls(monkeypatch):
    def fake_search(query, limit=12):
        if query.startswith("site:vendor.example"):
            return ["https://vendor.example/alternate-pricing"]
        return []

    monkeypatch.setattr(source_discovery, "_search_engine_urls", fake_search)
    result = source_discovery.discover_official_source_urls(
        topic_id="vendor-pricing",
        title="Vendor pricing guide",
        research_prompt="Find official pricing and billing details.",
        seed_urls=[],
        approved_domains=["vendor.example"],
        vendor_domains=["vendor.example"],
        max_sources=5,
        target_sources=1,
        target_domains=1,
        target_independent_domains=0,
        force_fallback=True,
        exclude_urls=["https://vendor.example/old-pricing"],
    )

    assert result == ["https://vendor.example/alternate-pricing"]
    assert result.report["fallback_used"] is True
    assert result.report["attempts"][0]["diagnostic_code"] == "fallback_search_results_found"
    assert result.report["candidate_records"][0]["attempt"] == 2



def test_discovery_retries_once_when_first_grounded_search_is_empty(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(source_discovery.genai, "Client", FakeClient)
    calls = []

    def discover(*args, **kwargs):
        calls.append(kwargs["config"])
        if len(calls) == 1:
            return response_with_urls(), "test-model"
        return response_with_urls(
            "https://techcrunch.com/market-report",
            "https://g2.com/pricing-study",
        ), "test-model"

    monkeypatch.setattr(source_discovery, "generate_content_with_fallback", discover)
    result = source_discovery.discover_official_source_urls(
        topic_id="saas-market",
        title="SaaS pricing models",
        research_prompt="Research broad SaaS pricing models.",
        seed_urls=["https://vendor.example/pricing"],
        approved_domains=["vendor.example"],
        max_sources=5,
        target_sources=3,
        target_domains=3,
        target_independent_domains=2,
    )
    assert result == [
        "https://vendor.example/pricing",
        "https://techcrunch.com/market-report",
        "https://g2.com/pricing-study",
    ]
    assert len(calls) == 2
    assert result.report["fallback_used"] is True
    assert result.report["attempts"][0]["grounded_candidates"] == 0
    gemini_attempts = [
        item for item in result.report["attempts"]
        if item.get("model") != "multi-search-engine-html"
    ]
    assert gemini_attempts[-1]["target_met"] is True


def test_discovery_counts_non_vendor_domains_separately(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(source_discovery.genai, "Client", FakeClient)
    monkeypatch.setattr(
        source_discovery,
        "generate_content_with_fallback",
        lambda *args, **kwargs: (
            response_with_urls(
                "https://techcrunch.com/saas-pricing",
                "https://g2.com/usage-pricing",
            ),
            "test-model",
        ),
    )
    result = source_discovery.discover_official_source_urls(
        topic_id="saas-market",
        title="SaaS pricing models",
        research_prompt="Find market-wide independent pricing research.",
        seed_urls=["https://www.paddle.com/blog/saas-pricing"],
        approved_domains=["paddle.com"],
        vendor_domains=["paddle.com"],
        max_sources=5,
        target_sources=3,
        target_domains=3,
        target_independent_domains=2,
    )
    assert result.report["selected_independent_domains"] == [
        "g2.com",
        "techcrunch.com",
    ]
    assert result.report["target_met"] is True


def test_discovery_canonicalizes_www_aliases_and_rejects_direct_documents(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(source_discovery.genai, "Client", FakeClient)
    monkeypatch.setattr(
        source_discovery,
        "generate_content_with_fallback",
        lambda *args, **kwargs: (
            response_with_urls(
                "https://www.publisher.example/pricing",
                "https://publisher.example/pricing#details",
                "https://academic.example/paper.pdf",
            ),
            "test-model",
        ),
    )
    result = source_discovery.discover_official_source_urls(
        topic_id="market-research",
        title="SaaS pricing models",
        research_prompt="Find directly relevant research.",
        seed_urls=["https://vendor.example/pricing"],
        approved_domains=["vendor.example"],
        max_sources=5,
        target_sources=2,
        target_domains=2,
        target_independent_domains=0,
    )
    assert result == [
        "https://vendor.example/pricing",
        "https://www.publisher.example/pricing",
    ]
    assert result.report["duplicate_count"] == 1
    assert result.report["rejected_unsafe_count"] == 1


def test_discovery_reserves_extra_candidates_while_prioritizing_new_domains(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(source_discovery.genai, "Client", FakeClient)
    monkeypatch.setattr(
        source_discovery,
        "generate_content_with_fallback",
        lambda *args, **kwargs: (
            response_with_urls(
                "https://techcrunch.com/most-relevant",
                "https://techcrunch.com/second-page",
                "https://g2.com/next-publisher",
                "https://mckinsey.com/third-publisher",
            ),
            "test-model",
        ),
    )
    result = source_discovery.discover_official_source_urls(
        topic_id="market-research",
        title="SaaS pricing models",
        research_prompt="Find market-wide pricing model research.",
        seed_urls=["https://vendor.example/pricing"],
        approved_domains=["vendor.example"],
        max_sources=5,
        target_sources=4,
        target_domains=4,
        target_independent_domains=3,
    )
    assert result == [
        "https://vendor.example/pricing",
        "https://techcrunch.com/most-relevant",
        "https://g2.com/next-publisher",
        "https://mckinsey.com/third-publisher",
        "https://techcrunch.com/second-page",
    ]
    # Discovery targets are met after the first three candidates, but the
    # remaining slot is deliberately retained as a fetch-failure reserve.
    assert result.report["target_met"] is True
    assert len(result) == 5


def test_discovery_accepts_new_publisher_domains_outside_catalogue(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(source_discovery.genai, "Client", FakeClient)
    monkeypatch.setattr(
        source_discovery,
        "generate_content_with_fallback",
        lambda *args, **kwargs: (
            response_with_urls(
                "https://specialist-research.example/report",
                "https://public-data.example/statistics",
            ),
            "test-model",
        ),
    )
    urls = source_discovery.discover_official_source_urls(
        topic_id="specialist-topic",
        title="Specialist topic research",
        research_prompt="Find specialist research and public data.",
        seed_urls=["https://vendor.example/pricing"],
        approved_domains=["vendor.example"],
        max_sources=5,
    )
    assert "https://specialist-research.example/report" in urls
    assert "https://public-data.example/statistics" in urls


@pytest.mark.parametrize(
    "url",
    [
        "http://publisher.example/article",
        "https://user:pass@publisher.example/article",
        "https://publisher.example:8443/article",
        "https://127.0.0.1/private",
        "https://10.0.0.1/private",
        "https://169.254.169.254/latest/meta-data",
        "https://[::1]/private",
        "https://localhost/private",
        "https://service.internal/private",
        "https://publisher.example\\\\@127.0.0.1/private",
        "https://search.google.com/search?q=topic",
    ],
)
def test_discovered_url_shape_rejects_unsafe_destinations(url):
    with pytest.raises(ValueError):
        source_discovery.validate_discovered_source_url(url)



def test_discovery_retry_prompts_use_distinct_targeted_search_strategies():
    common = {
        "topic_id": "saas-market",
        "title": "SaaS pricing models",
        "research_prompt": "Research usage-based pricing adoption and market benchmarks.",
        "seed_urls": ["https://paddle.com/blog/pricing"],
        "target_sources": 6,
        "target_domains": 4,
        "target_independent_domains": 3,
        "vendor_domains": ["paddle.com"],
    }
    first = source_discovery._build_discovery_prompt(attempt=1, **common)
    second = source_discovery._build_discovery_prompt(attempt=2, **common)
    third = source_discovery._build_discovery_prompt(attempt=3, **common)

    assert "RECOVERY SEARCH STRATEGY — PASS 2" in second
    assert "Break the research scope into its most important" in second
    assert "RECOVERY SEARCH STRATEGY — PASS 3" in third
    assert "alternative names, plan" in third
    assert "official pricing" in third
    fourth = source_discovery._build_discovery_prompt(attempt=4, **common)
    fifth = source_discovery._build_discovery_prompt(attempt=5, **common)
    assert "RECOVERY SEARCH STRATEGY — PASS 4" in fourth
    assert "help-center" in fourth
    assert "RECOVERY SEARCH STRATEGY — PASS 5" in fifth
    assert "independent articles" in fifth
    assert "grounding metadata" in fifth
    assert "RECOVERY SEARCH STRATEGY" not in first
    assert len({first, second, third, fourth, fifth}) == 5


def test_discovery_prompt_explains_vendor_and_independent_publisher_roles():
    prompt = source_discovery._build_discovery_prompt(
        topic_id="saas-market",
        title="SaaS pricing models",
        research_prompt="Compare market-wide SaaS pricing models.",
        seed_urls=["https://paddle.com/blog/pricing"],
        attempt=1,
        target_sources=6,
        target_domains=4,
        target_independent_domains=3,
        vendor_domains=["paddle.com", "hubspot.com"],
    )
    assert "hubspot.com, paddle.com" in prompt
    assert "Do not count vendor-primary pages as independent publishers" in prompt
    assert "versioned registry of common commercial publishers" in prompt



def test_unknown_publisher_domains_do_not_meet_independent_target(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(source_discovery.genai, "Client", FakeClient)
    monkeypatch.setattr(
        source_discovery,
        "generate_content_with_fallback",
        lambda *args, **kwargs: (
            response_with_urls(
                "https://unknown-one.example/market-report",
                "https://unknown-two.example/pricing-study",
            ),
            "test-model",
        ),
    )
    result = source_discovery.discover_official_source_urls(
        topic_id="unclassified-market-research",
        title="Market-wide SaaS pricing",
        research_prompt="Find independent market-wide SaaS pricing research.",
        seed_urls=["https://paddle.com/blog/saas-pricing"],
        approved_domains=["paddle.com"],
        vendor_domains=["paddle.com"],
        max_sources=5,
        target_sources=3,
        target_domains=3,
        target_independent_domains=2,
    )
    assert len(result) == 3
    assert result.report["selected_independent_domains"] == []
    assert result.report["target_met"] is False
    assert result.report["reason_code"] == "insufficient_independent_publishers"
    assert result.report["shortfall"] == {
        "sources": 0,
        "publisher_domains": 0,
        "independent_publisher_domains": 2,
    }
    assert "0/2 independent publishers" in result.report["summary"]



def test_discovery_uses_third_grounded_search_attempt_when_coverage_is_still_short(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(source_discovery.genai, "Client", FakeClient)
    calls = []

    def discover(*args, **kwargs):
        calls.append(kwargs["config"])
        return response_with_urls(), "test-model"

    monkeypatch.setattr(source_discovery, "generate_content_with_fallback", discover)
    result = source_discovery.discover_official_source_urls(
        topic_id="market-research",
        title="SaaS pricing models",
        research_prompt="Find independent pricing research across publishers.",
        seed_urls=["https://vendor.example/pricing"],
        approved_domains=["vendor.example"],
        max_sources=6,
        target_sources=6,
        target_domains=4,
        target_independent_domains=3,
    )

    assert len(calls) == source_discovery.MAX_DISCOVERY_ATTEMPTS
    assert result == ["https://vendor.example/pricing"]
    gemini_attempts = [
        item for item in result.report["attempts"]
        if item.get("model") != "multi-search-engine-html"
    ]
    assert len(gemini_attempts) == source_discovery.MAX_DISCOVERY_ATTEMPTS
    assert result.report["target_met"] is False



def test_google_grounding_redirect_is_unwrapped_to_safe_publisher_url(monkeypatch):
    from urllib.parse import quote

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(source_discovery.genai, "Client", FakeClient)
    target = "https://techcrunch.com/research/saas-pricing"
    redirect = "https://www.google.com/url?q=" + quote(target, safe="")
    monkeypatch.setattr(
        source_discovery,
        "generate_content_with_fallback",
        lambda *args, **kwargs: (
            response_with_urls(redirect),
            "test-model",
        ),
    )

    result = source_discovery.discover_official_source_urls(
        topic_id="saas-market",
        title="SaaS pricing research",
        research_prompt="Find independent SaaS pricing research.",
        seed_urls=["https://vendor.example/pricing"],
        approved_domains=["vendor.example"],
        max_sources=5,
        target_sources=2,
        target_domains=2,
        target_independent_domains=1,
    )

    assert "https://techcrunch.com/research/saas-pricing" in result
    assert result.report["rejected_unsafe_count"] == 0


def test_google_grounding_redirect_without_single_https_target_is_rejected(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(source_discovery.genai, "Client", FakeClient)
    monkeypatch.setattr(
        source_discovery,
        "generate_content_with_fallback",
        lambda *args, **kwargs: (
            response_with_urls("https://www.google.com/url?sa=t&source=web"),
            "test-model",
        ),
    )

    result = source_discovery.discover_official_source_urls(
        topic_id="saas-market",
        title="SaaS pricing research",
        research_prompt="Find independent SaaS pricing research.",
        seed_urls=["https://vendor.example/pricing"],
        approved_domains=["vendor.example"],
        max_sources=5,
        target_sources=2,
        target_domains=2,
        target_independent_domains=1,
    )

    assert result == ["https://vendor.example/pricing"]
    # The same malformed grounded URL is returned on each configured retry.
    assert result.report["rejected_unsafe_count"] == source_discovery.MAX_DISCOVERY_ATTEMPTS
    assert (
        result.report["rejection_reasons"]["Google redirect has no single publisher target"]
        == source_discovery.MAX_DISCOVERY_ATTEMPTS
    )




@pytest.mark.parametrize("unsafe_url", [
    "https://[malformed-ipv6",
    "https://127.0.0.1/private",
])
def test_malformed_or_nonpublic_grounding_url_is_recorded_not_crashed(
    monkeypatch, unsafe_url
):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(source_discovery.genai, "Client", FakeClient)
    monkeypatch.setattr(
        source_discovery,
        "generate_content_with_fallback",
        lambda *args, **kwargs: (response_with_urls(unsafe_url), "test-model"),
    )

    result = source_discovery.discover_official_source_urls(
        topic_id="saas-market",
        title="SaaS pricing research",
        research_prompt="Find independent SaaS pricing research.",
        seed_urls=["https://vendor.example/pricing"],
        approved_domains=["vendor.example"],
        max_sources=5,
        target_sources=2,
        target_domains=2,
        target_independent_domains=1,
    )

    assert result == ["https://vendor.example/pricing"]
    assert result.report["rejected_unsafe_count"] == source_discovery.MAX_DISCOVERY_ATTEMPTS
    assert result.report["candidate_count"] == 0


def test_discovery_uses_fallback_model_when_grounding_metadata_is_missing(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "primary-model")
    monkeypatch.setenv("GEMINI_FALLBACK_MODEL", "fallback-model")
    monkeypatch.setattr(source_discovery.genai, "Client", FakeClient)
    requested_models = []

    def discover(*args, **kwargs):
        requested_models.append(args[2])
        if args[2] == "primary-model":
            return SimpleNamespace(
                candidates=[SimpleNamespace(grounding_metadata=None)]
            ), "primary-model"
        return response_with_urls(
            "https://techcrunch.com/independent-pricing-research"
        ), "fallback-model"

    monkeypatch.setattr(
        source_discovery, "generate_content_with_fallback", discover
    )
    result = source_discovery.discover_official_source_urls(
        topic_id="saas-market",
        title="SaaS pricing research",
        research_prompt="Find independent pricing research.",
        seed_urls=["https://vendor.example/pricing"],
        approved_domains=["vendor.example"],
        max_sources=5,
        target_sources=2,
        target_domains=2,
        target_independent_domains=1,
    )

    assert requested_models[:2] == ["primary-model", "fallback-model"]
    assert "https://techcrunch.com/independent-pricing-research" in result
    gemini_attempts = [
        item for item in result.report["attempts"]
        if item.get("model") != "multi-search-engine-html"
    ]
    assert gemini_attempts[0]["diagnostic_code"] == "no_grounding_metadata"
    assert gemini_attempts[0]["grounding_metadata_count"] == 0
    assert gemini_attempts[1]["diagnostic_code"] == "grounded_urls_found"
    assert gemini_attempts[1]["model"] == "fallback-model"


def test_discovery_distinguishes_search_queries_without_grounding_chunks(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "primary-model")
    monkeypatch.setenv("GEMINI_FALLBACK_MODEL", "fallback-model")
    monkeypatch.setattr(source_discovery.genai, "Client", FakeClient)
    requested_models = []

    def discover(*args, **kwargs):
        requested_models.append(args[2])
        if args[2] == "primary-model":
            response = SimpleNamespace(candidates=[SimpleNamespace(
                grounding_metadata=SimpleNamespace(
                    grounding_chunks=[],
                    web_search_queries=["SaaS pricing independent research"],
                )
            )])
            return response, "primary-model"
        return response_with_urls(
            "https://techcrunch.com/independent-pricing-research"
        ), "fallback-model"

    monkeypatch.setattr(
        source_discovery, "generate_content_with_fallback", discover
    )
    result = source_discovery.discover_official_source_urls(
        topic_id="saas-market",
        title="SaaS pricing research",
        research_prompt="Find independent pricing research.",
        seed_urls=["https://vendor.example/pricing"],
        approved_domains=["vendor.example"],
        max_sources=5,
        target_sources=2,
        target_domains=2,
        target_independent_domains=1,
    )

    assert requested_models[:2] == ["primary-model", "fallback-model"]
    first_attempt = next(
        item for item in result.report["attempts"]
        if item.get("model") != "multi-search-engine-html"
    )
    assert first_attempt["diagnostic_code"] == "grounding_queries_without_web_chunks"
    assert first_attempt["web_search_query_count"] == 1
    assert first_attempt["grounding_chunk_count"] == 0
    assert "https://techcrunch.com/independent-pricing-research" in result



def test_discovery_attempt_diagnostics_are_immutable_snapshots(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "same-model")
    monkeypatch.setenv("GEMINI_FALLBACK_MODEL", "same-model")
    monkeypatch.setattr(source_discovery.genai, "Client", FakeClient)
    monkeypatch.setattr(
        source_discovery,
        "generate_content_with_fallback",
        lambda *args, **kwargs: (
            response_with_urls(),
            "same-model",
        ),
    )

    result = source_discovery.discover_official_source_urls(
        topic_id="saas-market",
        title="SaaS pricing research",
        research_prompt="Find independent pricing research.",
        seed_urls=["https://vendor.example/pricing"],
        approved_domains=["vendor.example"],
        max_sources=5,
        target_sources=2,
        target_domains=2,
        target_independent_domains=1,
    )

    attempts = [
        item for item in result.report["attempts"]
        if item.get("model") != "multi-search-engine-html"
    ]
    assert len(attempts) >= 2
    assert attempts[0]["rejection_reasons"] is not attempts[1]["rejection_reasons"]
    assert attempts[0]["rejected_host_examples"] is not attempts[1]["rejected_host_examples"]


def test_discovery_rejects_seed_list_larger_than_configured_source_limit(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(source_discovery.genai, "Client", FakeClient)

    with pytest.raises(ValueError, match="unique seed source count"):
        source_discovery.discover_official_source_urls(
            topic_id="bounded-seeds",
            title="Bounded source discovery",
            research_prompt="Find relevant evidence.",
            seed_urls=[
                "https://one.example/page",
                "https://two.example/page",
                "https://three.example/page",
                "https://four.example/page",
                "https://five.example/page",
                "https://six.example/page",
            ],
            approved_domains=["example.com"],
            max_sources=5,
        )


def test_discovery_deduplicates_repeated_seeds_before_applying_source_limit(monkeypatch):
    urls = [
        "https://one.example/page",
        "https://two.example/page",
        "https://three.example/page",
        "https://four.example/page",
        "https://five.example/page",
    ]
    result = source_discovery.discover_official_source_urls(
        topic_id="deduplicated-seeds",
        title="Deduplicated source seeds",
        research_prompt="Use the supplied verified sources.",
        seed_urls=urls + [urls[0], urls[1]],
        approved_domains=["example.com"],
        max_sources=5,
        target_independent_domains=0,
    )
    assert result == urls
    assert result.report["target_met"] is True


@pytest.mark.parametrize(
    "target_sources,target_domains,target_independent_domains",
    [
        (3, 4, 2),
        (4, 3, 4),
    ],
)
def test_discovery_rejects_impossible_diversity_targets(
    target_sources, target_domains, target_independent_domains
):
    with pytest.raises(ValueError, match="targets are invalid"):
        source_discovery.discover_official_source_urls(
            topic_id="impossible-targets",
            title="Impossible source targets",
            research_prompt="Find sources.",
            seed_urls=["https://vendor.example/pricing"],
            approved_domains=["vendor.example"],
            max_sources=5,
            target_sources=target_sources,
            target_domains=target_domains,
            target_independent_domains=target_independent_domains,
        )



def test_grounding_redirect_host_is_not_followed_but_response_url_is_accepted_for_matching_domain():
    redirect = (
        "https://vertexaisearch.cloud.google.com/"
        "grounding-api-redirect/AUZIYQH-example-token"
    )
    with pytest.raises(ValueError):
        source_discovery._grounded_publisher_url(redirect)

    web = SimpleNamespace(
        uri=redirect,
        title="techcrunch.com",
        domain=None,
    )
    domain = source_discovery._grounding_publisher_domain(web)
    assert domain == "techcrunch.com"
    urls = source_discovery._publisher_urls_from_grounding_text(
        "Publisher: https://techcrunch.com/research/saas-pricing",
        {domain},
    )
    assert urls == ["https://techcrunch.com/research/saas-pricing"]


def test_grounding_response_url_must_match_metadata_domain_and_pass_https_validation():
    urls = source_discovery._publisher_urls_from_grounding_text(
        (
            "https://attacker.example/fake "
            "https://techcrunch.com/real "
            "http://techcrunch.com/insecure "
            "https://127.0.0.1/private"
        ),
        {"techcrunch.com"},
    )
    assert urls == ["https://techcrunch.com/real"]


def test_grounding_domain_hint_rejects_non_domain_titles():
    assert source_discovery._grounding_publisher_domain(
        SimpleNamespace(domain=None, title="Pricing research result")
    ) is None



def test_discovery_recovers_publisher_url_from_grounded_response_without_following_redirect(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(source_discovery.genai, "Client", FakeClient)
    redirect = (
        "https://vertexaisearch.cloud.google.com/"
        "grounding-api-redirect/AUZIYQH-example-token"
    )
    response = SimpleNamespace(
        text="Verified publisher page: https://techcrunch.com/research/saas-pricing",
        candidates=[SimpleNamespace(
            grounding_metadata=SimpleNamespace(
                grounding_chunks=[SimpleNamespace(
                    web=SimpleNamespace(
                        uri=redirect,
                        title="techcrunch.com",
                        domain=None,
                    )
                )],
                web_search_queries=["SaaS pricing independent research"],
            )
        )],
    )
    monkeypatch.setattr(
        source_discovery,
        "generate_content_with_fallback",
        lambda *args, **kwargs: (response, "grounded-response-test"),
    )

    result = source_discovery.discover_official_source_urls(
        topic_id="grounding-redirect-recovery",
        title="Independent SaaS pricing research",
        research_prompt="Find an independent publisher's pricing research.",
        seed_urls=["https://vendor.example/pricing"],
        approved_domains=["vendor.example"],
        max_sources=5,
        target_sources=2,
        target_domains=2,
        target_independent_domains=1,
    )

    assert "https://techcrunch.com/research/saas-pricing" in result
    assert all("vertexaisearch.cloud.google.com" not in url for url in result)
    assert result.report["target_met"] is True

def test_grounded_publisher_url_strips_trailing_markdown_backtick():
    from src.source_discovery import _publisher_urls_from_grounding_text

    result = _publisher_urls_from_grounding_text(
        "See https://www.bain.com/insights/example/`",
        {"bain.com"},
    )
    assert result == ["https://www.bain.com/insights/example/"]



def test_production_discovery_uses_live_search_results_not_llm_urls(monkeypatch):
    monkeypatch.setenv("SOURCE_DISCOVERY_GEMINI_FALLBACK", "false")
    monkeypatch.setattr(
        source_discovery,
        "_search_engine_urls",
        lambda query, limit=12: (
            ["https://docs.vendor.example/pricing"]
            if "official" in query
            else ["https://independent.example/saas-pricing-study"]
        ),
    )
    monkeypatch.setattr(
        source_discovery,
        "generate_content_with_fallback",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("LLM must not generate publisher URLs in production mode")
        ),
    )

    result = source_discovery.discover_official_source_urls(
        topic_id="grounded-search",
        title="Example SaaS",
        research_prompt="Compare the current SaaS pricing model.",
        seed_urls=["https://vendor.example/home"],
        approved_domains=["vendor.example"],
        max_sources=5,
        target_sources=3,
        target_domains=3,
        target_independent_domains=1,
    )

    assert "https://docs.vendor.example/pricing" in result
    assert "https://independent.example/saas-pricing-study" in result
    assert result.report["attempts"][0]["model"] == "multi-search-engine-html"


def test_production_discovery_fails_closed_when_search_has_no_results(monkeypatch):
    monkeypatch.setenv("SOURCE_DISCOVERY_GEMINI_FALLBACK", "false")
    monkeypatch.setattr(source_discovery, "_search_engine_urls", lambda *args, **kwargs: [])
    monkeypatch.setattr(
        source_discovery,
        "generate_content_with_fallback",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("No LLM-generated URL fallback is permitted")
        ),
    )

    result = source_discovery.discover_official_source_urls(
        topic_id="empty-live-search",
        title="Example SaaS",
        research_prompt="Find current pricing evidence.",
        seed_urls=["https://vendor.example/pricing"],
        approved_domains=["vendor.example"],
        max_sources=5,
        target_sources=2,
        target_domains=2,
        target_independent_domains=0,
    )

    assert result == ["https://vendor.example/pricing"]
    assert result.report["reason_code"] == "insufficient_publisher_diversity"
    assert result.report["attempts"][0]["diagnostic_code"] == "primary_search_no_results"


def test_search_provider_circuit_breaker_skips_repeat_blocked_providers(monkeypatch):
    from urllib.error import URLError

    # Remove the module-level legacy fixture override so this exercises the
    # real network-provider circuit breaker.
    monkeypatch.undo()
    source_discovery._SEARCH_PROVIDER_FAILURES.clear()
    calls = []

    class BlockedOpener:
        def open(self, request, timeout):
            calls.append(request.full_url)
            raise URLError("blocked")

    monkeypatch.setattr(
        "urllib.request.build_opener",
        lambda *args, **kwargs: BlockedOpener(),
    )
    source_discovery._search_engine_urls("first query", limit=12)
    first_count = len(calls)
    assert first_count == len(source_discovery._SEARCH_ENGINE_ENDPOINTS)

    source_discovery._search_engine_urls("second query", limit=12)
    second_count = len(calls)
    assert second_count == first_count * 2

    source_discovery._search_engine_urls("third query", limit=12)
    assert len(calls) == second_count
    source_discovery._SEARCH_PROVIDER_FAILURES.clear()


def test_zero_result_search_response_does_not_open_provider_circuit_breaker(monkeypatch):
    monkeypatch.undo()
    source_discovery._SEARCH_PROVIDER_FAILURES.clear()
    calls = []

    class EmptyResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, size):
            return b"<html><body>No matching results</body></html>"

    class EmptyOpener:
        def open(self, request, timeout):
            calls.append(request.full_url)
            return EmptyResponse()

    monkeypatch.setattr(
        "urllib.request.build_opener",
        lambda *args, **kwargs: EmptyOpener(),
    )
    source_discovery._search_engine_urls("first query", limit=12)
    first_count = len(calls)
    source_discovery._search_engine_urls("second query", limit=12)
    assert first_count == len(source_discovery._SEARCH_ENGINE_ENDPOINTS)
    assert len(calls) == first_count * 2
    assert source_discovery._SEARCH_PROVIDER_FAILURES == {}
    source_discovery._SEARCH_PROVIDER_FAILURES.clear()


def test_search_provider_access_challenge_opens_circuit_breaker(monkeypatch):
    monkeypatch.undo()
    source_discovery._SEARCH_PROVIDER_FAILURES.clear()
    calls = []

    class ChallengeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, size):
            return b"<html><body>Verify you are human. Complete the captcha.</body></html>"

    class ChallengeOpener:
        def open(self, request, timeout):
            calls.append(request.full_url)
            return ChallengeResponse()

    monkeypatch.setattr(
        "urllib.request.build_opener",
        lambda *args, **kwargs: ChallengeOpener(),
    )
    source_discovery._search_engine_urls("first query", limit=12)
    first_count = len(calls)
    assert first_count == len(source_discovery._SEARCH_ENGINE_ENDPOINTS)
    assert all(value == 1 for value in source_discovery._SEARCH_PROVIDER_FAILURES.values())

    source_discovery._search_engine_urls("second query", limit=12)
    second_count = len(calls)
    assert second_count == first_count * 2

    source_discovery._search_engine_urls("third query", limit=12)
    assert len(calls) == second_count
    source_discovery._SEARCH_PROVIDER_FAILURES.clear()

def test_discovery_accepts_empty_publisher_catalogue_for_open_web(monkeypatch):
    monkeypatch.setattr(
        source_discovery,
        "_search_engine_urls",
        lambda query, limit=12: ["https://independent.example/saas-pricing-study"],
    )
    result = source_discovery.discover_official_source_urls(
        topic_id="open-web-pricing",
        title="SaaS pricing research",
        research_prompt="Find useful, directly relevant SaaS pricing evidence.",
        seed_urls=[],
        approved_domains=[],
        max_sources=5,
        target_sources=1,
        target_domains=1,
        target_independent_domains=0,
    )
    assert result == ["https://independent.example/saas-pricing-study"]
