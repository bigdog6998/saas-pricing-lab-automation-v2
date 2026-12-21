import pytest

import src.wordpress_page_builder as page_builder_module
from urllib.parse import parse_qs, urlsplit

from src.wordpress_page_builder import (
    CONTACT_EMAIL,
    PAGES,
    PageBuilderConflictError,
    PageBuilderError,
    PageBuilderResponseError,
    PageBuilderTransportError,
    PageSpec,
    WordPressPageBuilder,
)



@pytest.fixture(autouse=True)
def _approved_test_contact_email(monkeypatch):
    # Test-only approved value; production requires the repository variable.
    monkeypatch.setattr(page_builder_module, "CONTACT_EMAIL_CONFIGURED", True)


def response_page(spec, page_id=17):
    return {
        "id": page_id,
        "slug": spec.slug,
        "status": "draft",
        "title": {"raw": spec.title},
        "content": {"raw": spec.content},
    }


class FakeTransport:
    def __init__(self, pages=None, fail_create=False):
        self.pages = list(pages or [])
        self.calls = []
        self.fail_create = fail_create
        self.next_id = 100

    def __call__(self, method, url, payload, headers, timeout):
        self.calls.append((method, url, payload))
        if url.endswith("/users/me?context=edit"):
            return {"id": 4, "username": "saas_automation", "roles": ["saas_automation"]}
        if "/pages?" in url:
            params = parse_qs(urlsplit(url).query)
            slug = params.get("slug", [""])[0]
            status = params.get("status[]", [""])[0]
            return [
                p for p in self.pages
                if p["slug"] == slug and p["status"] == status
            ]
        if method == "POST" and url.endswith("/pages"):
            if self.fail_create:
                raise PageBuilderTransportError("uncertain")
            self.next_id += 1
            page = {
                "id": self.next_id, "slug": payload["slug"], "status": "draft",
                "title": {"raw": payload["title"]},
                "content": {"raw": payload["content"]},
            }
            self.pages.append(page)
            return {"id": self.next_id}
        if method == "POST" and "/pages/" in url:
            page_id = int(url.rsplit("/", 1)[1])
            page = next(p for p in self.pages if p["id"] == page_id)
            page.update({
                "slug": payload["slug"], "status": "draft",
                "title": {"raw": payload["title"]},
                "content": {"raw": payload["content"]},
            })
            return {"id": page_id}
        if method == "GET" and "/pages/" in url:
            page_id = int(url.split("/pages/", 1)[1].split("?", 1)[0])
            return next(p for p in self.pages if p["id"] == page_id)
        raise AssertionError((method, url))


def make_builder(transport):
    return WordPressPageBuilder(
        "https://staging.saaspricinglab.com", "saas_automation",
        "test-app-password", transport=transport,
    )


def test_only_staging_host_is_accepted():
    for url in (
        "https://saaspricinglab.com",
        "http://staging.saaspricinglab.com",
        "https://staging.saaspricinglab.com:444",
        "https://staging.saaspricinglab.com.evil.test",
    ):
        with pytest.raises(ValueError):
            WordPressPageBuilder(url, "saas_automation", "password")


@pytest.mark.parametrize("user_id", [True, 0, -1, "4"])
def test_identity_verification_rejects_invalid_user_ids(user_id):
    class InvalidIdentity(FakeTransport):
        def __call__(self, method, url, payload, headers, timeout):
            if url.endswith("/users/me?context=edit"):
                return {
                    "id": user_id,
                    "username": "saas_automation",
                    "roles": ["saas_automation"],
                }
            return super().__call__(method, url, payload, headers, timeout)

    with pytest.raises(PageBuilderError, match="could not be verified"):
        make_builder(InvalidIdentity()).verify_identity()


def test_page_builder_rejects_non_dedicated_username():
    with pytest.raises(ValueError, match="dedicated saas_automation account"):
        WordPressPageBuilder(
            "https://staging.saaspricinglab.com",
            "site-user",
            "test-password",
        )


