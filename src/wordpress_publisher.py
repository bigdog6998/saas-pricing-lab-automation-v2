"""Explicitly gated, draft-only handoff from reviewed articles to WordPress."""
import os

import bleach
import markdown

from . import config
from .progress_store import get_topic_progress, save_progress
from .wordpress_client import (
    WordPressConflictError,
    WordPressDraftClient,
)



ALLOWED_HTML_TAGS = {
    "a", "blockquote", "br", "code", "del", "em", "h1", "h2",
    "h3", "h4", "h5", "h6", "hr", "li", "ol", "p", "pre",
    "strong", "table", "tbody", "td", "th", "thead", "tr", "ul",
}
ALLOWED_HTML_ATTRIBUTES = {
    "a": ["href", "title"],
    "td": ["align"],
    "th": ["align"],
}


def render_markdown_for_wordpress(article_markdown):
    """Render Markdown to safe HTML suitable for the WordPress content field."""
    if not isinstance(article_markdown, str) or not article_markdown.strip():
        raise ValueError("Article Markdown is required.")
    try:
        rendered = markdown.markdown(
            article_markdown,
            extensions=["extra", "sane_lists"],
            output_format="html5",
        )
        sanitized = bleach.clean(
            rendered,
            tags=ALLOWED_HTML_TAGS,
            attributes=ALLOWED_HTML_ATTRIBUTES,
            protocols={"http", "https", "mailto"},
            strip=True,
            strip_comments=True,
        )
    except Exception as error:
        raise ValueError("Article Markdown could not be safely rendered.") from error
    if not sanitized.strip():
        raise ValueError("Rendered article content is empty.")
    return sanitized


def create_wordpress_draft(
    topic_id,
    article_result,
    progress_path=None,
    client=None,
):
    """Create a verified WordPress draft only after a passing review.

    This function is not called by the starter workflow. It requires the
    separate ALLOW_WORDPRESS_DRAFTS opt-in and never creates public posts.
    """
    if not config.ALLOW_WORDPRESS_DRAFTS:
        raise PermissionError("WordPress draft creation is disabled.")

    if not isinstance(article_result, dict):
        raise ValueError("A reviewed article result is required.")
    quality = article_result.get("quality")
    if (
        article_result.get("approved_for_review") is not True
        or not isinstance(quality, dict)
        or quality.get("passed") is not True
        or article_result.get("published") is not False
    ):
        raise ValueError("Only an unpublished article that passed review can be drafted.")

    article = article_result.get("article")
    if not isinstance(article, dict):
        raise ValueError("Reviewed article content is missing.")
    title = article.get("title")
    content_markdown = article.get("article")
    if (
        not isinstance(title, str)
        or not title.strip()
        or not isinstance(content_markdown, str)
        or not content_markdown.strip()
    ):
        raise ValueError("Reviewed article content is invalid.")
    content = render_markdown_for_wordpress(content_markdown)

    if client is None:
        site_url = os.getenv("WP_URL", "").strip()
        username = os.getenv("WP_USER", "").strip()
        application_password = os.getenv("WP_APP_PASSWORD", "").strip()
        if not all((site_url, username, application_password)):
            raise ValueError("WordPress credentials must be configured as protected secrets.")
        client = WordPressDraftClient(
            site_url, username, application_password
        )

    progress = get_topic_progress(topic_id, progress_path) if progress_path else get_topic_progress(topic_id)
    if progress and progress.get("status") == "published":
        raise WordPressConflictError(
            "This topic is already recorded as publicly published."
        )

    draft = client.create_draft(topic_id, title, content)
    if (
        not isinstance(draft, dict)
        or not isinstance(draft.get("post_id"), int)
        or isinstance(draft.get("post_id"), bool)
        or draft["post_id"] <= 0
        or draft.get("status") != "draft"
        or draft.get("slug") != "spl-" + topic_id
    ):
        raise WordPressConflictError(
            "WordPress did not confirm a verified draft record."
        )

    previous_checkpoint = (
        progress.get("checkpoint_data", {}) if isinstance(progress, dict) else {}
    )
    previous_draft = (
        previous_checkpoint.get("wordpress_draft")
        if isinstance(previous_checkpoint, dict) else None
    )
    if "wordpress_draft" in previous_checkpoint and not isinstance(previous_draft, dict):
        raise WordPressConflictError(
            "The saved WordPress draft checkpoint is invalid."
        )
    if isinstance(previous_draft, dict):
        if (
            previous_draft.get("post_id") != draft["post_id"]
            or previous_draft.get("slug") != draft["slug"]
        ):
            raise WordPressConflictError(
                "A different WordPress draft ID is already recorded for this topic."
            )

    status = progress.get("status", "in_progress") if isinstance(progress, dict) else "in_progress"
    save_args = {
        "topic_id": topic_id,
        "completed_steps": ["wordpress_draft_verified"],
        "status": status,
        "checkpoint_data": {"wordpress_draft": draft},
    }
    if progress_path is not None:
        save_args["path"] = progress_path
    save_progress(**save_args)

    return draft
