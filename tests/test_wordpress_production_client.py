import pytest

from src.wordpress_production_client import WordPressProductionClient
from src.wordpress_client import WordPressConflictError, WordPressError, WordPressUncertainResult


class FakeProductionWordPress:
    def __init__(self):
        self.posts = []
        self.post_calls = 0
        self.fail_after_create = False
        self.bad_readback = False

    def transport(self, method, url, payload, headers, timeout):
        from urllib.parse import parse_qs, urlsplit

        assert headers["Authorization"].startswith("Basic ")
        path = urlsplit(url).path
        if method == "GET" and path.endswith("/users/me"):
            return {
                "id": 42,
                "username": "saas_publisher",
                "roles": ["saas_publisher"],
                "capabilities": {
                    "read": True,
                    "edit_posts": True,
                    "publish_posts": True,
                },
            }
        if method == "GET" and path.endswith("/posts"):
            query = parse_qs(urlsplit(url).query)
            slug = query.get("slug", [""])[0]
            return [post for post in self.posts if post["slug"] == slug]
        if method == "GET" and "/posts/" in path:
            post_id = int(path.rsplit("/", 1)[1])
            post = next((item for item in self.posts if item["id"] == post_id), {})
            if self.bad_readback and post:
                post = {**post, "content": {"raw": "changed"}}
            return post
        assert method == "POST"
        self.post_calls += 1
        post = {
            "id": 501,
            "slug": payload["slug"],
            "status": payload["status"],
            "title": {"raw": payload["title"]},
            "content": {"raw": payload["content"]},
        }
        self.posts.append(post)
        if self.fail_after_create:
            raise TimeoutError("lost response")
        return {"id": 501}


def make_client(fake):
    return WordPressProductionClient(
        "https://saaspricinglab.com",
        "saas_publisher",
        "application-password",
        transport=fake.transport,
    )


def test_production_client_accepts_only_exact_live_site_and_dedicated_account():
    with pytest.raises(ValueError, match="exact approved HTTPS site"):
        WordPressProductionClient(
            "https://staging.saaspricinglab.com",
            "saas_publisher",
            "password",
        )
    with pytest.raises(ValueError, match="dedicated saas_publisher"):
        WordPressProductionClient(
            "https://saaspricinglab.com",
            "saas_automation",
            "password",
        )


def test_production_client_rejects_unsafe_live_site_urls():
    for url in (
        "http://saaspricinglab.com",
        "https://www.saaspricinglab.com",
        "https://saaspricinglab.com:444",
        "https://user:pass@saaspricinglab.com",
        "https://saaspricinglab.com/?next=evil.example",
    ):
        with pytest.raises(ValueError, match="exact approved HTTPS site"):
            WordPressProductionClient(url, "saas_publisher", "password")


def test_identity_check_requires_exact_role_and_publish_capability():
    fake = FakeProductionWordPress()
    identity = make_client(fake).verify_current_user()
    assert identity["username"] == "saas_publisher"
    assert identity["capabilities_verified"] == ["edit_posts", "publish_posts", "read"]

    original = fake.transport

    def no_publish_capability(method, url, payload, headers, timeout):
        result = original(method, url, payload, headers, timeout)
        if method == "GET" and url.split("?", 1)[0].endswith("/users/me"):
            result["capabilities"]["publish_posts"] = False
        return result

    fake.transport = no_publish_capability
    with pytest.raises(WordPressError, match="identity, role, or publishing capabilities"):
        make_client(fake).verify_current_user()
    assert fake.post_calls == 0


def test_create_published_post_verifies_live_status_and_content():
    fake = FakeProductionWordPress()
    result = make_client(fake).create_published_post(
        "crm-pricing", "CRM Pricing Guide", "<p>Verified content</p>"
    )
    assert result == {
        "post_id": 501,
        "slug": "spl-crm-pricing",
        "status": "publish",
        "recovered": False,
    }
    assert fake.post_calls == 1
    assert fake.posts[0]["status"] == "publish"


def test_existing_identical_published_post_is_recovered_without_second_post():
    fake = FakeProductionWordPress()
    client = make_client(fake)
    first = client.create_published_post(
        "crm-pricing", "CRM Pricing Guide", "<p>Verified content</p>"
    )
    second = client.create_published_post(
        "crm-pricing", "CRM Pricing Guide", "<p>Verified content</p>"
    )
    assert first["post_id"] == second["post_id"] == 501
    assert second["recovered"] is True
    assert fake.post_calls == 1


def test_conflicting_existing_post_blocks_publish():
    fake = FakeProductionWordPress()
    fake.posts.append({
        "id": 502,
        "slug": "spl-crm-pricing",
        "status": "draft",
        "title": {"raw": "Different title"},
        "content": {"raw": "Different content"},
    })
    with pytest.raises(WordPressConflictError, match="different content or status"):
        make_client(fake).create_published_post(
            "crm-pricing", "CRM Pricing Guide", "<p>Verified content</p>"
        )
    assert fake.post_calls == 0


def test_uncertain_post_response_recovers_exact_post_without_reposting():
    fake = FakeProductionWordPress()
    fake.fail_after_create = True
    result = make_client(fake).create_published_post(
        "crm-pricing", "CRM Pricing Guide", "<p>Verified content</p>"
    )
    assert result["post_id"] == 501
    assert result["recovered"] is True
    assert fake.post_calls == 1


def test_unverifiable_live_post_is_never_reported_as_success_or_reposted():
    fake = FakeProductionWordPress()
    fake.bad_readback = True
    with pytest.raises(WordPressUncertainResult, match="could not be verified exactly"):
        make_client(fake).create_published_post(
            "crm-pricing", "CRM Pricing Guide", "<p>Verified content</p>"
        )
    assert fake.post_calls == 1
