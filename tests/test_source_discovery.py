from types import SimpleNamespace

import pytest

from src import source_discovery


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

    with pytest.raises(ValueError, match="did not find enough"):
        source_discovery.discover_official_source_urls(
            topic_id="vendor-pricing",
            title="Vendor pricing guide",
            research_prompt="Research current vendor pricing.",
            seed_urls=["https://vendor.example/pricing"],
            approved_domains=["vendor.example"],
        )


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

    with pytest.raises(ValueError, match="did not find enough"):
        source_discovery.discover_official_source_urls(
            topic_id="vendor-pricing",
            title="Vendor pricing guide",
            research_prompt="Research current vendor pricing.",
            seed_urls=["https://vendor.example/pricing"],
            approved_domains=["vendor.example"],
        )
