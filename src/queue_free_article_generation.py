"""Queue-free topic generation connected to the full evidence-led article pipeline.

A fresh topic is generated for each attempt. The existing research, evidence,
fact-check, specialist review, repair, duplicate, and quality gates remain the
single authority for article approval. This module never publishes to WordPress.
"""
from __future__ import annotations

import hashlib
import os
import re

from google import genai

from .approved_sources import KNOWN_VENDOR_PUBLISHER_DOMAINS, registrable_domain, vendor_brand_terms
from .gemini_retry import gemini_http_options
from .lean_article_pipeline import (
    _clean_json_response,
    _generate,
    append_generation_diagnostic,
    build_topic_prompt,
    load_seed_context,
)
from .official_sources import validate_source_url
from .quality_checks import find_duplicate_articles
from .source_discovery import validate_discovered_source_url


FLASH_LITE_MODEL = "gemini-3.5-flash-lite"
REQUIRED_TOPIC_FIELDS = (
    "title",
    "primary_keyword",
    "research_prompt",
    "vendor_name",
    "source_url",
)


def generate_fresh_topic(
    *,
    existing_titles: list[str] | None = None,
    seed_context: str | None = None,
    api_key: str | None = None,
) -> tuple[dict, list[str], str]:
    """Generate and validate one fresh topic without drafting an article."""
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
            if domain in KNOWN_VENDOR_PUBLISHER_DOMAINS
            and bool(brand_terms.intersection(vendor_terms))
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
    append_generation_diagnostic({
        "stage": "topic_source_validation",
        "status": "accepted",
        "vendor_name": topic["vendor_name"][:120],
        "source_url": topic["source_url"][:500],
        "vendor_domain": vendor_domain,
        "source_classification": "vendor_primary" if vendor_domain else "non_vendor_candidate",
    })
    return topic, [domain], vendor_domain


def _stable_topic_id(title: str) -> str:
    """Use a deterministic safe ID so interrupted work can resume its checkpoint."""
    digest = hashlib.sha256(title.strip().casefold().encode("utf-8")).hexdigest()[:32]
    return "fresh-" + digest


def generate_verified_article(
    *,
    existing_titles: list[str] | None = None,
    existing_articles: list[dict] | None = None,
    seed_context: str | None = None,
    api_key: str | None = None,
    progress_path=None,
    word_target: int = 2200,
) -> dict:
    """Generate a topic, then run it through the complete existing article pipeline.

    The returned article is accepted only when every existing quality gate
    passes. The pipeline stores its own local checkpoint; no WordPress write
    or scheduling action is performed here.
    """
    topic, approved_domains, vendor_domain = generate_fresh_topic(
        existing_titles=existing_titles,
        seed_context=seed_context,
        api_key=api_key,
    )

    from .article_pipeline import create_article

    kwargs = {
        "topic_id": _stable_topic_id(topic["title"]),
        "title": topic["title"].strip(),
        "research_prompt": topic["research_prompt"].strip(),
        "source_url": topic["source_url"].strip(),
        "approved_domains": approved_domains,
        "primary_keyword": topic["primary_keyword"].strip(),
        "word_target": word_target,
        "vendor_domains": [vendor_domain] if vendor_domain else [],
    }
    if progress_path is not None:
        kwargs["progress_path"] = progress_path

    result = create_article(**kwargs)
    if not isinstance(result, dict):
        raise ValueError("The full article pipeline returned an invalid result.")
    quality = result.get("quality")
    article_record = result.get("article")
    article_text = article_record.get("article") if isinstance(article_record, dict) else None
    if not isinstance(quality, dict) or quality.get("passed") is not True:
        raise ValueError("The full evidence-led article pipeline did not approve this article.")
    if not isinstance(article_text, str) or not article_text.strip():
        raise ValueError("The full article pipeline returned no article text.")

    batch_corpus = []
    for index, record in enumerate(existing_articles or [], start=1):
        if not isinstance(record, dict):
            continue
        prior_text = record.get("article") or record.get("content")
        if not isinstance(prior_text, str) or not prior_text.strip():
            continue
        prior_id = record.get("topic_id") or record.get("article_id") or f"batch-item-{index}"
        batch_corpus.append({"topic_id": str(prior_id), "article": prior_text})
    batch_duplicates = find_duplicate_articles(article_text, batch_corpus)
    if batch_duplicates:
        raise ValueError(
            "Generated article duplicates existing batch content: "
            + ", ".join(batch_duplicates[:10])
        )

    research = result.get("research") if isinstance(result.get("research"), dict) else {}
    return {
        "topic": {
            **topic,
            "title": result.get("title", topic["title"]),
        },
        "article": article_text,
        "quality": quality,
        "research": research,
        "source": {
            "source_urls": research.get("source_urls", []),
            "source_count": len(research.get("sources", [])),
        },
        "models": {
            "topic": FLASH_LITE_MODEL,
            "research": research.get("model_config", {}),
            "writer": article_record.get("model") if isinstance(article_record, dict) else None,
        },
        "published": False,
        "wordpress_written": False,
        "pipeline": "full_evidence_led_article_pipeline",
    }
