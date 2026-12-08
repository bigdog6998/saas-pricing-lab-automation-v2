import math
import socket
import time

from typing import Callable, TypeVar


T = TypeVar("T")

RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}

# google-genai uses httpx2 by default in current releases, while older
# releases and user configurations may use httpx. Keep both optional so
# this retry helper also works with older supported SDK versions.
_HTTP_TRANSPORT_ERRORS = []

try:
    import httpx2

    # Catch the transport-error base class so transient read, write,
    # protocol, and network failures are covered as well as connect/timeouts.
    _HTTP_TRANSPORT_ERRORS.append(httpx2.TransportError)
except ImportError:
    pass

try:
    import httpx

    _HTTP_TRANSPORT_ERRORS.append(httpx.TransportError)
except ImportError:
    pass

RETRYABLE_NETWORK_ERRORS = tuple(
    dict.fromkeys(
        [
            TimeoutError,
            socket.timeout,
            ConnectionError,
            *_HTTP_TRANSPORT_ERRORS,
        ]
    )
)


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


def validate_delay(name: str, value: float) -> None:
    """Require a finite, non-negative numeric retry delay."""

    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not math.isfinite(value)
        or value < 0
    ):
        raise ValueError(
            f"{name} must be a finite, non-negative number."
        )


def run_with_retry(
    operation: Callable[[], T],
    max_attempts: int = 4,
    base_delay: float = 2,
    max_delay: float = 30,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Retry temporary API and network errors with bounded backoff."""

    if not isinstance(max_attempts, int) or isinstance(max_attempts, bool):
        raise ValueError("max_attempts must be an integer.")

    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1.")

    validate_delay("base_delay", base_delay)
    validate_delay("max_delay", max_delay)

    if not callable(operation):
        raise ValueError("operation must be callable.")

    if not callable(sleep):
        raise ValueError("sleep must be callable.")

    for attempt in range(1, max_attempts + 1):
        try:
            return operation()

        except Exception as error:
            status_code = get_status_code(error)

            retryable = (
                status_code in RETRYABLE_STATUS_CODES
                or isinstance(error, RETRYABLE_NETWORK_ERRORS)
            )

            if not retryable:
                raise

            if attempt == max_attempts:
                raise

            delay = min(
                base_delay * (2 ** (attempt - 1)),
                max_delay,
            )

            print(
                f"Temporary API or network error. "
                f"Retrying in {delay} seconds "
                f"(attempt {attempt + 1} of {max_attempts})."
            )

            sleep(delay)

    raise RuntimeError("Retry process ended unexpectedly.")

