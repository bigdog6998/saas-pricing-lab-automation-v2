import pytest

from src.wordpress_client import (
    WordPressConflictError,
    WordPressDraftClient,
    WordPressResponseError,
    WordPressUncertainResult,
)


class FakeWordPress:
    def __init__(self):
        self.posts = []
        self.post_calls = 0
        self.fail_after_create = False
        self.fail_before_create = False
        self.bad_verification = False

    def transport(self, method, url, payload, headers, timeout):
        from urllib.parse import parse_qs, urlsplit

        assert headers["Authorization"].startswith("Basic ")
        assert timeout == 15
        if method == "GET":
            query = parse_qs(urlsplit(url).query)
            if urlsplit(url).path.rstrip("/").endswith("/users/me"):
                return {"id": 9, "username": "saas_automation", "roles": ["saas_automation"]}
            if urlsplit(url).path.rstrip("/").endswith("/posts/101"):
                return next((post for post in self.posts if post["id"] == 101), {})
            if "slug" in query:
                slug = query["slug"][0]
                status_filter = query.get("status", ["any"])[0]
                matches = [
                    post for post in self.posts
                    if post["slug"] == slug
                ]
                if status_filter == "any":
                    matches = [
                        post for post in matches
                        if post["status"] != "trash"
                    ]
                else:
                    matches = [
                        post for post in matches
                        if post["status"] == status_filter
                    ]
                return matches
            if "search" in query:
                term = query["search"][0]
                return [
                    post for post in self.posts
                    if post["title"].get("raw") == term
                ]
            raise AssertionError("Unexpected read-only post query")

        assert method == "POST"
        self.post_calls += 1
        if self.fail_before_create:
            raise TimeoutError("simulated connection timeout")
        post = {
            "id": 101,
            "slug": payload["slug"],
            "status": payload["status"],
            "title": {"raw": payload["title"]},
            "content": {"raw": payload["content"]},
            **({"excerpt": {"raw": payload["excerpt"]}} if "excerpt" in payload else {}),
            **({"featured_media": payload["featured_media"]} if "featured_media" in payload else {}),
        }
        self.posts.append(post)
        if self.fail_after_create:
            raise TimeoutError("simulated lost response")
        if self.bad_verification:
            self.posts[0]["content"]["raw"] = "different content"
        return {"id": 101}


def make_client(fake):
    return WordPressDraftClient(
        "https://staging.saaspricinglab.com",
        "saas_automation",
        "application-password",
        transport=fake.transport,
    )


def test_production_site_url_is_rejected_by_draft_client():
    with pytest.raises(ValueError, match="approved HTTPS site URL"):
        WordPressDraftClient(
            "https://saaspricinglab.com", "user", "password"
        )


def test_staging_site_url_is_approved():
    client = WordPressDraftClient(
        "https://staging.saaspricinglab.com", "user", "password"
    )
    assert client.api_root == "https://staging.saaspricinglab.com/wp-json/wp/v2"


def test_creates_and_verifies_a_draft():
    fake = FakeWordPress()
    result = make_client(fake).create_draft(
        "crm-pricing", "CRM Pricing Guide", "<p>Verified content</p>"
    )
    assert result == {
        "post_id": 101,
        "slug": "spl-crm-pricing",
        "status": "draft",
        "recovered": False,
    }
    assert fake.post_calls == 1
    assert fake.posts[0]["status"] == "draft"


def test_existing_identical_draft_is_recovered_without_posting():
    fake = FakeWordPress()
    client = make_client(fake)
    first = client.create_draft("crm-pricing", "CRM Pricing Guide", "<p>Content</p>")
    second = client.create_draft("crm-pricing", "CRM Pricing Guide", "<p>Content</p>")
    assert first["post_id"] == second["post_id"] == 101
    assert second["recovered"] is True
    assert fake.post_calls == 1


def test_existing_topic_marker_with_different_content_is_blocked():
    fake = FakeWordPress()
    client = make_client(fake)
    client.create_draft("crm-pricing", "CRM Pricing Guide", "<p>Original</p>")
    with pytest.raises(WordPressConflictError, match="different content"):
        client.create_draft("crm-pricing", "CRM Pricing Guide", "<p>Changed</p>")
    assert fake.post_calls == 1


def test_timeout_after_wordpress_accepts_post_recovers_remote_draft():
    fake = FakeWordPress()
    fake.fail_after_create = True
    result = make_client(fake).create_draft(
        "crm-pricing", "CRM Pricing Guide", "<p>Content</p>"
    )
    assert result["post_id"] == 101
    assert result["recovered"] is True
    assert fake.post_calls == 1


