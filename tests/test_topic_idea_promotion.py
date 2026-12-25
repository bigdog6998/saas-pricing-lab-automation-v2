import pytest

from src.topic_idea_promotion import promote_verified_idea


def idea():
    return {
        "idea_id": "acme-crm-pricing-123456789abc",
        "title": "Acme CRM Pricing and Plans",
        "primary_keyword": "acme crm pricing",
        "category": "crm-sales",
        "discovered_at": "2026-12-25",
        "status": "needs_sources",
        "candidate_source_urls": ["https://acme.example/pricing"],
        "official_source_urls": [],
        "status_reason": "",
    }


def report():
    url = "https://acme.example/pricing"
    return {
        "passed": True,
        "official_source_urls": [url],
        "checked_at": "2026-12-25T12:00:00Z",
        "results": [{
            "source_url": url,
            "vendor_domain": "acme.example",
            "content_sha256": "a" * 64,
            "pricing_signals": ["pricing", "plans"],
        }],
        "failures": [],
    }


def test_verified_idea_becomes_validated_queue_proposal():
    result = promote_verified_idea(
        {"version": 1, "ideas": [idea()]},
        "acme-crm-pricing-123456789abc",
        report(),
        {"Acme CRM": "acme.example"},
        "Research current official pricing, plan limits, billing terms, and add-ons.",
        [],
        {"version": 1, "topics": {}},
        {"version": 1, "topics": {}},
        target_size=10,
    )
    assert result["promoted"] is True
    assert result["catalog"]["ideas"][0]["status"] == "queued"
    assert len(result["queue_proposal"]["jobs"]) == 1
    assert [event["to_status"] for event in result["events"]] == ["validated", "queued"]


def test_unverified_or_untrusted_source_cannot_be_promoted():
    bad = report()
    bad["passed"] = False
    with pytest.raises(ValueError, match="did not pass"):
        promote_verified_idea(
            {"version": 1, "ideas": [idea()]},
            "acme-crm-pricing-123456789abc", bad,
            {"Acme CRM": "acme.example"}, "Research pricing.",
            [], {"topics": {}}, {"topics": {}},
        )


def test_duplicate_topic_is_not_queued_and_remains_validated():
    topics = {"version": 1, "topics": {
        "old-topic": {"title": "Acme CRM Pricing and Plans", "status": "completed"}
    }}
    result = promote_verified_idea(
        {"version": 1, "ideas": [idea()]},
        "acme-crm-pricing-123456789abc", report(),
        {"Acme CRM": "acme.example"}, "Research pricing.",
        [], topics, {"version": 1, "topics": {}},
    )
    assert result["promoted"] is False
    assert result["catalog"]["ideas"][0]["status"] == "validated"
    assert result["queue_proposal"]["jobs"] == []


def test_source_from_other_vendor_cannot_be_promoted():
    bad = report()
    bad["results"][0]["vendor_domain"] = "other.example"
    with pytest.raises(ValueError, match="trusted vendor-domain"):
        promote_verified_idea(
            {"version": 1, "ideas": [idea()]},
            "acme-crm-pricing-123456789abc", bad,
            {"Acme CRM": "acme.example"}, "Research pricing.",
            [], {"topics": {}}, {"topics": {}},
        )
