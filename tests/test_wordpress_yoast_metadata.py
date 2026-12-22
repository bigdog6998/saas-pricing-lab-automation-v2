import pytest

from src.wordpress_client import WordPressDraftClient, WordPressUncertainResult


SEO = {
    "title": "CRM Pricing Guide | SaaS Pricing Lab",
    "description": "Compare CRM pricing plans, seat costs, included features, and billing terms before choosing software.",
    "focus_keyword": "CRM pricing",
}


def test_create_draft_writes_and_verifies_yoast_metadata():
    calls = []
    excerpt = "A verified excerpt."
    expected_meta = {
        "_yoast_wpseo_title": SEO["title"],
        "_yoast_wpseo_metadesc": SEO["description"],
        "_yoast_wpseo_focuskw": SEO["focus_keyword"],
    }

    def transport(method, url, payload, headers, timeout):
        calls.append((method, url, payload))
        if method == "GET" and "/posts?" in url:
            return []
        if method == "POST" and url.endswith("/posts"):
            assert payload["meta"] == expected_meta
            return {"id": 42}
        if method == "GET" and url.endswith("/posts/42?context=edit"):
            return {
                "id": 42,
                "slug": "spl-crm-pricing",
                "status": "draft",
                "title": {"raw": "CRM Pricing Guide"},
                "content": {"raw": "<p>Reviewed content</p>"},
                "excerpt": {"raw": excerpt},
                "featured_media": 0,
                "meta": expected_meta,
            }
        raise AssertionError("Unexpected WordPress request.")

    client = WordPressDraftClient(
        "https://staging.saaspricinglab.com",
        "saas_automation",
        "application-password",
        transport=transport,
    )
    result = client.create_draft(
        "crm-pricing",
        "CRM Pricing Guide",
        "<p>Reviewed content</p>",
        excerpt=excerpt,
        seo_metadata=SEO,
    )
    assert result == {
        "post_id": 42,
        "slug": "spl-crm-pricing",
        "status": "draft",
        "recovered": False,
    }
    assert any(method == "POST" for method, _, _ in calls)


def test_create_draft_fails_closed_if_yoast_meta_readback_differs():
    def transport(method, url, payload, headers, timeout):
        if method == "GET" and "/posts?" in url:
            return []
        if method == "POST" and url.endswith("/posts"):
            return {"id": 43}
        if method == "GET" and "/posts/43?" in url:
            return {
                "id": 43,
                "slug": "spl-crm-pricing",
                "status": "draft",
                "title": {"raw": "CRM Pricing Guide"},
                "content": {"raw": "<p>Reviewed content</p>"},
                "excerpt": {"raw": "A verified excerpt."},
                "featured_media": 0,
                "meta": {
                    "_yoast_wpseo_title": "Wrong title",
                    "_yoast_wpseo_metadesc": SEO["description"],
                    "_yoast_wpseo_focuskw": SEO["focus_keyword"],
                },
            }
        raise AssertionError("Unexpected WordPress request.")

    client = WordPressDraftClient(
        "https://staging.saaspricinglab.com",
        "saas_automation",
        "application-password",
        transport=transport,
    )
    with pytest.raises(WordPressUncertainResult, match="could not be verified"):
        client.create_draft(
            "crm-pricing",
            "CRM Pricing Guide",
            "<p>Reviewed content</p>",
            excerpt="A verified excerpt.",
            seo_metadata=SEO,
        )


def test_invalid_seo_metadata_is_rejected_before_network_request():
    calls = []
    client = WordPressDraftClient(
        "https://staging.saaspricinglab.com",
        "saas_automation",
        "application-password",
        transport=lambda *args: calls.append(args),
    )
    with pytest.raises(ValueError, match="SEO metadata"):
        client.create_draft(
            "crm-pricing",
            "CRM Pricing Guide",
            "<p>Reviewed content</p>",
            seo_metadata={"title": "bad"},
        )
    assert calls == []