def test_timeout_before_acceptance_is_uncertain_and_never_reposts():
    fake = FakeWordPress()
    fake.fail_before_create = True
    with pytest.raises(WordPressUncertainResult, match="No second create request"):
        make_client(fake).create_draft(
            "crm-pricing", "CRM Pricing Guide", "<p>Content</p>"
        )
    assert fake.post_calls == 1
    assert fake.posts == []


def test_unverifiable_created_post_is_not_reported_as_success():
    fake = FakeWordPress()
    fake.bad_verification = True
    with pytest.raises(WordPressUncertainResult, match="could not be verified"):
        make_client(fake).create_draft(
            "crm-pricing", "CRM Pricing Guide", "<p>Content</p>"
        )
    assert fake.post_calls == 1


def test_created_draft_is_verified_by_returned_id_not_collection_listing():
    fake = FakeWordPress()
    client = make_client(fake)

    # Simulate a WordPress role/installation where the collection endpoint
    # hides drafts, but the post returned by POST is readable directly by ID.
    original_transport = fake.transport

    def filtered_transport(method, url, payload, headers, timeout):
        from urllib.parse import urlsplit, parse_qs
        if method == "GET" and urlsplit(url).path.endswith("/posts"):
            query = parse_qs(urlsplit(url).query)
            if "slug" in query:
                return []
        return original_transport(method, url, payload, headers, timeout)

    client.transport = filtered_transport
    result = client.create_draft(
        "crm-pricing", "CRM Pricing Guide", "<p>Content</p>"
    )

    assert result["post_id"] == 101
    assert result["status"] == "draft"
    assert result["recovered"] is False
    assert fake.post_calls == 1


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
def test_rejects_unapproved_or_unsafe_site_urls(url):
    with pytest.raises(ValueError, match="approved HTTPS"):
        WordPressDraftClient(url, "user", "password")


def test_rejects_invalid_topic_marker_and_empty_article():
    fake = FakeWordPress()
    client = make_client(fake)
    with pytest.raises(ValueError, match="Topic ID"):
        client.create_draft("../other-site", "Title", "Content")
    with pytest.raises(ValueError, match="content"):
        client.create_draft("valid-topic", "Title", " ")
    assert fake.post_calls == 0


def test_rejects_duplicate_remote_marker_records():
    fake = FakeWordPress()
    client = make_client(fake)
    client.create_draft("crm-pricing", "CRM Pricing Guide", "<p>Content</p>")
    fake.posts.append(dict(fake.posts[0], id=102))
    with pytest.raises(WordPressConflictError, match="Multiple"):
        client.create_draft("crm-pricing", "CRM Pricing Guide", "<p>Content</p>")
    assert fake.post_calls == 1


def test_definite_wordpress_http_error_is_not_treated_as_ambiguous_timeout():
    fake = FakeWordPress()

    def reject_post(method, url, payload, headers, timeout):
        if method == "POST":
            raise WordPressResponseError("HTTP rejection")
        return []

    client = WordPressDraftClient(
        "https://staging.saaspricinglab.com", "user", "password",
        transport=reject_post,
    )
    with pytest.raises(WordPressResponseError):
        client.create_draft("crm-pricing", "CRM Pricing Guide", "<p>Content</p>")


def test_definite_http_rejection_is_not_retried_as_ambiguous():
    from urllib.error import HTTPError
    from src.wordpress_client import _default_transport

    def reject(*args, **kwargs):
        raise HTTPError(
            "https://saaspricinglab.com/wp-json/wp/v2/posts",
            403,
            "forbidden",
            hdrs=None,
            fp=None,
        )

    import src.wordpress_client as wordpress_client
    original = wordpress_client.build_opener

    class RejectingOpener:
        def open(self, *args, **kwargs):
            return reject(*args, **kwargs)

    wordpress_client.build_opener = lambda *args: RejectingOpener()
    try:
        with pytest.raises(WordPressResponseError):
            _default_transport("POST", "https://saaspricinglab.com/wp-json/wp/v2/posts",
                               {"status": "draft"}, {}, 10)
    finally:
        wordpress_client.build_opener = original


def test_authenticated_client_rejects_redirects():
    from src.wordpress_client import _NoRedirectHandler

    handler = _NoRedirectHandler()
    redirected = handler.redirect_request(
        None, None, 302, "Found", {}, "https://attacker.example/collect"
    )
    assert redirected is None



