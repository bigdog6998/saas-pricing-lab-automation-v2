import pytest

from src.legal_page_planner import PAGE_FIELDS, build_legal_page_plan


def test_seven_substantive_pages_are_generated_without_side_effects():
    result = build_legal_page_plan({})
    assert len(result["pages"]) == 7
    assert result["status"] == "needs_user_input"
    assert result["wordpress_requests"] == 0
    assert result["wordpress_writes"] == 0
    assert result["published"] is False
    assert all(page["publishable"] is False for page in result["pages"])


def test_every_page_contains_real_sections_and_owner_review_gate():
    result = build_legal_page_plan({})
    for page in result["pages"]:
        assert "## " in page["content"]
        assert "OWNER REVIEW REQUIRED" in page["content"]
        assert "Owner publication checklist" in page["content"]
        assert "not legal advice" in page["content"]


def test_missing_facts_are_marked_in_content_and_status():
    result = build_legal_page_plan({"site_name": "SaaS Pricing Lab"})
    about = next(page for page in result["pages"] if page["slug"] == "about")
    assert "site_name" not in about["missing_fields"]
    assert "contact_email" in about["missing_fields"]
    assert "[OWNER INPUT REQUIRED: contact_email]" in about["content"]


def test_false_is_preserved_as_an_explicit_no_answer():
    result = build_legal_page_plan({"contact_form_and_comments": False})
    privacy = next(page for page in result["pages"] if page["slug"] == "privacy-policy")
    assert "contact_form_and_comments" not in privacy["missing_fields"]
    assert "No" in privacy["content"]


def test_complete_profile_is_review_ready_but_never_publishable():
    profile = {
        field: f"Confirmed {field}"
        for fields in PAGE_FIELDS.values()
        for field in fields
    }
    result = build_legal_page_plan(profile)
    assert result["status"] == "ready_for_owner_review"
    assert all(not page["missing_fields"] for page in result["pages"])
    assert all(page["publishable"] is False for page in result["pages"])
    assert result["published"] is False


def test_privacy_draft_covers_advertising_and_privacy_topics():
    result = build_legal_page_plan({})
    privacy = next(page for page in result["pages"] if page["slug"] == "privacy-policy")
    for phrase in (
        "Cookies and similar technologies",
        "Advertising and AdSense",
        "Advertising choices and consent",
        "Retention and privacy requests",
        "Children's privacy",
    ):
        assert phrase in privacy["content"]


def test_invalid_profile_value_fails_closed():
    with pytest.raises(ValueError):
        build_legal_page_plan({"jurisdiction": ["not", "text"]})


def test_legal_draft_slugs_match_wordpress_page_registry():
    result = build_legal_page_plan({})
    assert [page["slug"] for page in result["pages"]] == [
        "about",
        "privacy-policy",
        "terms-of-use",
        "general-disclaimer",
        "contact",
        "editorial-policy",
        "corrections-policy",
    ]
