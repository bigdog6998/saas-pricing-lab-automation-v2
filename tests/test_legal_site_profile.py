import json
from pathlib import Path

from src.legal_page_planner import build_legal_page_plan
from src.legal_site_profile import SAAS_PRICING_LAB_PROFILE


def test_confirmed_profile_generates_all_seven_review_drafts():
    result = build_legal_page_plan(SAAS_PRICING_LAB_PROFILE)
    assert len(result["pages"]) == 7
    assert result["wordpress_requests"] == 0
    assert result["wordpress_writes"] == 0
    assert result["published"] is False
    assert all(page["publishable"] is False for page in result["pages"])


def test_profile_preserves_confirmed_brand_contact_and_purpose():
    result = build_legal_page_plan(SAAS_PRICING_LAB_PROFILE)
    about = next(page for page in result["pages"] if page["slug"] == "about")
    assert "SaaS Pricing Lab" in about["content"]
    assert "contact@saaspricinglab.com" in about["content"]
    assert "Operator information provided for owner review:" in about["content"]
    assert "operated by an individual" in about["content"]
    assert "individuals and businesses" in about["content"]


def test_unverified_privacy_facts_remain_visible_as_missing():
    result = build_legal_page_plan(SAAS_PRICING_LAB_PROFILE)
    privacy = next(page for page in result["pages"] if page["slug"] == "privacy-policy")
    for field in (
        "cookies_and_storage",
        "adsense_data_use_and_cookies",
        "personalized_ads_controls",
        "third_party_services",
        "international_data_transfers",
        "privacy_effective_date",
    ):
        assert field in privacy["missing_fields"]
        assert f"[OWNER INPUT REQUIRED: {field}]" in privacy["content"]


def test_owner_reported_adsense_and_analytics_statuses_keep_verification_caveats():
    result = build_legal_page_plan(SAAS_PRICING_LAB_PROFILE)
    privacy = next(page for page in result["pages"] if page["slug"] == "privacy-policy")
    editorial = next(page for page in result["pages"] if page["slug"] == "editorial-policy")
    assert "not yet approved or active" in privacy["content"]
    assert "not independently verified" in privacy["content"]
    assert "must be rechecked before publication" in privacy["content"]
    assert "sole intended revenue source" in editorial["content"]


def test_planned_automation_is_not_described_as_already_active():
    result = build_legal_page_plan(SAAS_PRICING_LAB_PROFILE)
    corrections = next(page for page in result["pages"] if page["slug"] == "corrections-policy")
    assert "planned capability, not a claim" in corrections["content"]


def test_owner_reported_identity_contact_and_audience_are_qualified():
    result = build_legal_page_plan(SAAS_PRICING_LAB_PROFILE)
    about = next(page for page in result["pages"] if page["slug"] == "about")
    privacy = next(page for page in result["pages"] if page["slug"] == "privacy-policy")
    corrections = next(page for page in result["pages"] if page["slug"] == "corrections-policy")

    assert "owner_identity" not in about["missing_fields"]
    assert "contact_email" not in about["missing_fields"]
    assert "contact@saaspricinglab.com" in about["content"]
    assert "children_privacy" not in privacy["missing_fields"]
    assert "owner reports a general audience" in privacy["content"]
    assert "corrections_contact" not in corrections["missing_fields"]
    assert "contact@saaspricinglab.com" in corrections["content"]


def test_unverified_operator_and_privacy_practices_are_not_filled_by_assumption():
    result = build_legal_page_plan(SAAS_PRICING_LAB_PROFILE)
    privacy = next(page for page in result["pages"] if page["slug"] == "privacy-policy")
    terms = next(page for page in result["pages"] if page["slug"] == "terms-of-use")
    contact = next(page for page in result["pages"] if page["slug"] == "contact")

    for field in (
        "data_collected",
        "data_use",
        "data_retention",
        "privacy_rights_process",
    ):
        assert field in privacy["missing_fields"]
        assert f"[OWNER INPUT REQUIRED: {field}]" in privacy["content"]

    assert "jurisdiction" in terms["missing_fields"]
    assert "[OWNER INPUT REQUIRED: jurisdiction]" in terms["content"]
    assert "contact_form_and_comments" not in privacy["missing_fields"]
    assert "no newsletter signup is currently used" in privacy["content"]
    assert "has not been verified" in privacy["content"]
    assert "contact_response_expectations" in contact["missing_fields"]
    assert "[OWNER INPUT REQUIRED: contact_response_expectations]" in contact["content"]


def test_profile_preserves_the_owner_facts_register_and_its_provenance():
    facts_path = Path(__file__).resolve().parents[1] / "config" / "legal_site_facts.json"
    facts = json.loads(facts_path.read_text(encoding="utf-8"))
    confirmed = facts["confirmed_by_site_owner"]
    reported = facts["user_reported_not_independently_verified"]
    audience = facts["audience_and_scope"]["audience"]

    assert SAAS_PRICING_LAB_PROFILE["contact_email"] == confirmed["contact_email"]
    assert "operated by an individual" in SAAS_PRICING_LAB_PROFILE["owner_identity"]
    assert confirmed["operator_description"].split(";")[0].casefold() in (
        SAAS_PRICING_LAB_PROFILE["owner_identity"].casefold()
    )
    assert "not yet approved or active" in SAAS_PRICING_LAB_PROFILE["adsense_enabled"]
    assert "not aware" in SAAS_PRICING_LAB_PROFILE["analytics_services"]
    assert reported["analytics"].split(".")[0].casefold() in (
        SAAS_PRICING_LAB_PROFILE["analytics_services"].casefold()
    )
    assert audience.split(";")[0].casefold() in SAAS_PRICING_LAB_PROFILE["children_privacy"].casefold()
    assert "cookie banner" in SAAS_PRICING_LAB_PROFILE["consent_management_platform"]
    assert reported["cookie_banner"].split(".")[0].casefold() in (
        SAAS_PRICING_LAB_PROFILE["consent_management_platform"].casefold()
    )
    assert reported["newsletter"].split(".")[0].casefold() in (
        SAAS_PRICING_LAB_PROFILE["contact_form_and_comments"].casefold()
    )
    assert "Google AdSense" in SAAS_PRICING_LAB_PROFILE["monetization_and_conflicts"]