def test_all_eight_managed_pages_are_unique_and_use_hosting_email():
    assert len(PAGES) == 8
    assert len({page.slug for page in PAGES}) == 8
    assert all(CONTACT_EMAIL in page.content for page in PAGES)
    assert {page.slug for page in PAGES} == {
        "home", "about", "contact", "privacy-policy", "terms-of-use",
        "general-disclaimer", "editorial-policy", "corrections-policy",
    }


def test_managed_pages_are_marked_as_owner_review_drafts_and_unknown_legal_facts_are_placeholders():
    review_marker = "STAGING DRAFT — OWNER REVIEW REQUIRED BEFORE PUBLICATION."
    assert all(page.content.startswith(f"<p>{review_marker}</p>") for page in PAGES)

    privacy = next(page for page in PAGES if page.slug == "privacy-policy")
    terms = next(page for page in PAGES if page.slug == "terms-of-use")
    assert "owner reported on 2026-12-10" in privacy.content
    assert "not yet approved or active" in privacy.content
    assert "general audience and is not directed to children under 13" in privacy.content
    assert "[OWNER INPUT REQUIRED: data_retention_and_security]" in privacy.content
    assert "[OWNER INPUT REQUIRED: content_license_and_permitted_use]" in terms.content
    assert "[OWNER REVIEW REQUIRED: governing law and enforceability]" in terms.content
    assert "AdSense has not been approved or activated" not in privacy.content
    assert "not intended to collect personal information from children" not in privacy.content


def test_build_all_creates_and_verifies_eight_drafts():
    transport = FakeTransport()
    results = make_builder(transport).build_all()
    assert len(results) == 8
    assert {item["status"] for item in results} == {"draft"}
    assert len(transport.pages) == 8
    assert all(page["status"] == "draft" for page in transport.pages)
    assert sum(call[0] == "POST" and call[1].endswith("/pages") for call in transport.calls) == 8


def test_verification_retries_stale_read_without_repeating_write():
    spec = PAGES[0]
    transport = FakeTransport()

    class StaleFirstRead(FakeTransport):
        def __call__(self, method, url, payload, headers, timeout):
            result = super().__call__(method, url, payload, headers, timeout)
            if method == "GET" and "/pages/" in url and not getattr(self, "stale_sent", False):
                self.stale_sent = True
                stale = dict(result)
                stale["title"] = {"raw": "Temporarily stale title"}
                return stale
            return result

    transport = StaleFirstRead()
    result = make_builder(transport).upsert_draft(spec)
    assert result["slug"] == spec.slug
    assert sum(call[0] == "POST" and call[1].endswith("/pages") for call in transport.calls) == 1
    assert sum(call[0] == "GET" and "/pages/" in call[1] for call in transport.calls) == 2


def test_verification_diagnostics_identify_only_mismatched_fields():
    spec = PAGES[0]
    page = response_page(spec)
    page["content"] = {"raw": "private page text must not appear in diagnostics"}
    diagnostics = make_builder(FakeTransport())._verification_diagnostics(page, 17, spec)
    assert diagnostics == {
        "page_id_matches": True,
        "slug_matches": True,
        "is_draft": True,
        "title_matches": True,
        "content_matches": False,
    }
    assert "private page text" not in str(diagnostics)


def test_lookup_queries_each_standard_status_without_any():
    transport = FakeTransport()
    make_builder(transport)._lookup("about")
    lookups = [
        call[1] for call in transport.calls
        if "/pages?" in call[1]
    ]
    queries = [parse_qs(urlsplit(url).query) for url in lookups]
    statuses = [query["status[]"][0] for query in queries]
    assert statuses == ["draft", "private", "publish", "pending", "future", "trash"]
    assert all("status" not in query for query in queries)
    assert "any" not in statuses


def test_existing_draft_is_updated_idempotently():
    spec = PAGES[1]
    existing = {
        "id": 29, "slug": spec.slug, "status": "draft",
        "title": {"raw": "Old About"}, "content": {"raw": page_builder_module.MANAGED_PAGE_MARKER + "\n<p>Old copy</p>"},
    }
    transport = FakeTransport([existing])
    result = make_builder(transport).upsert_draft(spec)
    assert result["page_id"] == 29
    assert result["status"] == "draft"
    assert existing["title"]["raw"] == spec.title
    assert existing["content"]["raw"] == spec.content
    assert sum(call[0] == "POST" for call in transport.calls) == 1


