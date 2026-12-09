import pytest

from src.legal_page_planner import PAGE_REQUIREMENTS, build_legal_page_plan


def test_empty_profile_marks_every_page_as_needing_owner_input():
    result = build_legal_page_plan({})
    assert result["status"] == "needs_user_input"
    assert len(result["pages"]) == 7
    assert all(page["status"] == "needs_user_input" for page in result["pages"])
    assert all(page["publishable"] is False for page in result["pages"])
    assert all(page["missing_fields"] for page in result["pages"])


def test_complete_explicit_profile_only_prepares_owner_review_packet():
    profile = {
        field: f"Owner-confirmed {field}"
        for spec in PAGE_REQUIREMENTS.values()
        for field in spec["fields"]
    }
    result = build_legal_page_plan(profile)
    assert result["status"] == "ready_for_owner_review"
    assert len(result["pages"]) == 7
    assert all(page["status"] == "ready_for_owner_review" for page in result["pages"])
    assert all(page["publishable"] is False for page in result["pages"])
    assert all("OWNER REVIEW REQUIRED" in page["content"] for page in result["pages"])


def test_empty_or_whitespace_values_are_not_treated_as_confirmed():
    result = build_legal_page_plan({"site_name": "   ", "contact_email": ""})
    about = next(page for page in result["pages"] if page["slug"] == "about")
    assert "site_name" in about["missing_fields"]
    assert "contact_email" in about["missing_fields"]


def test_boolean_answers_are_explicit_yes_or_no():
    result = build_legal_page_plan({"contact_form_and_comments": False})
    privacy = next(page for page in result["pages"] if page["slug"] == "privacy")
    assert "contact_form_and_comments" not in privacy["missing_fields"]
    assert "**Contact form and comments:** No" in privacy["content"]


def test_invalid_profile_values_fail_closed():
    with pytest.raises(ValueError):
        build_legal_page_plan({"jurisdiction": ["unknown", "list"]})


def test_output_explicitly_confirms_no_wordpress_activity():
    result = build_legal_page_plan({})
    assert result["wordpress_requests"] == 0
    assert result["wordpress_writes"] == 0
    assert result["published"] is False


def test_privacy_plan_requires_explicit_adsense_and_consent_details():
    result = build_legal_page_plan({})
    privacy = next(page for page in result["pages"] if page["slug"] == "privacy")
    assert "adsense_enabled" in privacy["missing_fields"]
    assert "adsense_data_use_and_cookies" in privacy["missing_fields"]
    assert "personalized_ads_controls" in privacy["missing_fields"]
    assert "consent_management_platform" in privacy["missing_fields"]
    assert "Google AdSense and advertising disclosures" in privacy["content"]
