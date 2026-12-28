from types import SimpleNamespace
import json

from scripts.paid_vendor_pricing_search import (
    _candidate_urls,
    _vendor_roots_for_idea,
    MAX_BATCH_SIZE,
)
from scripts.apply_paid_vendor_pricing_candidates import apply_candidates
from src.topic_idea_catalog import save_catalog, load_catalog


def idea(status="needs_sources"):
    return {
        "idea_id": "mailchimp-marketing-plan-pricing",
        "title": "Mailchimp Marketing Plan Comparisons",
        "primary_keyword": "mailchimp marketing plan comparisons",
        "category": "marketing",
        "discovered_at": "2026-12-25T00:00:00Z",
        "status": status,
        "candidate_source_urls": ["https://www.g2.com/categories/email-marketing/pricing"],
        "official_source_urls": [],
        "status_reason": "Awaiting official vendor source.",
    }


def test_vendor_root_is_derived_from_topic_not_model_output():
    assert _vendor_roots_for_idea(idea()) == ["mailchimp.com"]
    adobe = {
        "title": "Adobe Creative Cloud Plans and Pricing",
        "primary_keyword": "adobe creative cloud plans pricing",
    }
    assert _vendor_roots_for_idea(adobe) == ["adobe.com"]
    generic = {
        "title": "Live Chat Software Pricing in 2026",
        "primary_keyword": "live chat software pricing in 2026",
    }
    assert _vendor_roots_for_idea(generic) == []


def test_grounded_candidate_must_match_grounding_domain_and_curated_vendor():
    response = SimpleNamespace(
        text=(
            "Official pricing page: https://mailchimp.com/pricing/marketing/ "
            "Other result: https://example.org/mailchimp-pricing"
        ),
        candidates=[
            SimpleNamespace(
                grounding_metadata=SimpleNamespace(
                    grounding_chunks=[
                        SimpleNamespace(web=SimpleNamespace(domain="mailchimp.com"))
                    ]
                )
            )
        ],
    )
    assert _candidate_urls(response, "mailchimp.com") == [
        "https://mailchimp.com/pricing/marketing/"
    ]


def test_grounding_without_publisher_metadata_produces_no_candidate():
    response = SimpleNamespace(
        text="https://mailchimp.com/pricing/",
        candidates=[SimpleNamespace(grounding_metadata=None)],
    )
    assert _candidate_urls(response, "mailchimp.com") == []


def test_search_candidate_is_not_validated_without_a_successful_page_check(tmp_path):
    catalog_path = tmp_path / "topic_ideas.json"
    audit_path = tmp_path / "topic_idea_audit.json"
    input_path = tmp_path / "candidates.json"
    save_catalog({"version": 1, "ideas": [idea()]}, catalog_path)
    input_path.write_text(json.dumps({
        "paid_model_calls": 1,
        "items": [{
            "idea_id": "mailchimp-marketing-plan-pricing",
            "vendor_root": "mailchimp.com",
            "model": "test-model",
            "candidate_urls": ["https://mailchimp.com/pricing/marketing/"],
            "outcome": "grounded_candidate_found",
        }],
    }), encoding="utf-8")

    def weak_page(url, approved_domains):
        return {
            "source_url": url,
            "checked_at": "2026-12-28T12:00:00Z",
            "content": "Mailchimp has many marketing features and helpful information for customers.",
        }

    result = apply_candidates(
        input_path, catalog_path, audit_path,
        fetcher=weak_page, checked_at="2026-12-28T12:00:00Z",
    )
    saved = load_catalog(catalog_path)
    assert result["paid_model_calls"] == 1
    assert result["ideas_validated"] == 0
    assert saved["ideas"][0]["status"] == "needs_sources"
    assert saved["ideas"][0]["official_source_urls"] == []


def test_only_deterministically_verified_official_pricing_page_can_validate(tmp_path):
    catalog_path = tmp_path / "topic_ideas.json"
    audit_path = tmp_path / "topic_idea_audit.json"
    input_path = tmp_path / "candidates.json"
    save_catalog({"version": 1, "ideas": [idea()]}, catalog_path)
    input_path.write_text(json.dumps({
        "paid_model_calls": 1,
        "items": [{
            "idea_id": "mailchimp-marketing-plan-pricing",
            "vendor_root": "mailchimp.com",
            "model": "test-model",
            "candidate_urls": ["https://mailchimp.com/pricing/marketing/"],
            "outcome": "grounded_candidate_found",
        }],
    }), encoding="utf-8")

    def verified_page(url, approved_domains):
        return {
            "source_url": url,
            "checked_at": "2026-12-28T12:00:00Z",
            "content": (
                "Mailchimp marketing plans and pricing are available for email campaigns. "
                "The Standard plan costs $20 per month. Monthly and annual billing "
                "options are available for Mailchimp marketing customers."
            ),
        }

    result = apply_candidates(
        input_path, catalog_path, audit_path,
        fetcher=verified_page, checked_at="2026-12-28T12:00:00Z",
    )
    saved = load_catalog(catalog_path)
    assert result["ideas_validated"] == 1
    assert saved["ideas"][0]["status"] == "validated"
    assert saved["ideas"][0]["official_source_urls"] == [
        "https://mailchimp.com/pricing/marketing/"
    ]


def test_candidate_from_wrong_vendor_domain_is_never_fetched_or_validated(tmp_path):
    catalog_path = tmp_path / "topic_ideas.json"
    audit_path = tmp_path / "topic_idea_audit.json"
    input_path = tmp_path / "candidates.json"
    save_catalog({"version": 1, "ideas": [idea()]}, catalog_path)
    input_path.write_text(json.dumps({
        "paid_model_calls": 1,
        "items": [{
            "idea_id": "mailchimp-marketing-plan-pricing",
            "vendor_root": "mailchimp.com",
            "model": "test-model",
            "candidate_urls": ["https://not-mailchimp.example/pricing/"],
            "outcome": "grounded_candidate_found",
        }],
    }), encoding="utf-8")
    fetched = []

    def fetcher(url, approved_domains):
        fetched.append(url)
        raise AssertionError("Untrusted domain must be rejected before fetching.")

    result = apply_candidates(
        input_path, catalog_path, audit_path,
        fetcher=fetcher, checked_at="2026-12-28T12:00:00Z",
    )
    assert result["ideas_validated"] == 0
    assert fetched == []
    assert load_catalog(catalog_path)["ideas"][0]["status"] == "needs_sources"


def test_paid_search_batch_ceiling_is_500():
    assert MAX_BATCH_SIZE == 500