def test_uncertain_update_is_recovered_by_read_only_verification():
    spec = PAGES[1]
    existing = {
        "id": 29, "slug": spec.slug, "status": "draft",
        "title": {"raw": "Old About"}, "content": {"raw": page_builder_module.MANAGED_PAGE_MARKER + "\n<p>Old copy</p>"},
    }

    class AppliedThenDisconnected(FakeTransport):
        def __call__(self, method, url, payload, headers, timeout):
            result = super().__call__(method, url, payload, headers, timeout)
            if method == "POST" and "/pages/" in url:
                raise PageBuilderTransportError("connection dropped after update")
            return result

    transport = AppliedThenDisconnected([existing])
    result = make_builder(transport).upsert_draft(spec)

    assert result["page_id"] == 29
    assert result["status"] == "draft"
    assert existing["title"]["raw"] == spec.title
    assert existing["content"]["raw"] == spec.content
    assert sum(call[0] == "POST" for call in transport.calls) == 1
    assert sum(call[0] == "GET" and "/pages/29?" in call[1] for call in transport.calls) == 1


@pytest.mark.parametrize("status", ["publish", "private", "future", "pending"])
def test_non_draft_page_is_never_modified(status):
    spec = PAGES[0]
    existing = response_page(spec)
    existing["status"] = status
    transport = FakeTransport([existing])
    with pytest.raises(PageBuilderConflictError):
        make_builder(transport).upsert_draft(spec)
    assert not any(call[0] == "POST" for call in transport.calls)


def test_duplicate_slug_is_blocked():
    spec = PAGES[0]
    transport = FakeTransport([response_page(spec, 1), response_page(spec, 2)])
    with pytest.raises(PageBuilderConflictError):
        make_builder(transport).upsert_draft(spec)
    assert not any(call[0] == "POST" for call in transport.calls)


def test_uncertain_create_does_not_send_a_second_post():
    spec = PAGES[0]
    transport = FakeTransport(fail_create=True)
    with pytest.raises(Exception):
        make_builder(transport).upsert_draft(spec)
    assert sum(call[0] == "POST" and call[1].endswith("/pages") for call in transport.calls) == 1


def test_wrong_wordpress_role_fails_before_page_lookup_or_write():
    calls = []

    def transport(method, url, payload, headers, timeout):
        calls.append((method, url))
        return {"id": 8, "username": "other", "roles": ["administrator"]}

    builder = make_builder(transport)
    with pytest.raises(Exception):
        builder.build_all(PAGES[:1])
    assert len(calls) == 1
    assert calls[0][1].endswith("/users/me?context=edit")


def test_manifest_rejects_unapproved_slug():
    transport = FakeTransport()
    spec = PageSpec("production-home", "Home", f"<p>{CONTACT_EMAIL}</p>")
    with pytest.raises(ValueError):
        make_builder(transport).upsert_draft(spec)
    assert not transport.calls


def test_wordpress_error_includes_only_sanitized_status_parameter_detail(monkeypatch):
    from urllib.error import HTTPError
    from io import BytesIO
    import src.wordpress_page_builder as module

    payload = {
        "code": "rest_invalid_param",
        "message": "Invalid parameter(s): status; Authorization: Bearer MESSAGESECRET",
        "data": {
            "params": {
                "status": "status[0] must be one of: publish, future, draft; token=SECRET"
            },
            "private": "DO_NOT_EXPOSE",
        },
    }

    class FakeOpener:
        def open(self, request, timeout):
            raise HTTPError(
                request.full_url, 400, "Bad Request", {}, 
                BytesIO(__import__("json").dumps(payload).encode("utf-8"))
            )

    monkeypatch.setattr(module, "build_opener", lambda handler: FakeOpener())
    with pytest.raises(PageBuilderResponseError) as caught:
        module._transport("GET", "https://staging.saaspricinglab.com/wp-json/wp/v2/pages", None, {}, 5)

    message = str(caught.value)
    assert "status_detail=" in message
    assert "status[0] must be one of" in message
    assert "SECRET" not in message
    assert "MESSAGESECRET" not in message
    assert "DO_NOT_EXPOSE" not in message


