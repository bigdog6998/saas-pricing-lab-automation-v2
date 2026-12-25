from src.topic_idea_verification import (
    verify_idea_vendor_sources,
    verify_official_vendor_page,
)


def fake_fetch(url, approved_domains):
    return {
        "source_url": url,
        "checked_at": "2026-12-25T12:00:00Z",
        "content": "Vendor pricing plans and billing options. Monthly and annual subscriptions per user.",
    }


def test_verifies_page_only_on_trusted_vendor_domain():
    result = verify_official_vendor_page(
        "https://acme.example/pricing", "acme.example", fake_fetch
    )
    assert result["vendor_domain"] == "acme.example"
    assert "pricing" in result["pricing_signals"]


def test_rejects_search_result_from_untrusted_domain():
    try:
        verify_official_vendor_page(
            "https://other.example/pricing", "acme.example", fake_fetch
        )
    except ValueError as error:
        assert "trusted vendor domain" in str(error)
    else:
        raise AssertionError("Untrusted publisher domain must be rejected")


def test_idea_verification_returns_report_and_requires_unique_vendor_mapping():
    idea = {"candidate_source_urls": ["https://acme.example/pricing"]}
    result = verify_idea_vendor_sources(
        idea, {"Acme": "acme.example"}, fake_fetch
    )
    assert result["passed"] is True
    assert result["official_source_urls"] == ["https://acme.example/pricing"]
    ambiguous = verify_idea_vendor_sources(
        idea, {"Acme": "acme.example", "Acme duplicate": "acme.example"}, fake_fetch
    )
    assert ambiguous["passed"] is False
