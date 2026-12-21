"""Opt-in IndexNow notifications for canonical, publicly published URLs.

This module never publishes content and is not called by the starter workflow.
A caller must explicitly enable notifications after a URL is confirmed public.
"""
from __future__ import annotations

import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .seo_audit import _canonical_url

INDEXNOW_ENDPOINT = "https://api.indexnow.org/indexnow"
CANONICAL_HOST = "saaspricinglab.com"
MAX_URLS_PER_REQUEST = 10_000
MAX_URLS_PER_SUBMISSION = 100_000
MAX_URL_LENGTH = 2_048
KEY_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,128}$")



class _NoRedirectHandler(HTTPRedirectHandler):
    """Prevent an IndexNow endpoint redirect from forwarding the key payload."""

    def redirect_request(self, request, fp, code, message, headers, new_url):
        return None


class IndexNowError(RuntimeError):
    """Safe, user-displayable IndexNow validation or submission failure."""


def _validate_key(key: str) -> str:
    if not isinstance(key, str) or not KEY_PATTERN.fullmatch(key):
        raise IndexNowError("IndexNow key is missing or invalid.")
    return key


def _validate_key_location(key_location: str, key: str) -> str:
    if not isinstance(key_location, str) or len(key_location) > MAX_URL_LENGTH:
        raise IndexNowError("IndexNow key location is invalid.")
    if any(character.isspace() or ord(character) < 32 for character in key_location):
        raise IndexNowError("IndexNow key location is invalid.")
    try:
        parsed = urlsplit(key_location)
        port = parsed.port
    except ValueError as error:
        raise IndexNowError("IndexNow key location is invalid.") from error
    if (
        not _canonical_url(key_location)
        or port not in (None, 443)
        or parsed.path != f"/{key}.txt"
    ):
        raise IndexNowError("IndexNow key location must be the site's HTTPS key file.")
    return key_location


def _validate_urls(urls) -> list[str]:
    if isinstance(urls, (str, bytes)):
        raise IndexNowError("IndexNow URLs must be supplied as a list.")
    try:
        iterator = iter(urls)
    except TypeError as error:
        raise IndexNowError("IndexNow URLs must be supplied as a list.") from error

    unique = []
    seen = set()
    item_count = 0
    for value in iterator:
        item_count += 1
        if item_count > MAX_URLS_PER_SUBMISSION:
            raise IndexNowError(
                f"An IndexNow submission cannot exceed {MAX_URLS_PER_SUBMISSION} input URLs."
            )
        if not isinstance(value, str) or not value or len(value) > MAX_URL_LENGTH:
            raise IndexNowError("An IndexNow URL is invalid.")
        if not _canonical_url(value):
            raise IndexNowError("Only canonical HTTPS URLs on the production site may be submitted.")
        if value not in seen:
            seen.add(value)
            unique.append(value)
    if not unique:
        raise IndexNowError("At least one published URL is required.")
    return unique


def _default_transport(url: str, payload: dict, timeout: int) -> int:
    request = Request(
        url,
        data=json.dumps(payload, separators=(",", ":")).encode("utf-8"),
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "User-Agent": "SaaS-Pricing-Lab-IndexNow/1.0",
        },
        method="POST",
    )
    try:
        opener = build_opener(_NoRedirectHandler())
        with opener.open(request, timeout=timeout) as response:
            return response.status
    except HTTPError as error:
        # Do not expose response bodies, which may contain request details.
        raise IndexNowError("The IndexNow endpoint rejected the notification.") from error
    except (URLError, TimeoutError, OSError) as error:
        raise IndexNowError("The IndexNow notification could not be delivered.") from error


def notify_indexnow(
    urls,
    *,
    key: str | None = None,
    key_location: str | None = None,
    enabled: bool | None = None,
    transport=None,
    timeout: int = 15,
) -> dict:
    """Notify IndexNow about URLs already verified as publicly available.

    Notifications are disabled by default. This function does not verify that
    a URL is published; callers must establish that before invoking it.
    """
    if enabled is None:
        enabled = os.getenv("INDEXNOW_ENABLED", "false").strip().lower() == "true"
    if enabled is not True:
        return {"status": "skipped", "reason": "indexnow_disabled", "submitted": 0}
    if (
        not isinstance(timeout, int)
        or isinstance(timeout, bool)
        or not 1 <= timeout <= 60
    ):
        raise IndexNowError("IndexNow timeout must be between 1 and 60 seconds.")

    validated_key = _validate_key(key if key is not None else os.getenv("INDEXNOW_KEY", ""))
    location = key_location or f"https://{CANONICAL_HOST}/{validated_key}.txt"
    validated_location = _validate_key_location(location, validated_key)
    validated_urls = _validate_urls(urls)
    send = transport or _default_transport

    batches = 0
    for start in range(0, len(validated_urls), MAX_URLS_PER_REQUEST):
        batch = validated_urls[start:start + MAX_URLS_PER_REQUEST]
        payload = {
            "host": CANONICAL_HOST,
            "key": validated_key,
            "keyLocation": validated_location,
            "urlList": batch,
        }
        try:
            status = send(INDEXNOW_ENDPOINT, payload, timeout)
        except IndexNowError:
            raise
        except Exception as error:
            raise IndexNowError("The IndexNow notification could not be delivered.") from error
        if status not in (200, 202):
            raise IndexNowError("The IndexNow endpoint did not accept the notification.")
        batches += 1

    return {
        "status": "submitted",
        "submitted": len(validated_urls),
        "batches": batches,
    }
