"""Fail-closed WordPress future-post scheduling for the dedicated publisher.

This module does not enable scheduling or call WordPress by itself. Callers must
first enforce article quality gates, authorization, the release window, and
progress checkpoints. Every create is followed by exact read-back verification.
"""
from datetime import datetime, timezone
from urllib.parse import urlencode

from .wordpress_production_client import WordPressProductionClient
from .wordpress_client import (
    WordPressConflictError,
    WordPressError,
    WordPressTransportError,
    WordPressUncertainResult,
)


class WordPressScheduledProductionClient(WordPressProductionClient):
    """Schedule one reviewed article as a future post on the approved live site."""

    @staticmethod
    def _validate_schedule(topic_id, title, content, scheduled_at):
        slug = WordPressProductionClient._validate_article(topic_id, title, content)
        if not isinstance(scheduled_at, datetime):
            raise ValueError("A timezone-aware scheduled release datetime is required.")
        if scheduled_at.tzinfo is None or scheduled_at.utcoffset() is None:
            raise ValueError("Scheduled release datetime must include a timezone.")
        if scheduled_at.utcoffset().total_seconds() != 0:
            raise ValueError("Scheduled release datetime must be expressed in UTC.")
        scheduled_utc = scheduled_at.astimezone(timezone.utc)
        if scheduled_utc <= datetime.now(timezone.utc):
            raise ValueError("Scheduled release time must be in the future.")
        return slug, scheduled_utc.strftime("%Y-%m-%dT%H:%M:%S")

    @staticmethod
    def _raw(value):
        return value.get("raw") if isinstance(value, dict) else value

    @classmethod
    def _matches_scheduled(cls, post, slug, title, content, date_gmt):
        return (
            isinstance(post, dict)
            and isinstance(post.get("id"), int)
            and not isinstance(post.get("id"), bool)
            and post["id"] > 0
            and post.get("slug") == slug
            and post.get("status") == "future"
            and cls._raw(post.get("title")) == title
            and cls._raw(post.get("content")) == content
            and post.get("date_gmt") == date_gmt
        )

    def _lookup_scheduled(self, slug):
        query = urlencode({
            "slug": slug,
            "status": "any",
            "context": "edit",
            "_fields": "id,slug,status,title,content,date_gmt",
        })
        result = self._request("GET", self.api_root + "/posts?" + query)
        if not isinstance(result, list):
            raise WordPressError("WordPress returned an invalid scheduled-post lookup.")
        return result

    def create_scheduled_post(self, topic_id, title, content, scheduled_at):
        """Create or recover one exact future post; never blindly retry a POST."""
        self.verify_current_user()
        slug, date_gmt = self._validate_schedule(
            topic_id, title, content, scheduled_at
        )
        existing = self._lookup_scheduled(slug)
        if len(existing) > 1:
            raise WordPressConflictError(
                "Multiple live posts use this topic marker; scheduling is blocked."
            )
        if existing:
            if not self._matches_scheduled(
                existing[0], slug, title, content, date_gmt
            ):
                raise WordPressConflictError(
                    "A live post already uses this topic marker with different content, status, or release time."
                )
            return {
                "post_id": existing[0]["id"],
                "slug": slug,
                "status": "future",
                "date_gmt": date_gmt,
                "recovered": True,
            }

        payload = {
            "title": title,
            "content": content,
            "slug": slug,
            "status": "future",
            "date_gmt": date_gmt,
        }
        try:
            created = self._request("POST", self.api_root + "/posts", payload)
        except WordPressTransportError as error:
            try:
                recovered = self._lookup_scheduled(slug)
            except WordPressError as verify_error:
                raise WordPressUncertainResult(
                    "The scheduled-post outcome is uncertain; no second create request was sent."
                ) from verify_error
            if (
                len(recovered) == 1
                and self._matches_scheduled(
                    recovered[0], slug, title, content, date_gmt
                )
            ):
                return {
                    "post_id": recovered[0]["id"],
                    "slug": slug,
                    "status": "future",
                    "date_gmt": date_gmt,
                    "recovered": True,
                }
            raise WordPressUncertainResult(
                "The scheduled post could not be confirmed; no second create request was sent."
            ) from error

        if (
            not isinstance(created, dict)
            or not isinstance(created.get("id"), int)
            or isinstance(created.get("id"), bool)
            or created["id"] <= 0
        ):
            raise WordPressUncertainResult(
                "WordPress did not confirm a scheduled post ID; no second create request was sent."
            )

        query = urlencode({
            "context": "edit",
            "_fields": "id,slug,status,title,content,date_gmt",
        })
        try:
            verified = self._request(
                "GET",
                self.api_root + "/posts/" + str(created["id"]) + "?" + query,
            )
        except WordPressError as error:
            raise WordPressUncertainResult(
                "The scheduled post was created but read-back verification failed; no second create request was sent."
            ) from error
        if (
            not self._matches_scheduled(
                verified, slug, title, content, date_gmt
            )
            or verified.get("id") != created["id"]
        ):
            raise WordPressUncertainResult(
                "The scheduled post could not be verified exactly; no second create request was sent."
            )
        return {
            "post_id": verified["id"],
            "slug": slug,
            "status": "future",
            "date_gmt": date_gmt,
            "recovered": False,
        }
