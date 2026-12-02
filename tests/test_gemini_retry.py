import pytest

from src.gemini_retry import run_with_retry


class FakeAPIError(Exception):
    def __init__(self, code):
        super().__init__(f"API error {code}")
        self.code = code


def test_retries_temporary_error_then_succeeds():
    attempts = []
    waits = []

    def operation():
        attempts.append(1)

        if len(attempts) == 1:
            raise FakeAPIError(503)

        return "success"

    result = run_with_retry(
        operation,
        sleep=waits.append,
    )

    assert result == "success"
    assert len(attempts) == 2
    assert waits == [2]


def test_does_not_retry_permanent_error():
    attempts = []

    def operation():
        attempts.append(1)
        raise FakeAPIError(401)

    with pytest.raises(FakeAPIError):
        run_with_retry(operation, sleep=lambda delay: None)

    assert len(attempts) == 1


def test_stops_after_four_failed_attempts():
    attempts = []
    waits = []

    def operation():
        attempts.append(1)
        raise FakeAPIError(503)

    with pytest.raises(FakeAPIError):
        run_with_retry(
            operation,
            sleep=waits.append,
        )

    assert len(attempts) == 4
    assert waits == [2, 4, 8]
