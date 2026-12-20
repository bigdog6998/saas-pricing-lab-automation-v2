import pytest

from src.agent_team import (
    FORBIDDEN_CAPABILITIES,
    ROLE_TO_POOL,
    agent_team_manifest,
    build_engineering_handoff,
    build_operations_brief,
    sanitize_text,
    validate_engineering_proposal,
)


def test_all_fifteen_roles_are_consolidated_into_five_execution_pools():
    manifest = agent_team_manifest()
    assert len(manifest["roles"]) == 15
    assert len(manifest["execution_pools"]) == 5
    assert len(ROLE_TO_POOL) == 15
    assert "article_writer" not in ROLE_TO_POOL
    assert "article_repair_coordinator" in ROLE_TO_POOL
    assert "draft_from_approved_evidence" not in str(manifest)
    assert manifest["separate_model_calls_added"] == 0
    assert manifest["default_mode"] == "offline_advisory"


def test_engineering_handoff_redacts_secrets_and_bounds_failure_fields():
    secret = "AIza" + "A" * 35
    report = build_engineering_handoff({
        "healthy": False,
        "failures": [{
            "topic_id": "topic-1", "stage": "research",
            "error_type": "ApiError", "message": f"request failed {secret}",
            "attempt_count": 2,
        }],
        "errors": [{"code": "bad_state"}],
    }, {"status": "failed", "passed": 10, "failed": 1})
    rendered = str(report)
    assert secret not in rendered
    assert "[REDACTED]" in rendered
    assert report["failures"][0]["attempt_count"] == 2
    assert report["prohibited_actions"]


def test_sanitize_text_redacts_password_like_values():
    assert "secret-value" not in sanitize_text("password=secret-value")
    assert "[REDACTED]" in sanitize_text("password=secret-value")


def test_engineering_handoff_rejects_unbounded_failure_inventory():
    with pytest.raises(ValueError):
        build_engineering_handoff({"failures": [{}] * 51})


def test_proposal_allows_offline_tests_but_never_merge_or_publish():
    result = validate_engineering_proposal({
        "actions": ["read_sanitized_diagnostics", "write_regression_test", "prepare_patch_for_review"]
    })
    assert result["approved_for_advisory_work"] is True
    assert result["requires_human_approval"] is True
    assert result["may_merge_or_deploy"] is False


@pytest.mark.parametrize("action", sorted(FORBIDDEN_CAPABILITIES))
def test_proposal_denies_every_privileged_action(action):
    result = validate_engineering_proposal({"actions": [action]})
    assert result["approved_for_advisory_work"] is False
    assert action in result["denied_actions"]


def test_proposal_rejects_unknown_actions():
    result = validate_engineering_proposal({"actions": ["invented_capability"]})
    assert result["approved_for_advisory_work"] is False
    assert result["unknown_actions"] == ["invented_capability"]


def test_ceo_brief_prioritizes_failures_quality_and_backup_without_inventing_metrics():
    result = build_operations_brief(
        {"healthy": False, "failures": [{"stage": "research"}]},
        {"passed": False},
        {"status": "not_configured"},
        {"status": "failed"},
    )
    assert result["status"] == "attention_required"
    areas = {item["area"] for item in result["priorities"]}
    assert {"reliability", "content_quality", "backup", "analytics"} <= areas
    assert result["metrics_available"] is False
    assert result["human_approval_required_for_changes"] is True


def test_ceo_brief_does_not_claim_continuous_monitoring_or_authority():
    result = build_operations_brief({"healthy": True, "failures": []})
    assert result["status"] == "informational"
    assert any("does not continuously monitor" in item for item in result["limitations"])
