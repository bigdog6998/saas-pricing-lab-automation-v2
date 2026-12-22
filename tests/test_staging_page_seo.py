import pytest

from src.staging_page_seo import PAGE_SEO, _RobotsParser, update_existing_staging_pages
from src.wordpress_client import WordPressDraftClient, WordPressConflictError


SEO = {
    "title": "About SaaS Pricing Lab | Our Mission",
    "description": "Learn about SaaS Pricing Lab's mission to make software pricing easier to understand through clear explanations, research, and practical comparisons.",
    "focus_keyword": "SaaS Pricing Lab",
}


def test_staging_page_registry_has_unique_ids_and_bounded_metadata():
    ids = [item["page_id"] for item in PAGE_SEO]
    assert len(ids) == 9
    assert len(ids) == len(set(ids))
    for item in PAGE_SEO:
        assert len(item["seo"]["title"]) <= 60
        assert 70 <= len(item["seo"]["description"]) <= 160
        assert item["seo"]["focus_keyword"].strip()


def test_update_page_seo_metadata_changes_only_yoast_meta_and_verifies():
    calls = []
    read_count = 0
    expected_meta = {
        "_yoast_wpseo_title": SEO["title"],
        "_yoast_wpseo_metadesc": SEO["description"],
        "_yoast_wpseo_focuskw": SEO["focus_keyword"],
    }

    def transport(method, url, payload, headers, timeout):
        nonlocal read_count
        calls.append((method, url, payload))
        if method == "GET" and "/pages/97?" in url:
            read_count += 1
            return {
                "id": 97,
                "status": "publish",
                "title": {"raw": "About SaaS Pricing Lab"},
                "meta": expected_meta if read_count > 1 else {},
            }
        if method == "POST" and url.endswith("/pages/97"):
            assert payload == {"meta": expected_meta}
            assert "content" not in payload
            return {"id": 97}
        raise AssertionError("Unexpected WordPress request.")

    client = WordPressDraftClient(
        "https://staging.saaspricinglab.com",
        "saas_automation",
        "application-password",
        transport=transport,
    )
    result = client.update_page_seo_metadata(97, "About SaaS Pricing Lab", SEO)
    assert result == {
        "page_id": 97,
        "updated": True,
        "verified": True,
        "recovered": False,
    }
    assert [item[0] for item in calls] == ["GET", "POST", "GET"]


def test_update_page_seo_metadata_accepts_html_entity_encoded_title():
    calls = []
    expected_meta = {
        "_yoast_wpseo_title": SEO["title"],
        "_yoast_wpseo_metadesc": SEO["description"],
        "_yoast_wpseo_focuskw": SEO["focus_keyword"],
    }

    def transport(method, url, payload, headers, timeout):
        calls.append((method, url, payload))
        if method == "GET" and "/pages/158?" in url:
            return {
                "id": 158,
                "status": "publish",
                "title": {"raw": "Articles &amp; Research"},
                "meta": expected_meta,
            }
        raise AssertionError("Unexpected WordPress request.")

    client = WordPressDraftClient(
        "https://staging.saaspricinglab.com",
        "saas_automation",
        "application-password",
        transport=transport,
    )
    result = client.update_page_seo_metadata(158, "Articles & Research", SEO)
    assert result == {
        "page_id": 158,
        "updated": False,
        "verified": True,
        "recovered": True,
    }
    assert [item[0] for item in calls] == ["GET"]


def test_update_page_seo_metadata_refuses_wrong_page_title_before_write():
    calls = []

    def transport(method, url, payload, headers, timeout):
        calls.append((method, url, payload))
        return {
            "id": 97,
            "status": "publish",
            "title": {"raw": "A different page"},
            "meta": {},
        }

    client = WordPressDraftClient(
        "https://staging.saaspricinglab.com",
        "saas_automation",
        "application-password",
        transport=transport,
    )
    with pytest.raises(
        WordPressConflictError,
        match=r"title_matches=False, status_matches=True",
    ):
        client.update_page_seo_metadata(97, "About SaaS Pricing Lab", SEO)
    assert [item[0] for item in calls] == ["GET"]


def test_staging_page_update_requires_explicit_one_time_approval(monkeypatch):
    monkeypatch.delenv("CONFIRM_STAGING_PAGE_SEO_UPDATE", raising=False)
    with pytest.raises(PermissionError, match="approval"):
        update_existing_staging_pages(client=object())


def test_staging_page_update_rejects_production_url(monkeypatch):
    monkeypatch.setenv("CONFIRM_STAGING_PAGE_SEO_UPDATE", "true")
    monkeypatch.setenv("WP_URL", "https://saaspricinglab.com")
    with pytest.raises(PermissionError, match="restricted to staging"):
        update_existing_staging_pages(client=object())


def test_noindex_parser_recognizes_wordpress_robots_meta():
    parser = _RobotsParser()
    parser.feed('<html><head><meta name="robots" content="noindex, nofollow"></head></html>')
    assert parser.noindex is True


def test_noindex_parser_does_not_treat_index_as_noindex():
    parser = _RobotsParser()
    parser.feed('<meta name="robots" content="index, follow">')
    assert parser.noindex is False
