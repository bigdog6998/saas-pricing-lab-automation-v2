"""Separate, fail-closed WordPress client for explicitly authorized production publishing.

This client is intentionally not wired into the article runner. The higher-level
publisher must enforce article review/evidence gates and progress checkpoints
before calling it. The staging-only WordPressDraftClient remains unchanged.
"""
import base64
from urllib.parse import urlencode, urlsplit, urlunsplit

from .wordpress_client import (
    WordPressConflictError,
    WordPressError,
    WordPressResponseError,
    WordPressTransportError,
    WordPressUncertainResult,
    _default_transport,
)


PRODUCTION_HOST = "saaspricinglab.com"
PRODUCTION_USERNAME = "saas_publisher"
REQUIRED_CAPABILITIES = {"read", "edit_posts", "publish_posts"}
MAX_TITLE_LENGTH = 300
MAX_CONTENT_LENGTH = 100_000


class WordPressProductionClient:
    """Create and verify one public post using a dedicated production account."""

    def __init__(
        self, site_url, username, application_password,
        transport=None, timeout=15,
    ):
        if not all(
            isinstance(value, str) and value.strip()
            for value in (site_url, username, application_password)
        ):
            raise ValueError("Production WordPress URL and credentials are required.")
        if username.strip() != PRODUCTION_USERNAME:
            raise ValueError("Production publishing requires the dedicated saas_publisher account.")
        if (
            not isinstance(timeout, (int, float))
            or isinstance(timeout, bool)
            or not 1 <= timeout <= 60
        ):
            raise ValueError("WordPress timeout must be between 1 and 60 seconds.")

        parsed = urlsplit(site_url.strip())
        if (
            parsed.scheme != "https"
            or parsed.hostname != PRODUCTION_HOST
            or parsed.port not in (None, 443)
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("Production WordPress URL must be the exact approved HTTPS site.")

        self.api_root = urlunsplit((
            "https", parsed.netloc,
            parsed.path.rstrip("/") + "/wp-json/wp/v2", "", "",
        ))
        self.username = username.strip()
        self.application_password = application_password.strip()
        self.transport = transport or _default_transport
        self.timeout = timeout

    def _headers(self):
        token = base64.b64encode(
            (self.username + ":" + self.application_password).encode("utf-8")
        ).decode("ascii")
        return {
            "Authorization": "Basic " + token,
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "SaaS-Pricing-Lab-Production-Publisher/1.0",
        }

    def _request(self, method, url, payload=None):
        try:
            return self.transport(
                method, url, payload, self._headers(), self.timeout
            )
        except WordPressError:
            raise
        except Exception as error:
            raise WordPressTransportError(
                "Production WordPress request failed; sensitive details were withheld."
            ) from error

    def verify_current_user(self):
        """Read-only identity and capability check; performs no writes."""
        query = urlencode({"context": "edit"})
        result = self._request("GET", self.api_root + "/users/me?" + query)
        if not isinstance(result, dict):
            raise WordPressError("WordPress returned an invalid current-user response.")
        user_id = result.get("id")
        username = result.get("username")
        roles = result.get("roles")
        capabilities = result.get("capabilities")
        if (
            not isinstance(user_id, int)
            or isinstance(user_id, bool)
            or user_id <= 0
            or username != self.username
            or roles != ["saas_publisher"]
            or not isinstance(capabilities, dict)
            or any(capabilities.get(name) is not True for name in REQUIRED_CAPABILITIES)
        ):
            raise WordPressError(
                "The production WordPress account identity, role, or publishing capabilities did not match."
            )
        return {
            "user_id": user_id,
            "username": username,
            "roles": roles,
            "capabilities_verified": sorted(REQUIRED_CAPABILITIES),
        }

    @staticmethod
    def _validate_article(topic_id, title, content):
        import re

        if (
            not isinstance(topic_id, str)
            or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", topic_id)
        ):
            raise ValueError("Topic ID must contain lowercase letters, numbers, and hyphens.")
        if not isinstance(title, str) or not title.strip() or len(title) > MAX_TITLE_LENGTH:
            raise ValueError("Article title is missing or too long.")
        if not isinstance(content, str) or not content.strip() or len(content) > MAX_CONTENT_LENGTH:
            raise ValueError("Article content is missing or too long.")
        return "spl-" + topic_id

    @staticmethod
    def _raw(value):
        return value.get("raw") if isinstance(value, dict) else value

    @classmethod
    def _matches(cls, post, slug, title, content):
        return (
            isinstance(post, dict)
            and isinstance(post.get("id"), int)
            and not isinstance(post.get("id"), bool)
            and post["id"] > 0
            and post.get("slug") == slug
            and post.get("status") == "publish"
            and cls._raw(post.get("title")) == title
            and cls._raw(post.get("content")) == content
        )

    def _lookup(self, slug):
        query = urlencode({
            "slug": slug,
            "status": "any",
            "context": "edit",
            "_fields": "id,slug,status,title,content",
        })
        result = self._request("GET", self.api_root + "/posts?" + query)
        if not isinstance(result, list):
            raise WordPressError("WordPress returned an invalid production post lookup.")
        return result

    def find_verified_published_post(self, topic_id, title, content):
        """Read-only recovery lookup; never creates or updates a post."""
        self.verify_current_user()
        slug = self._validate_article(topic_id, title, content)
        existing = self._lookup(slug)
        if not existing:
            return None
        if len(existing) != 1 or not self._matches(existing[0], slug, title, content):
            raise WordPressConflictError(
                "A production post exists for this topic marker but does not exactly match the reviewed article."
            )
        return {
            "post_id": existing[0]["id"],
            "slug": slug,
            "status": "publish",
            "recovered": True,
        }

    def create_published_post(self, topic_id, title, content):
        """Publish once, recover an identical published post, never blindly retry."""
        # Verify the dedicated account and its live-publishing capability on
        # every invocation, before even a recovery lookup.
        self.verify_current_user()
        slug = self._validate_article(topic_id, title, content)
        existing = self._lookup(slug)
        if len(existing) > 1:
            raise WordPressConflictError("Multiple production posts use this topic marker.")
        if existing:
            if not self._matches(existing[0], slug, title, content):
                raise WordPressConflictError(
                    "A production post already uses this topic marker with different content or status."
                )
            return {
                "post_id": existing[0]["id"],
                "slug": slug,
                "status": "publish",
                "recovered": True,
            }

        payload = {
            "title": title,
            "content": content,
            "slug": slug,
            "status": "publish",
        }
        try:
            created = self._request("POST", self.api_root + "/posts", payload)
        except WordPressTransportError as error:
            try:
                recovered = self._lookup(slug)
            except WordPressError as verify_error:
                raise WordPressUncertainResult(
                    "The production publish outcome is uncertain; no second publish request was sent."
                ) from verify_error
            if len(recovered) == 1 and self._matches(recovered[0], slug, title, content):
                return {
                    "post_id": recovered[0]["id"],
                    "slug": slug,
                    "status": "publish",
                    "recovered": True,
                }
            raise WordPressUncertainResult(
                "The production publish outcome could not be confirmed; no second publish request was sent."
            ) from error

        if (
            not isinstance(created, dict)
            or not isinstance(created.get("id"), int)
            or isinstance(created.get("id"), bool)
            or created["id"] <= 0
        ):
            raise WordPressUncertainResult(
                "WordPress did not confirm a valid production post ID; no second publish request was sent."
            )

        query = urlencode({
            "context": "edit",
            "_fields": "id,slug,status,title,content",
        })
        try:
            verified = self._request(
                "GET", self.api_root + "/posts/" + str(created["id"]) + "?" + query
            )
        except WordPressError as error:
            raise WordPressUncertainResult(
                "The production post ID was returned, but read-back verification failed; no second publish request was sent."
            ) from error
        if (
            not self._matches(verified, slug, title, content)
            or verified.get("id") != created["id"]
        ):
            raise WordPressUncertainResult(
                "The production post could not be verified exactly; no second publish request was sent."
            )
        return {
            "post_id": verified["id"],
            "slug": slug,
            "status": "publish",
            "recovered": False,
        }