def test_failed_readback_after_successful_create_is_recorded_as_uncertain():
    from src.wordpress_client import WordPressTransportError

    calls = {"get": 0, "post": 0}

    def transport(method, url, payload, headers, timeout):
        if method == "GET":
            calls["get"] += 1
            if calls["get"] == 1:
                return []
            raise WordPressTransportError("simulated read-back outage")
        calls["post"] += 1
        return {"id": 101}

    client = WordPressDraftClient(
        "https://staging.saaspricinglab.com", "user", "password",
        transport=transport,
    )
    with pytest.raises(WordPressUncertainResult, match="verification failed"):
        client.create_draft(
            "crm-pricing", "CRM Pricing Guide", "<p>Content</p>"
        )

    assert calls == {"get": 2, "post": 1}



def test_existing_published_post_is_never_treated_as_a_verified_draft():
    fake = FakeWordPress()
    client = make_client(fake)
    client.create_draft("crm-pricing", "CRM Pricing Guide", "<p>Content</p>")
    fake.posts[0]["status"] = "publish"

    with pytest.raises(WordPressConflictError, match="different content"):
        client.create_draft(
            "crm-pricing", "CRM Pricing Guide", "<p>Content</p>"
        )

    # The fake honors the API status filter: the published record is visible
    # only because _lookup requests status=any. No duplicate POST is allowed.
    assert fake.post_calls == 1
    assert len(fake.posts) == 1



def test_read_only_identity_verification_accepts_saas_automation_role():
    calls = []

    def transport(method, url, payload, headers, timeout):
        calls.append((method, url, payload))
        return {"id": 7, "username": "saas_automation", "roles": ["saas_automation"]}

    client = WordPressDraftClient(
        "https://staging.saaspricinglab.com", "saas_automation",
        "application-password", transport=transport,
    )
    result = client.verify_current_user()

    assert result == {
        "user_id": 7,
        "username": "saas_automation",
        "roles": ["saas_automation"],
        "read_only": True,
    }
    assert len(calls) == 1
    assert calls[0][0] == "GET"
    assert calls[0][1].endswith("/users/me?context=edit")
    assert calls[0][2] is None


@pytest.mark.parametrize(
    "response",
    [
        {"id": 7, "username": "different-user", "roles": ["saas_automation"]},
        {"id": 7, "username": "saas_automation", "roles": ["administrator"]},
        {"id": 7, "username": "saas_automation", "roles": ["saas_automation", "administrator"]},
        {"id": 0, "username": "saas_automation", "roles": ["saas_automation"]},
        {"id": 7, "username": "saas_automation", "roles": "contributor"},
    ],
)
def test_read_only_identity_verification_rejects_unexpected_account(response):
    from src.wordpress_client import WordPressError

    calls = []

    def transport(method, url, payload, headers, timeout):
        calls.append(method)
        return response

    client = WordPressDraftClient(
        "https://staging.saaspricinglab.com", "saas_automation",
        "application-password", transport=transport,
    )
    with pytest.raises(WordPressError, match="did not match"):
        client.verify_current_user()

    assert calls == ["GET"]

def test_read_only_diagnostic_reports_exact_match_without_writing():
    fake = FakeWordPress()
    client = make_client(fake)
    client.create_draft("crm-pricing", "CRM Pricing Guide", "<p>Verified content</p>")
    result = client.inspect_draft(
        "crm-pricing", "CRM Pricing Guide", "<p>Verified content</p>"
    )
    assert result["count"] == 1
    assert result["slug_matches"] is True
    assert result["status"] == "draft"
    assert result["title_matches"] is True
    assert result["content_matches"] is True
    assert result["matches"] is True
    assert fake.post_calls == 1


def test_read_only_diagnostic_exposes_only_safe_mismatch_flags():
    fake = FakeWordPress()
    client = make_client(fake)
    client.create_draft("crm-pricing", "CRM Pricing Guide", "<p>Original</p>")
    result = client.inspect_draft(
        "crm-pricing", "CRM Pricing Guide", "<p>Expected different content</p>"
    )
    assert result["title_matches"] is True
    assert result["content_matches"] is False
    assert "content" not in result
    assert fake.post_calls == 1



def test_read_only_diagnostic_finds_exact_title_when_wordpress_slug_differs():
    fake = FakeWordPress()
    client = make_client(fake)
    client.create_draft("crm-pricing", "CRM Pricing Guide", "<p>Verified content</p>")
    fake.posts[0]["slug"] = "test-only-saas-pricing-lab-staging-draft-verification"
    result = client.inspect_draft(
        "crm-pricing", "CRM Pricing Guide", "<p>Verified content</p>"
    )
    assert result["count"] == 1
    assert result["lookup_method"] == "exact_title_fallback"
    assert result["actual_slug"] == "test-only-saas-pricing-lab-staging-draft-verification"
    assert result["slug_matches"] is False
    assert result["title_matches"] is True
    assert result["content_matches"] is True
    assert result["matches"] is False
    assert fake.post_calls == 1


