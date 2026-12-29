from scripts.verify_topic_ideas import _report_has_retryable_failures


def test_retryable_source_failure_does_not_count_as_proof_against_idea():
    report = {"passed": False, "failures": [{"retryable": True, "reason": "connection reset"}]}
    assert _report_has_retryable_failures(report) is True


def test_explicit_permanent_policy_failure_is_not_retryable():
    report = {"passed": False, "failures": [{"retryable": False, "reason": "not a pricing topic"}]}
    assert _report_has_retryable_failures(report) is False


def test_unknown_failure_defaults_to_retryable():
    report = {"passed": False, "failures": [{"reason": "unclassified failure"}]}
    assert _report_has_retryable_failures(report) is True
