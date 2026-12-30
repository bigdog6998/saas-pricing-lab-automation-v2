"""Small queue-free article path: choose a topic, verify a source, and write.

Posting is intentionally separate. This module never writes to WordPress.
"""
from __future__ import annotations

import os
import re

from google import genai

from .approved_sources import registrable_domain, vendor_brand_terms
from .gemini_retry import gemini_http_options
from .lean_article_pipeline import (
    _clean_json_response,
    _generate,
    append_generation_diagnostic,
    build_topic_prompt,
    load_seed_context,
)
from .official_sources import validate_source_url
from .source_discovery import discover_official_source_urls, validate_discovered_source_url
from .topic_idea_catalog import load_catalog


FLASH_LITE_MODEL = "gemini-3.5-flash-lite"
REQUIRED_TOPIC_FIELDS = (
    "title",
    "primary_keyword",
    "research_prompt",
    "vendor_name",
    "source_url",
)


_CATALOG_STOP_WORDS = {
    "and", "the", "for", "with", "from", "what", "how", "which",
    "into", "your", "their", "about", "guide", "explained", "breakdown",
    "pricing", "price", "plans", "plan", "software", "saas", "2026", "2027",
}


def _catalog_source_candidates(topic: dict, limit: int = 9) -> list[str]:
    """Find existing URL leads relevant to a freshly generated topic.

    The idea catalogue is a source pool, not a topic queue: Gemini still chooses
    the article topic. Catalogue URLs are only untrusted research candidates
    and must pass the normal URL, fetch, relevance, and evidence checks.
    """
    try:
        ideas = load_catalog().get("ideas", [])
    except (OSError, TypeError, ValueError):
        return []

    def tokens(value):
        return {
            token for token in re.findall(r"[a-z0-9]+", str(value).casefold())
            if len(token) >= 3 and token not in _CATALOG_STOP_WORDS
        }

    topic_terms = tokens(" ".join((
        topic.get("title", ""),
        topic.get("primary_keyword", ""),
        topic.get("research_prompt", ""),
        topic.get("vendor_name", ""),
    )))
    ranked = []
    for index, idea in enumerate(ideas):
        idea_terms = tokens(" ".join((
            idea.get("title", ""),
            idea.get("primary_keyword", ""),
            idea.get("category", ""),
        )))
        overlap = topic_terms & idea_terms
        # Require at least two meaningful matching terms to avoid feeding
        # unrelated catalogue pages into a new article's research.
        if len(overlap) < 2:
            continue
        urls = list(idea.get("official_source_urls", [])) + list(
            idea.get("candidate_source_urls", [])
        )
        ranked.append((len(overlap), len(overlap) / max(1, len(idea_terms)), -index, urls))

    ranked.sort(reverse=True)
    result = []
    seen = set()
    for _count, _ratio, _position, urls in ranked:
        for url in urls:
            try:
                parsed = validate_discovered_source_url(url)
                canonical = parsed._replace(query="", fragment="").geturl().rstrip("/")
            except (TypeError, ValueError):
                continue
            if canonical in seen:
                continue
            seen.add(canonical)
            result.append(url)
            if len(result) >= limit:
                return result
    return result


