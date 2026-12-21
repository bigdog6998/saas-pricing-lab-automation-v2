from src.wordpress_client import WordPressDraftClient

TITLE = "TEST ONLY — staging"
CONTENT = "<p>Technical test only.</p>"


def test_read_only_post_id_content_inspection_compares_without_returning_content():
    calls = []

    def transport(method, url, payload, headers, timeout):
        calls.append((method, url, payload))
        assert method == "GET"
        assert payload is None
        assert "_fields=id%2Cslug%2Cstatus%2Ctitle%2Ccontent" in url
        return {
            "id": 16,
            "slug": "spl-staging-test-2",
            "status": "draft",
            "title": {"raw": TITLE},
            "content": {"raw": CONTENT},
        }

    client = WordPressDraftClient(
        "https://staging.saaspricinglab.com", "saas_automation",
        "application-password", transport=transport,
    )
    result = client.inspect_post_content_by_id(16, TITLE, CONTENT)

    assert result["id_matches"] is True
    assert result["status"] == "draft"
    assert result["title_matches"] is True
    assert result["content_matches"] is True
    assert result["content_length"] == len(CONTENT)
    assert "content" not in result
    assert len(calls) == 1


def test_read_only_post_id_content_inspection_flags_mismatch():
    def transport(method, url, payload, headers, timeout):
        return {
            "id": 17,
            "slug": "spl-staging-test-3",
            "status": "draft",
            "title": {"raw": TITLE},
            "content": {"raw": "<p>Different test.</p>"},
        }

    client = WordPressDraftClient(
        "https://staging.saaspricinglab.com", "saas_automation",
        "application-password", transport=transport,
    )
    result = client.inspect_post_content_by_id(17, TITLE, CONTENT)
    assert result["content_matches"] is False
    assert "content" not in result
