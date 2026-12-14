import pytest

from src import (
    wordpress_staging_draft_diagnostic as draft_diagnostic,
    wordpress_staging_post_id_diagnostic as post_id_diagnostic,
)


class FakeReadOnlyClient:
    def __init__(self, roles=None):
        self.roles = roles if roles is not None else ["saas_automation"]
        self.calls = []

    def verify_current_user(self):
        self.calls.append(("verify_current_user",))
        return {
            "username": "saas_automation",
            "roles": self.roles,
            "read_only": True,
        }

    def inspect_post_by_id(self, post_id, expected_title):
        self.calls.append(("inspect_post_by_id", post_id, expected_title))
        return {
            "post_id": post_id,
            "id_matches": True,
            "actual_slug": "spl-staging-test",
            "status": "draft",
            "title_matches": True,
            "title_raw_available": True,
        }

    def inspect_draft(self, topic_id, title, content):
        self.calls.append(("inspect_draft", topic_id, title, content))
        return {"count": 0, "reason": "No matching draft was found."}

    def inspect_post_content_by_id(self, post_id, expected_title, expected_content):
        self.calls.append(("inspect_post_content_by_id", post_id))
        return {
            "post_id": post_id,
            "id_matches": True,
            "status": "draft",
            "actual_slug": f"spl-staging-test-{post_id}",
            "title_matches": True,
            "content_matches": True,
            "content_length": len(expected_content),
        }


def _configure(monkeypatch):
    monkeypatch.setenv("WP_USER", "saas_automation")
    monkeypatch.setenv("WP_APP_PASSWORD", "test-only-secret")


def test_post_id_diagnostic_accepts_exact_saas_automation_role(monkeypatch, capsys):
    _configure(monkeypatch)
    fake = FakeReadOnlyClient()
    monkeypatch.setattr(
        post_id_diagnostic,
        "WordPressDraftClient",
        lambda *args: fake,
    )

    post_id_diagnostic.main()

    assert fake.calls[0] == ("verify_current_user",)
    assert fake.calls[1][0] == "inspect_post_by_id"
    output = capsys.readouterr().out
    assert "WordPress writes performed: 0" in output


def test_draft_diagnostic_accepts_exact_saas_automation_role(monkeypatch, capsys):
    _configure(monkeypatch)
    fake = FakeReadOnlyClient()
    monkeypatch.setattr(
        draft_diagnostic,
        "WordPressDraftClient",
        lambda *args: fake,
    )

    draft_diagnostic.main()

    assert fake.calls[0] == ("verify_current_user",)
    assert fake.calls[1][0] == "inspect_draft"
    assert len([
        call for call in fake.calls
        if call[0] == "inspect_post_content_by_id"
    ]) == 3
    output = capsys.readouterr().out
    assert "WordPress writes performed: 0" in output


@pytest.mark.parametrize(
    "module",
    [post_id_diagnostic, draft_diagnostic],
)
def test_read_only_diagnostics_reject_non_automation_roles(monkeypatch, module):
    _configure(monkeypatch)
    fake = FakeReadOnlyClient(roles=["contributor"])
    monkeypatch.setattr(
        module,
        "WordPressDraftClient",
        lambda *args: fake,
    )

    with pytest.raises(SystemExit, match="SaaS Automation role"):
        module.main()

    assert fake.calls == [("verify_current_user",)]