def generate_fresh_topic(
    *,
    existing_titles: list[str] | None = None,
    seed_context: str | None = None,
    api_key: str | None = None,
) -> tuple[dict, list[str], str | None, list[str]]:
    """Generate a topic and attach relevant catalogue URLs as untrusted research candidates."""
    titles = list(existing_titles or [])[-200:]
    context = seed_context if seed_context is not None else load_seed_context()
    key = api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "")
    if not isinstance(key, str) or not key.strip():
        raise RuntimeError("The existing GEMINI_API_KEY repository secret is required.")

    client = genai.Client(
        api_key=key.strip(),
        http_options=gemini_http_options(),
    )
    try:
        response_text, _ = _generate(
            client,
            build_topic_prompt(context, titles),
            FLASH_LITE_MODEL,
            FLASH_LITE_MODEL,
            stage="topic_generation",
        )
    finally:
        client.close()

    try:
        topic = _clean_json_response(response_text)
    except Exception as error:
        append_generation_diagnostic({
            "stage": "topic_validation",
            "status": "rejected",
            "error_type": type(error).__name__,
            "error": str(error)[:1000],
            "raw_output": response_text[:20000],
        })
        raise
    try:
        if set(topic) != set(REQUIRED_TOPIC_FIELDS) or not all(
            isinstance(topic.get(field), str) and topic[field].strip()
            for field in REQUIRED_TOPIC_FIELDS
        ):
            raise ValueError("Generated topic is missing required fields.")
        if len(topic["title"]) > 240 or len(topic["research_prompt"]) > 4000:
            raise ValueError("Generated topic fields exceed their allowed size.")
        if not re.fullmatch(r"[a-z0-9][a-z0-9 .&'()+-]{1,100}", topic["vendor_name"], re.I):
            raise ValueError("Generated vendor name is invalid.")
    except Exception as error:
        append_generation_diagnostic({
            "stage": "topic_schema_validation",
            "status": "rejected",
            "error_type": type(error).__name__,
            "error": str(error)[:1000],
            "raw_output": response_text[:20000],
        })
        raise

    try:
        parsed = validate_discovered_source_url(topic["source_url"])
        # The publisher-role catalogue classifies sources; it is not a fetch allowlist.
        # Use the selected vendor's registrable root as the narrow fetch boundary.
        domain = registrable_domain(parsed.hostname)
        validate_source_url(topic["source_url"], {domain})
        brand_terms = {
            term.casefold()
            for brand in vendor_brand_terms(domain)
            for term in re.findall(r"[a-z0-9]+", brand.casefold())
        }
        vendor_terms = set(re.findall(r"[a-z0-9]+", topic["vendor_name"].casefold()))
        # A source does not need to be hosted by the vendor being researched.
        # Only classify it as vendor-primary when its host matches the vendor
        # name or is a known vendor publisher; all other safe domains remain
        # eligible for the downstream evidence and publisher-quality gates.
        vendor_domain = (
            domain
            if bool(brand_terms.intersection(vendor_terms))
            else None
        )
    except Exception as error:
        append_generation_diagnostic({
            "stage": "topic_source_validation",
            "status": "rejected",
            "vendor_name": topic.get("vendor_name", "")[:120],
            "source_url": topic.get("source_url", "")[:500],
            "error_type": type(error).__name__,
            "error": str(error)[:1000],
        })
        raise
    # Treat the model-proposed URL only as a candidate, never as evidence.
    # Discovery validates its HTTPS shape; generate_one_article then fetches
    # the actual page and applies the normal content and factual quality gates.
    # This also avoids making an article depend on search-engine HTML access
    # when the topic already includes a direct publisher URL.
    catalog_urls = _catalog_source_candidates(topic, limit=3)
    discovery_seed_urls = [topic["source_url"], *catalog_urls]
    candidates = discover_official_source_urls(
        topic_id=topic["title"][:120],
        title=f'"{topic["vendor_name"]}" {topic["title"]}',
        research_prompt=topic["research_prompt"],
        seed_urls=discovery_seed_urls,
        # The publisher catalogue classifies sources; it is not a domain
        # allowlist. Every candidate still passes HTTPS/SSRF checks and is
        # fetched and quality-checked before its evidence can be used.
        approved_domains=[],
        max_sources=10,
        target_sources=1,
        target_domains=1,
        target_independent_domains=0,
        vendor_domains=[vendor_domain] if vendor_domain else [],
    )
    # When the vendor's own domain is known, prefer its primary pricing
    # page for exact plan and billing claims. Keep all other grounded candidates
    # in reserve order so an independent publisher remains a valid fallback.
    ordered_candidates = list(candidates)
    if vendor_domain:
        ordered_candidates.sort(
            key=lambda url: (
                registrable_domain(
                    validate_discovered_source_url(url).hostname
                ) != vendor_domain
            )
        )
    selected_url = next(
        (url for url in ordered_candidates if validate_discovered_source_url(url)),
        None,
    )
    if not selected_url:
        raise ValueError("Search engines did not find a usable source for the proposed SaaS topic.")
    selected_domain = registrable_domain(
        validate_discovered_source_url(selected_url).hostname
    )
    validate_source_url(selected_url, {selected_domain})
    topic["source_url"] = selected_url
    append_generation_diagnostic({
        "stage": "topic_source_validation",
        "status": "accepted",
        "vendor_name": topic["vendor_name"][:120],
        "source_url": selected_url[:500],
        "vendor_domain": vendor_domain,
        "source_classification": "vendor_primary" if vendor_domain else "non_vendor_candidate",
    })
    candidate_urls = list(ordered_candidates)
    return topic, sorted({
        registrable_domain(validate_discovered_source_url(url).hostname)
        for url in candidate_urls
    }), vendor_domain, candidate_urls


def generate_verified_article(
    *,
    existing_titles: list[str] | None = None,
    existing_articles: list[dict] | None = None,
    seed_context: str | None = None,
    api_key: str | None = None,
) -> dict:
    """Run the simple three-part path: research one source, write, return for posting.

    The posting stage is deliberately separate. This function never writes to
    WordPress, schedules, or publishes anything.
    """
    from . import lean_article_pipeline

    topic, approved_domains, _vendor_domain, candidate_urls = generate_fresh_topic(
        existing_titles=existing_titles,
        seed_context=seed_context,
        api_key=api_key,
    )
    try:
        result = lean_article_pipeline.generate_one_article(
            seed_context=seed_context,
            existing_titles=existing_titles,
            existing_articles=existing_articles,
            topic=topic,
            approved_domains=approved_domains,
            vendor_domain=_vendor_domain,
            candidate_source_urls=candidate_urls,
            api_key=api_key,
        )
    except Exception as error:
        # Let the batch runner avoid paying to retry this same failed topic.
        try:
            error.attempted_topic_title = topic.get("title", "")
        except Exception:
            pass
        raise
    article = result.get("article")
    quality = result.get("quality")
    source = result.get("source", {})
    if not isinstance(article, str) or not article.strip():
        raise ValueError("The writer returned no article.")
    if not isinstance(quality, dict) or quality.get("passed") is not True:
        raise ValueError("The writer's article did not pass the factual quality checks.")
    if not isinstance(source, dict) or not source.get("source_url"):
        raise ValueError("Research did not return a verified source.")

    return {
        "topic": topic,
        "article": article,
        "quality": quality,
        "research": {
            "source_urls": [source["source_url"]],
            "sources": [source],
            "source_count": 1,
        },
        "source": {
            "source_urls": [source["source_url"]],
            "source_count": 1,
        },
        "models": {
            "topic": FLASH_LITE_MODEL,
            "writer": result.get("models", {}).get("article"),
        },
        "published": False,
        "wordpress_written": False,
        "pipeline": "simple_research_write_post",
    }
