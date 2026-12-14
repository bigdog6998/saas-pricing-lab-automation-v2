from src import wordpress_connection_check


def test_connection_check_reports_actual_saas_automation_role(monkeypatch, capsys):
    monkeypatch.setenv("WP_USER", "saas_automation")
    monkeypatch.setenv("WP_APP_PASSWORD", "test-only-secret")

    class FakeClient:
        def __init__(self, site_url, username, application_password):
            assert site_url == "https://staging.saaspricinglab.com"
            assert username == "saas_automation"
            assert application_password == "test-only-secret"

        def verify_current_user(self):
            return {
                "username": "saas_automation",
                "user_id": 12,
                "roles": ["saas_automation"],
                "read_only": True,
            }

    monkeypatch.setattr(
        wordpress_connection_check,
        "WordPressDraftClient",
        FakeClient,
    )

    wordpress_connection_check.main()

    output = capsys.readouterr().out
    assert "Verified role: saas_automation" in output
    assert "Verified role: Contributor" not in output
    assert "Posts created or modified: 0" in output
