import time
from typing import Callable, TypeVar

T = TypeVar("T")

RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


def run_with_retry(
    operation: Callable[[], T],
    max_attempts: int = 4,
    base_delay: float = 2,
    max_delay: float = 30,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Retry an operation when a temporary API error occurs."""

    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1.")

    if base_delay < 0 or max_delay < 0:
        raise ValueError("Retry delays cannot be negative.")

    for attempt in range(1, max_attempts + 1):
        try:
            return operation()

        except Exception as error:
            status_code = getattr(error, "code", None)

            if status_code is None:
                status_code = getattr(error, "status_code", None)

            if status_code not in RETRYABLE_STATUS_CODES:
                raise

            if attempt == max_attempts:
                raise

            delay = min(base_delay * (2 ** (attempt - 1)), max_delay)

            print(
                f"Temporary API error {status_code}. "
                f"Retrying in {delay} seconds "
                f"(attempt {attempt + 1} of {max_attempts})."
            )

            sleep(delay)

    raise RuntimeError("Retry process ended unexpectedly.")