@pytest.mark.parametrize("content", [
    f"<p>{CONTACT_EMAIL}</p><script>alert(1)</script>",
    f'<p onclick="alert(1)">{CONTACT_EMAIL}</p>',
    f"<p>{CONTACT_EMAIL}</p><img src=x onerror=alert(1)>",
    f"<p>{CONTACT_EMAIL}</h2>",
    f"<p>{CONTACT_EMAIL}<h2>nested</h2></p>",
])
def test_page_builder_rejects_markup_outside_safe_allowlist(content):
    spec = PageSpec("about", "About", content)
    transport = FakeTransport()
    with pytest.raises(ValueError, match="markup"):
        make_builder(transport).upsert_draft(spec)
    assert transport.calls == []


def test_page_builder_escapes_markup_in_page_text():
    from src.wordpress_page_builder import _page

    spec = _page("about", "About", [("Heading <unsafe>", f"Text <unsafe> & {CONTACT_EMAIL}")])
    assert "<unsafe>" not in spec.content
    assert "&lt;unsafe&gt;" in spec.content
    assert "&amp;" in spec.content


def test_missing_approved_contact_email_stops_before_wordpress_request(monkeypatch):
    monkeypatch.setattr(page_builder_module, "CONTACT_EMAIL_CONFIGURED", False)
    transport = FakeTransport()
    with pytest.raises(ValueError, match="SITE_CONTACT_EMAIL"):
        make_builder(transport).build_all(PAGES[:1])
    assert transport.calls == []



@pytest.mark.parametrize("status_code", [301, 302, 307, 308])
def test_page_builder_redirects_are_uncertain_not_definite_rejections(
    monkeypatch, status_code
):
    from urllib.error import HTTPError

    def raise_redirect(*args, **kwargs):
        raise HTTPError(
            "https://staging.saaspricinglab.com/wp-json/wp/v2/pages",
            status_code,
            "redirect",
            hdrs=None,
            fp=None,
        )

    class RedirectingOpener:
        def open(self, *args, **kwargs):
            return raise_redirect(*args, **kwargs)

    monkeypatch.setattr(
        page_builder_module, "build_opener",
        lambda *args: RedirectingOpener(),
    )
    with pytest.raises(PageBuilderTransportError, match="redirected"):
        page_builder_module._transport(
            "POST",
            "https://staging.saaspricinglab.com/wp-json/wp/v2/pages",
            {"status": "draft"},
            {"Authorization": "Basic test"},
            10,
        )


@pytest.mark.parametrize("bad_record", [
    {"id": True, "slug": "about", "status": "draft"},
    {"id": 0, "slug": "about", "status": "draft"},
    {"id": 31, "slug": "different-page", "status": "draft"},
    {"id": 31, "slug": "about", "status": "publish"},
])
def test_lookup_rejects_malformed_or_mismatched_records_before_any_write(bad_record):
    spec = PAGES[1]
    calls = []

    def malformed_transport(method, url, payload, headers, timeout):
        calls.append((method, url, payload))
        if url.endswith("/users/me?context=edit"):
            return {"id": 4, "username": "saas_automation", "roles": ["saas_automation"]}
        if "/pages?" in url:
            params = parse_qs(urlsplit(url).query)
            if params.get("status[]", [""])[0] == "draft":
                return [{
                    **bad_record,
                    "title": {"raw": spec.title},
                    "content": {"raw": spec.content},
                }]
            return []
        raise AssertionError((method, url))

    with pytest.raises(page_builder_module.PageBuilderError, match="invalid or mismatched"):
        make_builder(malformed_transport).upsert_draft(spec)
    assert not any(call[0] == "POST" for call in calls)


