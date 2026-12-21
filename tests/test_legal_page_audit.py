import pytest

from src.legal_page_audit import audit_legal_pages


def page(page_id, title, slug):
    return {
        "id": page_id,
        "type": "page",
        "status": "publish",
        "title": title,
        "slug": slug,
    }


def test_existing_privacy_policy_draft_is_held_not_reported_as_missing():
    report = audit_legal_pages(
        [page(2, "Sample Page", "sample-page")],
        known_drafts=[{
            "title": "Privacy Policy",
            "slug": "privacy-policy",
        }],
    )

    privacy = next(
        item for item in report["required_pages"]
        if item["key"] == "privacy_policy"
    )
    assert privacy["status"] == "draft_exists_do_not_recreate"
    assert privacy["automatic_changes_allowed"] is False
    assert report["draft_hold_count"] == 1


def test_published_required_page_is_recognized_by_slug_or_title():
    report = audit_legal_pages([
        page(12, "About SaaS Pricing Lab", "about"),
        page(13, "Contact", "get-in-touch"),
    ])

    about = next(item for item in report["required_pages"] if item["key"] == "about")
    contact = next(item for item in report["required_pages"] if item["key"] == "contact")
    assert about["status"] == "published"
    assert about["published_page_id"] == 12
    assert contact["status"] == "published"
    assert contact["published_page_id"] == 13


def test_missing_pages_are_reported_for_human_review_only():
    report = audit_legal_pages([])

    assert report["missing_count"] == 7
    assert all(
        item["status"] == "missing_review_before_creation"
        for item in report["required_pages"]
    )
    assert report["automatic_changes_allowed"] is False


def test_duplicate_published_matches_require_manual_review():
    report = audit_legal_pages([
        page(4, "Privacy Policy", "privacy-policy"),
        page(5, "Privacy", "privacy-policy"),
    ], known_drafts=[])

    privacy = next(
        item for item in report["required_pages"]
        if item["key"] == "privacy_policy"
    )
    assert privacy["status"] == "multiple_published_matches_review"


@pytest.mark.parametrize(
    "inventory,drafts",
    [
        (None, []),
        ([], None),
        ([{"type": "page", "status": "draft", "id": 1, "title": "Terms", "slug": "terms"}], []),
        (["not a record"], []),
    ],
)
def test_invalid_inventory_fails_closed(inventory, drafts):
    with pytest.raises(ValueError):
        audit_legal_pages(inventory, known_drafts=drafts)


def test_non_page_content_does_not_satisfy_legal_page_requirement():
    report = audit_legal_pages([{
        "id": 99,
        "type": "post",
        "status": "publish",
        "title": "About",
        "slug": "about",
    }])
    about = next(item for item in report["required_pages"] if item["key"] == "about")
    assert about["status"] == "missing_review_before_creation"


def test_general_disclaimer_uses_wordpress_canonical_slug():
    report = audit_legal_pages([
        page(77, "General Disclaimer", "general-disclaimer")
    ])
    disclaimer = next(
        item for item in report["required_pages"]
        if item["key"] == "general_disclaimer"
    )
    assert disclaimer["status"] == "published"
    assert disclaimer["published_page_id"] == 77
    assert disclaimer["slug"] == "general-disclaimer"


@pytest.mark.parametrize("invalid_id", [0, -1, True])
def test_published_page_requires_positive_non_boolean_id(invalid_id):
    with pytest.raises(ValueError, match="valid ID"):
        audit_legal_pages([page(invalid_id, "About", "about")])
