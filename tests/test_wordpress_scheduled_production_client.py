from datetime import datetime, timedelta, timezone

import pytest

from src.wordpress_client import (
    WordPressConflictError,
    WordPressError,
    WordPressUncertainResult,
)
from src.wordpress_scheduled_production_client import (
    WordPressScheduledProductionClient,
)


class FakeScheduledWordPress:
    def __init__(self):
        self.posts = []
        self.post_calls = 0
        self.fail_after_create = False
        self.bad_readback = False
        self.bad_capabilities = False

    def transport(self, method, url, payload, headers, timeout):
        from urllib.parse import parse_qs, urlsplit

        assert headers["Authorization"].startswith("Basic ")
        path = urlsplit(url).path
        if method == "GET" and path.endswith("/users/me"):
            capabilities = {
                "read": True,
                "edit_posts": True,
                "publish_posts": not self.bad_capabilities,
            }
            return {
                "id": 42,
                "username": "saas_publisher",
                "roles": ["saas_publisher"],
                "capabilities": capabilities,
            }
        if method == "GET" and path.endswith("/posts"):
            slug = parse_qs(urlsplit(url).query).get("slug", [""])[0]
            return [post for post in self.posts if post["slug"] == slug]
        if method == "GET" and "/posts/" in path:
            post_id = int(path.rsplit("/", 1)[1])
            post = next((item for item in self.posts if item["id"] == post_id), {})
            if self.bad_readback and post:
                return {**post, "date_gmt": "2099-01-01T00:00:00"}
            return post
        assert method == "POST"
        self.post_calls += 1
        post = {
            "id": 501,
            "slug": payload["slug"],
            "status": payload["status"],
            "title": {"raw": payload["title"]},
            "content": {"raw": payload["content"]},
            "date_gmt": payload["date_gmt"],
        }
        self.posts.append(post)
        if self.fail_after_create:
            raise TimeoutError("simulated lost response")
        return {"id": 501}


def make_client(fake):
    return WordPressScheduledProductionClient(
        "https://saaspricinglab.com",
        "saas_publisher",
        "application-password",
        transport=fake.transport,
    )


def future_release():
    return datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=2)


def test_creates_future_post_with_exact_utc_release_and_readback():
    fake = FakeScheduledWordPress()
    scheduled_at = future_release()
    result = make_client(fake).create_scheduled_post(
        "crm-pricing", "CRM Pricing Guide", "<p>Reviewed content</p>", scheduled_at
    )
    assert result["post_id"] == 501
    assert result["status"] == "future"
    assert result["date_gmt"] == scheduled_at.strftime("%Y-%m-%dT%H:%M:%S")
    assert fake.posts[0]["status"] == "future"
    assert fake.posts[0]["date_gmt"] == result["date_gmt"]
    assert fake.post_calls == 1


@pytest.mark.parametrize(
    "scheduled_at",
    [
        datetime.now() + timedelta(days=1),
        datetime.now(timezone.utc) - timedelta(minutes=1),
        datetime.now(timezone(timedelta(hours=2))) + timedelta(days=1),
        "2027-01-01T00:00:00Z",
    ],
)
def test_rejects_naive_past_or_non_utc_schedule(scheduled_at):
    fake = FakeScheduledWordPress()
    with pytest.raises(ValueError):
        make_client(fake).create_scheduled_post(
            "crm-pricing", "CRM Pricing Guide", "<p>Reviewed content</p>", scheduled_at
        )
    assert fake.post_calls == 0


def test_identical_scheduled_post_is_recovered_without_duplicate():
    fake = FakeScheduledWordPress()
    client = make_client(fake)
    scheduled_at = future_release()
    first = client.create_scheduled_post(
        "crm-pricing", "CRM Pricing Guide", "<p>Reviewed content</p>", scheduled_at
    )
    second = client.create_scheduled_post(
        "crm-pricing", "CRM Pricing Guide", "<p>Reviewed content</p>", scheduled_at
    )
    assert first["post_id"] == second["post_id"] == 501
    assert second["recovered"] is True
    assert fake.post_calls == 1


def test_conflicting_status_or_release_time_blocks_second_create():
    fake = FakeScheduledWordPress()
    fake.posts.append({
        "id": 502,
        "slug": "spl-crm-pricing",
        "status": "publish",
        "title": {"raw": "CRM Pricing Guide"},
        "content": {"raw": "<p>Reviewed content</p>"},
        "date_gmt": "2027-01-01T00:00:00",
    })
    with pytest.raises(WordPressConflictError, match="different content, status, or release time"):
        make_client(fake).create_scheduled_post(
            "crm-pricing", "CRM Pricing Guide", "<p>Reviewed content</p>", future_release()
        )
    assert fake.post_calls == 0


def test_uncertain_create_recovers_matching_future_post_without_reposting():
    fake = FakeScheduledWordPress()
    fake.fail_after_create = True
    result = make_client(fake).create_scheduled_post(
        "crm-pricing", "CRM Pricing Guide", "<p>Reviewed content</p>", future_release()
    )
    assert result["recovered"] is True
    assert result["status"] == "future"
    assert fake.post_calls == 1


def test_bad_readback_is_uncertain_and_never_reposted():
    fake = FakeScheduledWordPress()
    fake.bad_readback = True
    with pytest.raises(WordPressUncertainResult, match="could not be verified exactly"):
        make_client(fake).create_scheduled_post(
            "crm-pricing", "CRM Pricing Guide", "<p>Reviewed content</p>", future_release()
        )
    assert fake.post_calls == 1


def test_missing_publish_capability_blocks_before_post():
    fake = FakeScheduledWordPress()
    fake.bad_capabilities = True
    with pytest.raises(WordPressError, match="identity, role, or publishing capabilities"):
        make_client(fake).create_scheduled_post(
            "crm-pricing", "CRM Pricing Guide", "<p>Reviewed content</p>", future_release()
        )
    assert fake.post_calls == 0
