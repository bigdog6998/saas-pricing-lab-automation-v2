from urllib.parse import parse_qs, urlsplit

from src.wordpress_page_diagnostic import diagnose
from src.wordpress_page_builder import PAGES, WordPressPageBuilder


class ReadOnlyFakeTransport:
    def __init__(self, inventory=None, media=None, type_items=None):
        self.calls = []
        self.inventory = list(inventory or [])
        self.media = list(media or [])
        self.type_items = list(type_items or [])

    def __call__(self, method, url, payload, headers, timeout):
        self.calls.append((method, url, payload))
        if url.endswith("/users/me?context=edit"):
            return {
                "id": 4,
                "username": "saas_automation",
                "roles": ["saas_automation"],
            }
        if "/pages/" in url:
            page_id = int(url.split("/pages/")[1].split("?")[0])
            return next(page for page in self.inventory if page["id"] == page_id)
        if "/pages?" in url:
            params = parse_qs(urlsplit(url).query)
            if params.get("per_page") == ["100"]:
                status = params.get("status[]", [""])[0]
                return [page for page in self.inventory if page["status"] == status]
            return []
        if url.endswith("/types?context=view"):
            return {
                "post": {"show_in_rest": True, "rest_base": "posts"},
                "page": {"show_in_rest": True, "rest_base": "pages"},
                "attachment": {"show_in_rest": True, "rest_base": "media"},
                "portfolio": {"show_in_rest": True, "rest_base": "portfolio"},
                "hidden_type": {"show_in_rest": False, "rest_base": "hidden"},
            }
        if "/media?" in url:
            params = parse_qs(urlsplit(url).query)
            slug = params.get("slug", [""])[0]
            return [item for item in self.media if item.get("slug") == slug]
        if "/portfolio?" in url or "/posts?" in url:
            params = parse_qs(urlsplit(url).query)
            slug = params.get("slug", [""])[0]
            rest_base = urlsplit(url).path.rsplit("/", 1)[-1]
            expected_type = "post" if rest_base == "posts" else rest_base
            return [
                item for item in self.type_items
                if item.get("slug") == slug and item.get("type") == expected_type
            ]
        raise AssertionError(f"Unexpected request: {method} {url}")


def make_builder(transport):
    return WordPressPageBuilder(
        "https://staging.saaspricinglab.com",
        "saas_automation",
        "test-app-password",
        transport=transport,
    )


def test_diagnostic_checks_all_allowlisted_slugs_using_get_only():
    transport = ReadOnlyFakeTransport()
    results = diagnose(make_builder(transport))

    assert len(results["pages"]) == len(PAGES) == 8
    assert {item["slug"] for item in results["pages"]} == {page.slug for page in PAGES}
    assert all(item["matches_found"] == 0 for item in results["pages"])
    assert results["unexpected_slug_candidates"] == []
    assert results["media_slug_conflicts"] == []
    assert results["other_content_type_slug_conflicts"] == []
    assert all(method == "GET" for method, _, _ in transport.calls)
    assert all(payload is None for _, _, payload in transport.calls)
    assert sum(url.endswith("/users/me?context=edit") for _, url, _ in transport.calls) == 1
    assert sum("/pages?" in url for _, url, _ in transport.calls) == 8 * 6 + 6
    assert sum("/media?" in url for _, url, _ in transport.calls) == len(PAGES)


def test_diagnostic_finds_page_saved_under_wordpress_modified_slug():
    candidate = {
        "id": 105,
        "slug": "privacy-policy-2",
        "status": "draft",
        "title": {"raw": "Privacy Policy"},
        "content": {"raw": PAGES[3].content},
    }
    transport = ReadOnlyFakeTransport([candidate])

    results = diagnose(make_builder(transport))

    assert results["unexpected_slug_candidates"] == [{
        "id": 105,
        "slug": "privacy-policy-2",
        "status": "draft",
        "expected_slug": "privacy-policy",
        "canonical_slug_conflict": False,
        "title_matches": True,
        "content_matches": True,
        "title_length": len(PAGES[3].title),
        "content_length": len(PAGES[3].content),
        "expected_title_length": len(PAGES[3].title),
        "expected_content_length": len(PAGES[3].content),
    }]
    assert all(method == "GET" for method, _, _ in transport.calls)
    assert not any(method != "GET" for method, _, _ in transport.calls)


def test_diagnostic_does_not_return_unrelated_page_titles_or_content():
    unrelated = {
        "id": 106,
        "slug": "private-notes",
        "status": "draft",
        "title": {"raw": "Private Notes"},
        "content": {"raw": "This private content must not be returned."},
    }
    transport = ReadOnlyFakeTransport([unrelated])

    results = diagnose(make_builder(transport))

    assert results["unexpected_slug_candidates"] == []
    assert "Private Notes" not in str(results)
    assert "private content" not in str(results)


def test_diagnostic_flags_canonical_slug_reserved_by_trashed_page():
    trashed = {
        "id": 107,
        "slug": "privacy-policy",
        "status": "trash",
        "title": {"raw": "Old Privacy Policy"},
        "content": {"raw": "Old content"},
    }
    transport = ReadOnlyFakeTransport([trashed])

    results = diagnose(make_builder(transport))

    assert results["unexpected_slug_candidates"] == [{
        "id": 107,
        "slug": "privacy-policy",
        "status": "trash",
        "expected_slug": None,
        "canonical_slug_conflict": True,
    }]
    assert all(method == "GET" for method, _, _ in transport.calls)
    assert all(payload is None for _, _, payload in transport.calls)


def test_diagnostic_finds_media_item_reserving_managed_page_slug():
    attachment = {
        "id": 208,
        "slug": "privacy-policy",
        "status": "inherit",
        "media_type": "image",
        "mime_type": "image/png",
    }
    transport = ReadOnlyFakeTransport(media=[attachment])

    results = diagnose(make_builder(transport))

    assert results["media_slug_conflicts"] == [{
        "id": 208,
        "slug": "privacy-policy",
        "status": "inherit",
        "media_type": "image",
        "mime_type": "image/png",
        "conflicts_with_page_slug": "privacy-policy",
    }]
    assert all(method == "GET" for method, _, _ in transport.calls)
    assert all(payload is None for _, _, payload in transport.calls)


def test_diagnostic_finds_other_registered_content_type_slug_conflict():
    item = {
        "id": 309,
        "slug": "privacy-policy",
        "status": "publish",
        "type": "portfolio",
    }
    transport = ReadOnlyFakeTransport(type_items=[item])

    results = diagnose(make_builder(transport))

    assert results["other_content_type_slug_conflicts"] == [{
        "content_type_endpoint": "portfolio",
        "id": 309,
        "slug": "privacy-policy",
        "status": "publish",
        "type": "portfolio",
        "conflicts_with_page_slug": "privacy-policy",
    }]
    assert all(method == "GET" for method, _, _ in transport.calls)
    assert all(payload is None for _, _, payload in transport.calls)
    assert not any("/hidden?" in url for _, url, _ in transport.calls)
