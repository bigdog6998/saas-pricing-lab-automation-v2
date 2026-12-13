import pytest

from src import wordpress_staging_draft_test as draft_test


class FakeClient:
    def __init__(self, identity=None, draft=None):
        self.identity = identity or {
            "username": "saas_automation",
            "roles": ["saas_automation"],
        }
        self.draft = draft or {
            "post_id": 456,
            "slug": "spl-staging-connection-verification",
            "status": "draft",
            "recovered": False,
        }
        self.calls = []

    def verify_current_user(self):
        self.calls.append(("verify_current_user",))
        return self.identity

    def create_draft(self, topic_id, title, content):
        self.calls.append(("create_draft", topic_id, title, content))
        return self.draft


def configure_secrets(monkeypatch):
    monkeypatch.setenv("CONFIRM_STAGING_DRAFT_TEST", "true")
    monkeypatch.setenv("WP_USER", "saas_automation")
    monkeypatch.setenv("WP_APP_PASSWORD", "test-only-secret")


def test_requires_explicit_confirmation_before_any_wordpress_request(monkeypatch):
    monkeypatch.setenv("CONFIRM_STAGING_DRAFT_TEST", "false")
    monkeypatch.setenv("WP_USER", "saas_automation")
    monkeypatch.setenv("WP_APP_PASSWORD", "test-only-secret")

    with pytest.raises(SystemExit, match="Explicit workflow confirmation"):
        draft_test.run_test()


def test_only_allows_dedicated_staging_automation_account(monkeypatch):
    monkeypatch.setenv("CONFIRM_STAGING_DRAFT_TEST", "true")
    monkeypatch.setenv("WP_USER", "administrator")
    monkeypatch.setenv("WP_APP_PASSWORD", "test-only-secret")

    with pytest.raises(SystemExit, match="dedicated automation account"):
        draft_test.run_test()


def test_uses_staging_only_and_verifies_saas_automation_before_one_fixed_draft(
    monkeypatch,
):
    configure_secrets(monkeypatch)
    fake = FakeClient()
    constructed = {}

    def client_factory(site_url, username, application_password):
        constructed.update({
            "site_url": site_url,
            "username": username,
            "application_password": application_password,
        })
        return fake

    monkeypatch.setattr(draft_test, "WordPressDraftClient", client_factory)

    result = draft_test.run_test()

    assert constructed == {
        "site_url": "https://staging.saaspricinglab.com",
        "username": "saas_automation",
        "application_password": "test-only-secret",
    }
    assert fake.calls[0] == ("verify_current_user",)
    assert fake.calls[1][0:2] == (
        "create_draft", "staging-connection-verification"
    )
    assert fake.calls[1][2] == draft_test.TEST_TITLE
    assert fake.calls[1][3] == draft_test.TEST_CONTENT
    assert result["status"] == "draft"
    assert result["post_id"] == 456


def test_refuses_unexpected_authenticated_identity(monkeypatch):
    configure_secrets(monkeypatch)
    fake = FakeClient(identity={
        "username": "different-user",
        "roles": ["saas_automation"],
    })
    monkeypatch.setattr(
        draft_test, "WordPressDraftClient",
        lambda *args: fake,
    )

    with pytest.raises(SystemExit, match="expected staging SaaS Automation role"):
        draft_test.run_test()

    assert fake.calls == [("verify_current_user",)]


def test_refuses_any_result_that_is_not_a_verified_draft(monkeypatch):
    configure_secrets(monkeypatch)
    fake = FakeClient(draft={
        "post_id": 456,
        "slug": "spl-staging-connection-verification",
        "status": "publish",
        "recovered": False,
    })
    monkeypatch.setattr(
        draft_test, "WordPressDraftClient",
        lambda *args: fake,
    )

    with pytest.raises(SystemExit, match="exact unpublished staging test draft"):
        draft_test.run_test()
