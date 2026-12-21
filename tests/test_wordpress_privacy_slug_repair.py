from urllib.parse import parse_qs, urlsplit

import pytest

from src.wordpress_page_builder import PAGES, PageBuilderConflictError, WordPressPageBuilder
from src.wordpress_privacy_slug_repair import PAGE_ID, repair


SPEC = next(page for page in PAGES if page.slug == "privacy-policy")


class RepairTransport:
    def __init__(self):
        self.page = {
            "id": PAGE_ID, "slug": "privacy-policy-2", "status": "draft",
            "title": {"raw": SPEC.title}, "content": {"raw": SPEC.content},
        }
        self.other = {
            "id": 39, "slug": "privacy-policy-3", "status": "draft",
            "title": {"raw": SPEC.title}, "content": {"raw": SPEC.content},
        }
        self.calls = []

    def __call__(self, method, url, payload, headers, timeout):
        self.calls.append((method, url, payload))
        if url.endswith("/users/me?context=edit"):
            return {"id": 4, "username": "saas_automation", "roles": ["saas_automation"]}
        if "/pages?" in url:
            params = parse_qs(urlsplit(url).query)
            slug = params.get("slug", [""])[0]
            status = params.get("status[]", [""])[0]
            records = [self.page, self.other]
            return [p for p in records if p["slug"] == slug and p["status"] == status]
        if url.startswith("https://staging.saaspricinglab.com/wp-json/wp/v2/pages/35?"):
            return dict(self.page)
        if method == "POST" and url.endswith("/pages/35"):
            self.page.update(payload)
            return {"id": PAGE_ID}
        raise AssertionError((method, url))


def make_builder(transport):
    return WordPressPageBuilder(
        "https://staging.saaspricinglab.com", "saas_automation",
        "test-password", transport=transport,
    )


def test_repairs_only_verified_page_35_and_preserves_page_39():
    transport = RepairTransport()
    result = repair(make_builder(transport))
    assert result == {
        "page_id": 35,
        "old_slug": "privacy-policy-2",
        "new_slug": "privacy-policy",
        "status": "draft",
        "title_unchanged": True,
        "content_unchanged": True,
        "published": False,
    }
    posts = [call for call in transport.calls if call[0] == "POST"]
    assert len(posts) == 1
    assert posts[0][1].endswith("/pages/35")
    assert posts[0][2] == {"slug": "privacy-policy"}
    assert transport.page["slug"] == "privacy-policy"
    assert transport.page["status"] == "draft"
    assert transport.other["slug"] == "privacy-policy-3"


@pytest.mark.parametrize("field,value", [
    ("slug", "unexpected-slug"),
    ("status", "publish"),
    ("title", {"raw": "Different title"}),
    ("content", {"raw": "Different content"}),
])
def test_mismatched_candidate_is_never_modified(field, value):
    transport = RepairTransport()
    transport.page[field] = value
    with pytest.raises(PageBuilderConflictError):
        repair(make_builder(transport))
    assert not any(call[0] == "POST" for call in transport.calls)


def test_existing_canonical_slug_blocks_repair():
    transport = RepairTransport()
    transport.page["slug"] = "privacy-policy"
    with pytest.raises(PageBuilderConflictError):
        repair(make_builder(transport))
    assert not any(call[0] == "POST" for call in transport.calls)


def test_uncertain_slug_update_recovers_by_read_only_verification():
    from src.wordpress_page_builder import PageBuilderTransportError

    class AppliedThenDisconnected(RepairTransport):
        def __call__(self, method, url, payload, headers, timeout):
            result = super().__call__(method, url, payload, headers, timeout)
            if method == "POST" and url.endswith("/pages/35"):
                raise PageBuilderTransportError("connection dropped after update")
            return result

    transport = AppliedThenDisconnected()
    result = repair(make_builder(transport))
    assert result["new_slug"] == "privacy-policy"
    assert transport.page["slug"] == "privacy-policy"
    assert sum(call[0] == "POST" for call in transport.calls) == 1
    assert sum(
        call[0] == "GET" and "/pages/35?" in call[1]
        for call in transport.calls
    ) >= 1
