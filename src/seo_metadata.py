"""Deterministic, extractive SEO metadata for reviewed SaaS Pricing Lab articles.

Descriptions are derived only from the reviewed article text. This module
never calls an AI service, invents keyword metrics, or sends network requests.
"""
from __future__ import annotations

import html
import re


BRAND_SUFFIX = " | SaaS Pricing Lab"
MAX_SEO_TITLE = 60
MAX_META_DESCRIPTION = 160
MIN_META_DESCRIPTION = 70


def _plain_text(value: str) -> str:
    value = re.sub(r"\[([^\]]+)\]\((?:https?://)[^)]+\)", r"\1", value)
    value = re.sub(r"<https?://[^>]+>", " ", value)
    value = re.sub(r"<[^>]*>", " ", value)
    value = re.sub(r"https?://\S+", " ", value)
    value = re.sub(r"[*_~>#]", " ", value)
    value = html.unescape(value)
    return " ".join(value.split()).strip()


def _truncate_words(value: str, maximum: int) -> str:
    if len(value) <= maximum:
        return value
    shortened = value[:maximum + 1].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return shortened or value[:maximum].rstrip()


def build_seo_metadata(title: str, article_markdown: str, primary_keyword: str) -> dict:
    """Build bounded Yoast title, meta description, and focus keyphrase."""
    if not isinstance(title, str) or not title.strip() or len(title) > 300:
        raise ValueError("SEO metadata requires a valid article title.")
    if not isinstance(article_markdown, str) or not article_markdown.strip():
        raise ValueError("SEO metadata requires reviewed article content.")
    if not isinstance(primary_keyword, str) or not primary_keyword.strip():
        raise ValueError("SEO metadata requires the configured primary keyword.")

    title_text = " ".join(title.split())
    seo_title = title_text + BRAND_SUFFIX
    if len(seo_title) > MAX_SEO_TITLE:
        available = MAX_SEO_TITLE - len(BRAND_SUFFIX)
        seo_title = _truncate_words(title_text, available).rstrip(" |:-") + BRAND_SUFFIX
    if len(seo_title) > MAX_SEO_TITLE:
        seo_title = seo_title[:MAX_SEO_TITLE].rstrip()

    paragraphs = []
    for raw in re.split(r"\n\s*\n", article_markdown):
        candidate = raw.strip()
        if not candidate or candidate.startswith("#") or candidate.startswith("---"):
            continue
        if re.match(r"^\s*(?:[-*+] |\d+[.)] )", candidate):
            continue
        plain = _plain_text(candidate)
        if plain:
            paragraphs.append(plain)
        if len(paragraphs) >= 3:
            break

    if not paragraphs:
        raise ValueError("No suitable article introduction is available for a meta description.")
    description = " ".join(paragraphs)
    description = _truncate_words(description, MAX_META_DESCRIPTION)
    if len(description) < MIN_META_DESCRIPTION:
        raise ValueError("Article introduction is too short for a useful meta description.")

    keyword = " ".join(primary_keyword.split())
    return {
        "title": seo_title,
        "description": description,
        "focus_keyword": keyword,
    }


def validate_seo_metadata(metadata: dict) -> dict:
    """Validate the exact metadata contract before a WordPress write."""
    if not isinstance(metadata, dict) or set(metadata) != {
        "title", "description", "focus_keyword"
    }:
        raise ValueError("SEO metadata must contain title, description, and focus_keyword only.")
    title = metadata["title"]
    description = metadata["description"]
    keyword = metadata["focus_keyword"]
    if (
        not isinstance(title, str) or not title.strip()
        or len(title) > MAX_SEO_TITLE
        or not isinstance(description, str)
        or not MIN_META_DESCRIPTION <= len(description) <= MAX_META_DESCRIPTION
        or not isinstance(keyword, str) or not keyword.strip()
        or len(keyword) > 100
        or any(ord(char) < 32 for char in title + description + keyword)
    ):
        raise ValueError("SEO metadata values are invalid or exceed their safe length limits.")
    return {
        "title": title,
        "description": description,
        "focus_keyword": keyword,
    }