@pytest.mark.parametrize("returned_id", [True, 0, -1, "101"])
def test_create_rejects_invalid_returned_page_ids_without_followup_write(returned_id):
    spec = PAGES[0]
    calls = []

    def malformed_create_response(method, url, payload, headers, timeout):
        calls.append((method, url, payload))
        if url.endswith("/users/me?context=edit"):
            return {"id": 4, "username": "saas_automation", "roles": ["saas_automation"]}
        if "/pages?" in url:
            return []
        if method == "POST" and url.endswith("/pages"):
            return {"id": returned_id}
        raise AssertionError((method, url))

    with pytest.raises(page_builder_module.PageBuilderUncertainError, match="valid page ID"):
        make_builder(malformed_create_response).upsert_draft(spec)
    assert sum(call[0] == "POST" for call in calls) == 1
    assert not any(call[0] == "GET" and "/pages/" in call[1] for call in calls)


def test_update_rejects_boolean_acknowledgement_id():
    spec = PAGES[1]
    existing = response_page(spec, page_id=1)
    calls = []

    def malformed_update_response(method, url, payload, headers, timeout):
        calls.append((method, url, payload))
        if url.endswith("/users/me?context=edit"):
            return {"id": 4, "username": "saas_automation", "roles": ["saas_automation"]}
        if "/pages?" in url:
            params = parse_qs(urlsplit(url).query)
            status = params.get("status[]", [""])[0]
            return [existing] if status == "draft" else []
        if method == "POST" and url.endswith("/pages/1"):
            return {"id": True}
        raise AssertionError((method, url))

    with pytest.raises(page_builder_module.PageBuilderUncertainError, match="confirm the draft update"):
        make_builder(malformed_update_response).upsert_draft(spec)
    assert sum(call[0] == "POST" for call in calls) == 1
    assert not any(call[0] == "GET" and "/pages/1?" in call[1] for call in calls)



def test_page_diagnostic_queries_each_managed_page_status_once():
    from src import wordpress_page_diagnostic
    from src.wordpress_page_builder import LOOKUP_STATUSES

    class EmptyInventoryBuilder:
        api_root = "https://staging.saaspricinglab.com/wp-json/wp/v2"

        def __init__(self):
            self.statuses = []

        def _request(self, method, url):
            self.statuses.append(
                parse_qs(urlsplit(url).query).get("status[]", [""])[0]
            )
            return []

    builder = EmptyInventoryBuilder()
    wordpress_page_diagnostic._unexpected_slug_candidates(builder, PAGES[:1])
    assert builder.statuses == list(LOOKUP_STATUSES)
    assert len(builder.statuses) == len(set(builder.statuses))



def test_unmanaged_draft_with_managed_slug_is_never_overwritten():
    spec = PAGES[0]
    unrelated = response_page(spec)
    unrelated["content"] = {"raw": "<p>Owner's unrelated draft.</p>"}
    transport = FakeTransport(pages=[unrelated])
    builder = make_builder(transport)
    with pytest.raises(PageBuilderConflictError, match="lacks the expected ownership marker"):
        builder.upsert_draft(spec)
    assert not any(call[0] == "POST" for call in transport.calls)


def test_managed_slug_draft_with_changed_title_is_never_overwritten():
    spec = PAGES[0]
    unrelated = response_page(spec)
    unrelated["title"] = {"raw": "A different owner draft"}
    transport = FakeTransport(pages=[unrelated])
    builder = make_builder(transport)
    with pytest.raises(PageBuilderConflictError, match="lacks the expected ownership marker"):
        builder.upsert_draft(spec)
    assert not any(call[0] == "POST" for call in transport.calls)


def test_custom_managed_page_must_retain_visible_ownership_marker():
    spec = PageSpec(
        slug="about",
        title="About",
        content=f"<p>Owner's page content. {page_builder_module.CONTACT_EMAIL}</p>",
    )
    builder = make_builder(FakeTransport())
    with pytest.raises(ValueError, match="ownership marker"):
        builder.upsert_draft(spec)
