import pytest

from src.agent_team import validate_engineering_proposal


def test_engineering_proposal_accepts_only_known_advisory_actions():
    result = validate_engineering_proposal({
        "actions": ["read_reports", "write_regression_test"],
    })
    assert result["approved_for_advisory_work"] is True
    assert result["malformed_action_count"] == 0


def test_engineering_proposal_rejects_forbidden_actions():
    result = validate_engineering_proposal({
        "actions": ["read_reports", "merge_pull_request"],
    })
    assert result["approved_for_advisory_work"] is False
    assert result["denied_actions"] == ["merge_pull_request"]


@pytest.mark.parametrize("malformed", [None, 1, True, {}, []])
def test_engineering_proposal_rejects_malformed_action_values(malformed):
    result = validate_engineering_proposal({
        "actions": ["read_reports", malformed],
    })
    assert result["approved_for_advisory_work"] is False
    assert result["malformed_action_count"] == 1


def test_engineering_proposal_rejects_non_list_actions():
    with pytest.raises(ValueError, match="bounded list"):
        validate_engineering_proposal({"actions": "read_reports"})


def test_engineering_proposal_rejects_oversized_action_list():
    with pytest.raises(ValueError, match="bounded list"):
        validate_engineering_proposal({"actions": ["read_reports"] * 31})
