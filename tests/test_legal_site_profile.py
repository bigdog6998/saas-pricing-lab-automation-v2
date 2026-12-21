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
    assert "[OWNER INPUT REQUIRED: contact_email]" in about["content"]
    assert "individuals and businesses" in about["content"]


def test_unverified_privacy_facts_remain_visible_as_missing():
    result = build_legal_page_plan(SAAS_PRICING_LAB_PROFILE)
    privacy = next(page for page in result["pages"] if page["slug"] == "privacy-policy")
    for field in (
        "cookies_and_storage",
        "analytics_services",
        "adsense_enabled",
        "adsense_data_use_and_cookies",
        "personalized_ads_controls",
        "consent_management_platform",
        "third_party_services",
        "international_data_transfers",
        "privacy_effective_date",
    ):
        assert field in privacy["missing_fields"]
        assert f"[OWNER INPUT REQUIRED: {field}]" in privacy["content"]


def test_unconfirmed_adsense_and_analytics_status_remain_owner_inputs():
    result = build_legal_page_plan(SAAS_PRICING_LAB_PROFILE)
    privacy = next(page for page in result["pages"] if page["slug"] == "privacy-policy")
    editorial = next(page for page in result["pages"] if page["slug"] == "editorial-policy")
    assert "analytics_services" in privacy["missing_fields"]
    assert "adsense_enabled" in privacy["missing_fields"]
    assert "[OWNER INPUT REQUIRED: analytics_services]" in privacy["content"]
    assert "[OWNER INPUT REQUIRED: adsense_enabled]" in privacy["content"]
    assert "sole intended revenue source" in editorial["content"]


def test_planned_automation_is_not_described_as_already_active():
    result = build_legal_page_plan(SAAS_PRICING_LAB_PROFILE)
    corrections = next(page for page in result["pages"] if page["slug"] == "corrections-policy")
    assert "planned capability, not a claim" in corrections["content"]


def test_unconfirmed_legal_identity_contact_and_child_privacy_remain_owner_inputs():
    result = build_legal_page_plan(SAAS_PRICING_LAB_PROFILE)
    about = next(page for page in result["pages"] if page["slug"] == "about")
    privacy = next(page for page in result["pages"] if page["slug"] == "privacy-policy")
    corrections = next(page for page in result["pages"] if page["slug"] == "corrections-policy")

    for field in ("owner_identity", "contact_email"):
        assert field in about["missing_fields"]
        assert f"[OWNER INPUT REQUIRED: {field}]" in about["content"]
    assert "children_privacy" in privacy["missing_fields"]
    assert "[OWNER INPUT REQUIRED: children_privacy]" in privacy["content"]
    assert "corrections_contact" in corrections["missing_fields"]
    assert "[OWNER INPUT REQUIRED: corrections_contact]" in corrections["content"]
    assert "contact@saaspricinglab.com" not in str(result)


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
        "contact_form_and_comments",
    ):
        assert field in privacy["missing_fields"]
        assert f"[OWNER INPUT REQUIRED: {field}]" in privacy["content"]

    assert "jurisdiction" in terms["missing_fields"]
    assert "[OWNER INPUT REQUIRED: jurisdiction]" in terms["content"]
    assert "contact_response_expectations" in contact["missing_fields"]
    assert "[OWNER INPUT REQUIRED: contact_response_expectations]" in contact["content"]
