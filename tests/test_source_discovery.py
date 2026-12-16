from types import SimpleNamespace

import pytest

from src import source_discovery

import pytest

@pytest.fixture(autouse=True)
def legacy_single_domain_discovery(monkeypatch):
    # Focused legacy tests exercise URL extraction; production diversity is
    # covered separately with three independent publishers.
    monkeypatch.setattr(source_discovery, "MIN_DISTINCT_SOURCE_DOMAINS", 1)
    monkeypatch.setattr(source_discovery, "MAX_SOURCES_PER_DOMAIN", 10)


class FakeClient:
    def __init__(self, api_key):
        self.closed = False

    def close(self):
        self.closed = True


def response_with_urls(*urls):
    chunks = [
        SimpleNamespace(web=SimpleNamespace(uri=url))
        for url in urls
    ]
    candidate = SimpleNamespace(
        grounding_metadata=SimpleNamespace(grounding_chunks=chunks)
    )
    return SimpleNamespace(candidates=[candidate])


def test_discovery_returns_only_grounded_approved_unique_urls(monkeypatch):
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
        "https://www.vendor.example/features",
        "https://vendor.example/limits",
        "https://vendor.example/billing",
        "https://vendor.example/credits",
    ]


def test_discovery_holds_when_fewer_than_five_official_pages_are_found(monkeypatch):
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
    assert urls == [
        "https://vendor.example/pricing",
        "https://vendor.example/features",
    ]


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
    monkeypatch.setattr(source_discovery, "MIN_DISTINCT_SOURCE_DOMAINS", 3)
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
        "https://publisher.example\\\\@127.0.0.1/private",
        "https://search.google.com/search?q=topic",
    ],
)
def test_discovered_url_shape_rejects_unsafe_destinations(url):
    with pytest.raises(ValueError):
        source_discovery.validate_discovered_source_url(url)
