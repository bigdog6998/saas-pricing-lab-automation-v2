"""Cooperative per-article deadline shared by network and model clients."""
import contextvars
import time
from contextlib import contextmanager


_deadline = contextvars.ContextVar("saas_article_deadline", default=None)


class ArticleDeadlineExceeded(TimeoutError):
    """The selected article exceeded its bounded processing window."""


@contextmanager
def article_deadline(seconds):
    if (
        not isinstance(seconds, (int, float))
        or isinstance(seconds, bool)
        or seconds <= 0
    ):
        raise ValueError("Article deadline must be a positive number of seconds.")
    current = _deadline.get()
    proposed = time.monotonic() + seconds
    effective = min(current, proposed) if current is not None else proposed
    token = _deadline.set(effective)
    try:
        check_article_deadline()
        yield effective
        check_article_deadline()
    finally:
        _deadline.reset(token)


def remaining_timeout_seconds(default_seconds):
    """Return a positive network timeout capped by the active article deadline."""
    if (
        not isinstance(default_seconds, (int, float))
        or isinstance(default_seconds, bool)
        or default_seconds <= 0
    ):
        raise ValueError("Default network timeout must be positive.")
    deadline = _deadline.get()
    if deadline is None:
        return float(default_seconds)
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ArticleDeadlineExceeded("Article processing exceeded its time limit.")
    return max(0.05, min(float(default_seconds), remaining))


def check_article_deadline():
    deadline = _deadline.get()
    if deadline is not None and time.monotonic() >= deadline:
        raise ArticleDeadlineExceeded("Article processing exceeded its time limit.")
