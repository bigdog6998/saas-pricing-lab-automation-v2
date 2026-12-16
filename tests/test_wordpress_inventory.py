from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import pytest

from src.wordpress_inventory import (
    PER_PAGE,
    WordPressInventoryError,
    WordPressPublicInventory,
)


def make_item(item_id, title, content, item_type="post"):
    return {
        "id": item_id,
        "slug": f"item-{item_id}",
        "date": "2026-12-10T00:00:00",
        "status": "publish",
        "type": item_type,
        "title": {"rendered": title},
        "content": {"rendered": content},
    }


class FakePublicWordPress:
    def __init__(self):
        self.calls = []

    def transport(self, method, url, headers, timeout):
        self.calls.append((method, url, headers, timeout))
        assert method == "GET"
        assert "Authorization" not in headers
        parsed = urlsplit(url)
        query = parse_qs(parsed.query)
        page = int(query["page"][0])
        if parsed.path.endswith("/posts"):
            if page == 1:
                return [make_item(1, "Hello world!", "<p>Welcome.</p>")]
            return []
        if parsed.path.endswith("/pages"):
            if page == 1:
                return [make_item(2, "Sample Page", '<p>Example text. <a href="https://vendor.example/pricing?ref=partner">Pricing</a><a href="/contact/">Contact</a></p>', "page")]
            return []
        raise AssertionError("Unexpected WordPress endpoint")


def test_fetches_published_posts_and_pages_without_credentials():
    fake = FakePublicWordPress()
    inventory = WordPressPublicInventory(
        "https://saaspricinglab.com",
        transport=fake.transport,
    ).fetch()

    assert [(item["type"], item["id"], item["title"]) for item in inventory] == [
        ("page", 2, "Sample Page"),
        ("post", 1, "Hello world!"),
    ]
    assert inventory[0]["content_text"] == "Example text. Pricing Contact"
    assert inventory[0]["links"] == [
        "https://vendor.example/pricing?ref=partner", "/contact/"
    ]
    assert len(fake.calls) == 2
    assert all(call[0] == "GET" for call in fake.calls)


def test_paginates_until_a_short_page_is_returned():
    calls = []

    def transport(method, url, headers, timeout):
        parsed = urlsplit(url)
        query = parse_qs(parsed.query)
        page = int(query["page"][0])
        calls.append(page)
        if parsed.path.endswith("/posts") and page == 1:
            return [
                make_item(index + 1, f"Article {index + 1}", "<p>Content</p>")
                for index in range(PER_PAGE)
            ]
        if parsed.path.endswith("/posts") and page == 2:
            return [make_item(999, "Last article", "<p>Last content</p>")]
        return []

    result = WordPressPublicInventory(
        "https://saaspricinglab.com",
        transport=transport,
    )._fetch_collection("posts")

    assert len(result) == PER_PAGE + 1
    assert calls == [1, 2]


def test_rejects_non_published_records_in_public_inventory():
    def transport(method, url, headers, timeout):
        if urlsplit(url).path.endswith("/posts"):
            item = make_item(1, "Private draft", "<p>Draft</p>")
            item["status"] = "draft"
            return [item]
        return []

    client = WordPressPublicInventory(
        "https://saaspricinglab.com",
        transport=transport,
    )
    with pytest.raises(WordPressInventoryError, match="non-published"):
        client.fetch()


@pytest.mark.parametrize(
    "url",
    [
        "http://saaspricinglab.com",
        "https://evil.example",
        "https://user:password@saaspricinglab.com",
        "https://saaspricinglab.com:444",
        "https://saaspricinglab.com/?redirect=evil.example",
    ],
)
def test_rejects_unapproved_site_urls(url):
    with pytest.raises(ValueError, match="approved HTTPS"):
        WordPressPublicInventory(url)


def test_rejects_redirects():
    from src.wordpress_inventory import _NoRedirectHandler

    handler = _NoRedirectHandler()
    assert handler.redirect_request(
        None, None, 302, "Found", {}, "https://attacker.example/collect"
    ) is None