def test_read_only_post_id_lookup_returns_safe_metadata_without_content():
    calls = []

    def transport(method, url, payload, headers, timeout):
        from urllib.parse import urlsplit, parse_qs
        calls.append((method, url, payload))
        assert method == "GET"
        assert payload is None
        if "/users/me?" in url:
            return {"id": 7, "username": "saas_automation", "roles": ["saas_automation"]}
        parsed = urlsplit(url)
        assert parsed.path.endswith("/posts/15")
        assert parse_qs(parsed.query) == {
            "context": ["edit"], "_fields": ["id,slug,status,title"]
        }
        return {
            "id": 15,
            "slug": "test-only-staging-draft",
            "status": "draft",
            "title": {"raw": "TEST ONLY — SaaS Pricing Lab staging draft verification (DO NOT PUBLISH)"},
        }

    client = WordPressDraftClient(
        "https://staging.saaspricinglab.com", "saas_automation",
        "application-password", transport=transport,
    )
    identity = client.verify_current_user()
    result = client.inspect_post_by_id(
        15,
        "TEST ONLY — SaaS Pricing Lab staging draft verification (DO NOT PUBLISH)",
    )

    assert identity["read_only"] is True
    assert result["post_id"] == 15
    assert result["id_matches"] is True
    assert result["status"] == "draft"
    assert result["title_matches"] is True
    assert "content" not in result
    assert len(calls) == 2
    assert all(call[0] == "GET" for call in calls)


@pytest.mark.parametrize("post_id", [0, -1, True, "15"])
def test_read_only_post_id_lookup_rejects_invalid_ids(post_id):
    fake = FakeWordPress()
    client = make_client(fake)
    with pytest.raises(ValueError, match="positive integer"):
        client.inspect_post_by_id(post_id, "A test title")
    assert fake.post_calls == 0


def test_verify_current_user_requires_matching_saas_automation_identity():
    fake = FakeWordPress()
    client = make_client(fake)
    result = client.verify_current_user()
    assert result == {
        "user_id": 9,
        "username": "saas_automation",
        "roles": ["saas_automation"],
        "read_only": True,
    }


def test_verify_current_user_rejects_admin_role():
    fake = FakeWordPress()
    original = fake.transport
    def admin_transport(method, url, payload, headers, timeout):
        if method == "GET" and urlsplit(url).path.rstrip("/").endswith("/users/me"):
            return {"id": 9, "username": "saas_automation", "roles": ["administrator"]}
        return original(method, url, payload, headers, timeout)
    from urllib.parse import urlsplit
    client = make_client(fake)
    client.transport = admin_transport
    with pytest.raises(Exception, match="SaaS Automation account"):
        client.verify_current_user()


def test_draft_collection_lookups_explicitly_request_draft_status():
    from urllib.parse import parse_qs, urlsplit

    queries = []

    def transport(method, url, payload, headers, timeout):
        assert method == "GET"
        query = parse_qs(urlsplit(url).query)
        queries.append(query)
        return []

    client = WordPressDraftClient(
        "https://staging.saaspricinglab.com",
        "saas_automation",
        "application-password",
        transport=transport,
    )
    result = client.inspect_draft(
        "crm-pricing", "CRM Pricing Guide", "<p>Content</p>"
    )

    assert result["count"] == 0
    assert len(queries) == 2
    assert queries[0]["status"] == ["draft"]
    assert queries[1]["status"] == ["draft"]



def test_excerpt_is_sent_and_verified_as_part_of_draft_content():
    fake = FakeWordPress()
    client = make_client(fake)
    excerpt = "A concise pricing summary."
    result = client.create_draft(
        "crm-pricing", "CRM Pricing Guide", "<p>Content</p>", excerpt=excerpt
    )
    assert result["post_id"] == 101
    assert fake.posts[0]["excerpt"]["raw"] == excerpt
    assert fake.post_calls == 1


def test_invalid_excerpt_is_rejected_before_wordpress_write():
    fake = FakeWordPress()
    with pytest.raises(ValueError, match="excerpt"):
        make_client(fake).create_draft(
            "crm-pricing", "CRM Pricing Guide", "<p>Content</p>", excerpt=123
        )
    assert fake.post_calls == 0


