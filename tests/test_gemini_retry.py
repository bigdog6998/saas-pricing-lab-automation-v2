
import time
from typing import Callable, TypeVar

T = TypeVar("T")

RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


def get_status_code(error: Exception):
    """Find an HTTP status code on common API error attributes."""

    candidates = [
        getattr(error, "code", None),
        getattr(error, "status_code", None),
    ]

    response = getattr(error, "response", None)

    if response is not None:
        candidates.append(getattr(response, "status_code", None))

    for value in candidates:
        if isinstance(value, int) and not isinstance(value, bool):
            return value

    return None


def run_with_retry(
    operation: Callable[[], T],
    max_attempts: int = 4,
    base_delay: float = 2,
    max_delay: float = 30,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Retry temporary API errors with bounded exponential backoff."""

    if not isinstance(max_attempts, int) or isinstance(max_attempts, bool):
        raise ValueError("max_attempts must be an integer.")

    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1.")

    if base_delay < 0 or max_delay < 0:
        raise ValueError("Retry delays cannot be negative.")

    for attempt in range(1, max_attempts + 1):
        try:
            return operation()

        except Exception as error:
            status_code = get_status_code(error)

            if status_code not in RETRYABLE_STATUS_CODES:
                raise

            if attempt == max_attempts:
                raise

            delay = min(
                base_delay * (2 ** (attempt - 1)),
                max_delay,
            )

            print(
                f"Temporary API error {status_code}. "
                f"Retrying in {delay} seconds "
                f"(attempt {attempt + 1} of {max_attempts})."
            )

            sleep(delay)

    raise RuntimeError("Retry process ended unexpectedly.")