def test_inventory_has_no_write_methods():
    client = WordPressPublicInventory("https://saaspricinglab.com")
    assert not hasattr(client, "create_post")
    assert not hasattr(client, "update_post")
    assert not hasattr(client, "delete_post")


def test_live_inventory_duplicate_blocks_before_research(monkeypatch, tmp_path):
    from src import article_pipeline, wordpress_inventory

    monkeypatch.setattr(article_pipeline.config, "AUTOMATION_ENABLED", True)
    # The draft destination may be staging, but duplicate detection must still
    # inspect the production site unless a separate inventory URL is approved.
    monkeypatch.setenv("WP_URL", "https://staging.saaspricinglab.com")
    monkeypatch.setenv("WP_INVENTORY_URL", "https://saaspricinglab.com")

    def fake_inventory(self):
        assert self.api_root == "https://saaspricinglab.com/wp-json/wp/v2"
        return [{
            "id": 44,
            "type": "post",
            "title": "Inventory Test SaaS Pricing",
            "content_text": "Previously published content.",
        }]

    monkeypatch.setattr(
        wordpress_inventory.WordPressPublicInventory,
        "fetch",
        fake_inventory,
    )
    research_called = {"value": False}

    def unexpected_research(**kwargs):
        research_called["value"] = True
        raise AssertionError("Research must not run for a duplicate.")

    monkeypatch.setattr(
        article_pipeline,
        "research_official_source",
        unexpected_research,
    )

    with pytest.raises(ValueError, match="already exists in the published WordPress inventory"):
        article_pipeline.create_article(
            topic_id="inventory-test-saas-pricing",
            title="Inventory Test SaaS Pricing",
            research_prompt="Research official SaaS pricing details.",
            source_url="https://example.com/pricing",
            approved_domains=["example.com"],
            primary_keyword="SaaS pricing",
            progress_path=tmp_path / "progress.json",
        )

    assert research_called["value"] is False


def test_rejects_oversized_public_link_url():
    long_url = "https://vendor.example/" + ("a" * 2100)

    def transport(method, url, headers, timeout):
        if urlsplit(url).path.endswith("/posts"):
            return [make_item(1, "Long Link", f'<a href="{long_url}">link</a>')]
        return []

    client = WordPressPublicInventory("https://saaspricinglab.com", transport=transport)
    with pytest.raises(WordPressInventoryError, match="oversized link URL"):
        client.fetch()


def test_rejects_too_many_links_in_one_public_item():
    markup = "".join(
        f'<a href="https://vendor.example/{index}">link</a>'
        for index in range(501)
    )

    def transport(method, url, headers, timeout):
        if urlsplit(url).path.endswith("/posts"):
            return [make_item(1, "Many Links", markup)]
        return []

    client = WordPressPublicInventory("https://saaspricinglab.com", transport=transport)
    with pytest.raises(WordPressInventoryError, match="link-count limit"):
        client.fetch()

    
@pytest.mark.parametrize(
    ("status", "message"),
    [
        (301, "redirected.*HTTP 301"),
        (403, "rejected.*HTTP 403"),
        (429, "rejected.*HTTP 429"),
        (503, "HTTP 503"),
    ],
)
def test_default_transport_reports_http_status_without_response_body(
    monkeypatch, status, message
):
    from src import wordpress_inventory

    class RejectingOpener:
        def open(self, request, timeout):
            raise HTTPError(
                request.full_url,
                status,
                "test response",
                {"Set-Cookie": "must-not-appear"},
                None,
            )

    monkeypatch.setattr(
        wordpress_inventory,
        "build_opener",
        lambda *handlers: RejectingOpener(),
    )

    with pytest.raises(WordPressInventoryError, match=message) as caught:
        wordpress_inventory._default_transport(
            "GET",
            "https://saaspricinglab.com/wp-json/wp/v2/posts",
            {"Accept": "application/json"},
            15,
        )

    assert "must-not-appear" not in str(caught.value)