def test_different_existing_excerpt_is_a_conflict():
    fake = FakeWordPress()
    client = make_client(fake)
    client.create_draft(
        "crm-pricing", "CRM Pricing Guide", "<p>Content</p>", excerpt="Original excerpt"
    )
    with pytest.raises(WordPressConflictError, match="different content"):
        client.create_draft(
            "crm-pricing", "CRM Pricing Guide", "<p>Content</p>", excerpt="Changed excerpt"
        )
    assert fake.post_calls == 1


def test_featured_media_is_attached_and_verified_on_the_draft():
    fake = FakeWordPress()
    result = make_client(fake).create_draft(
        "crm-pricing", "CRM Pricing Guide", "<p>Content</p>",
        featured_media=55,
    )
    assert result["post_id"] == 101
    assert fake.posts[0]["featured_media"] == 55
    assert fake.post_calls == 1




def test_existing_draft_with_unrequested_excerpt_is_a_conflict():
    fake = FakeWordPress()
    client = make_client(fake)
    client.create_draft("crm-pricing", "CRM Pricing Guide", "<p>Content</p>")
    fake.posts[0]["excerpt"] = {"raw": "Unexpected excerpt"}

    with pytest.raises(WordPressConflictError, match="different content"):
        client.create_draft("crm-pricing", "CRM Pricing Guide", "<p>Content</p>")

    assert fake.post_calls == 1


def test_existing_draft_with_unrequested_featured_media_is_a_conflict():
    fake = FakeWordPress()
    client = make_client(fake)
    client.create_draft("crm-pricing", "CRM Pricing Guide", "<p>Content</p>")
    fake.posts[0]["featured_media"] = 55

    with pytest.raises(WordPressConflictError, match="different content"):
        client.create_draft("crm-pricing", "CRM Pricing Guide", "<p>Content</p>")

    assert fake.post_calls == 1


def test_invalid_featured_media_id_is_rejected_before_wordpress_write():
    fake = FakeWordPress()
    with pytest.raises(ValueError, match="Featured media ID"):
        make_client(fake).create_draft(
            "crm-pricing", "CRM Pricing Guide", "<p>Content</p>",
            featured_media=True,
        )
    assert fake.post_calls == 0



@pytest.mark.parametrize("transport_name", ["_default_transport", "_default_media_transport"])
@pytest.mark.parametrize("status_code", [301, 302, 307, 308])
def test_redirect_response_is_uncertain_for_authenticated_writes(
    monkeypatch, transport_name, status_code
):
    from urllib.error import HTTPError
    import src.wordpress_client as wordpress_client

    def reject_redirect(*args, **kwargs):
        raise HTTPError(
            "https://staging.saaspricinglab.com/wp-json/wp/v2/posts",
            status_code,
            "redirect",
            hdrs=None,
            fp=None,
        )

    class RedirectingOpener:
        def open(self, *args, **kwargs):
            return reject_redirect(*args, **kwargs)

    monkeypatch.setattr(
        wordpress_client, "build_opener",
        lambda *args: RedirectingOpener(),
    )
    transport = getattr(wordpress_client, transport_name)

    with pytest.raises(wordpress_client.WordPressTransportError, match="redirected"):
        if transport_name == "_default_transport":
            transport(
                "POST",
                "https://staging.saaspricinglab.com/wp-json/wp/v2/posts",
                {"status": "draft"},
                {"Authorization": "Basic test"},
                10,
            )
        else:
            transport(
                "POST",
                "https://staging.saaspricinglab.com/wp-json/wp/v2/media",
                b"image-bytes",
                {"Authorization": "Basic test"},
                10,
            )


def test_client_rejects_non_dedicated_username_before_network_access():
    with pytest.raises(ValueError, match="dedicated saas_automation account"):
        WordPressDraftClient(
            "https://staging.saaspricinglab.com",
            "site-user",
            "application-password",
        )


def test_trashed_post_marker_blocks_recreation():
    fake = FakeWordPress()
    fake.posts.append({
        "id": 102,
        "slug": "spl-crm-pricing",
        "status": "trash",
        "title": {"raw": "Old CRM Pricing"},
        "content": {"raw": "Old content"},
        "excerpt": {"raw": ""},
        "featured_media": 0,
    })
    client = make_client(fake)

    with pytest.raises(WordPressConflictError, match="already uses this topic marker"):
        client.create_draft("crm-pricing", "CRM Pricing", "New content")

    assert fake.post_calls == 0
