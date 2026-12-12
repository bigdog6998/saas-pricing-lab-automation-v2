"""Discover additional official pages using Gemini Google Search grounding.

Search results are candidates only. A candidate counts as evidence only after
it passes the existing URL allowlist and the official page fetcher succeeds.
"""
import os
from urllib.parse import urlparse

from google import genai
from google.genai import types

from .gemini_retry import generate_content_with_fallback
from .official_sources import normalize_approved_domains, normalize_hostname, validate_source_url


MAX_DISCOVERY_CANDIDATES = 20


def discover_official_source_urls(
    topic_id: str,
    title: str,
    research_prompt: str,
    seed_urls: list,
    approved_domains: list,
    max_sources: int = 10,
) -> list:
    """Return seed URLs plus grounded, allowlisted official-page candidates."""
    if not isinstance(seed_urls, list) or not seed_urls:
        raise ValueError("At least one seed source URL is required.")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("A topic title is required for source discovery.")
    if not isinstance(research_prompt, str) or not research_prompt.strip():
        raise ValueError("A research prompt is required for source discovery.")
    if not isinstance(max_sources, int) or isinstance(max_sources, bool) or not 5 <= max_sources <= 10:
        raise ValueError("The source discovery limit must be between five and ten.")

    approved = normalize_approved_domains(approved_domains)
    selected = []
    seen = set()
    for url in seed_urls:
        validate_source_url(url, approved)
        parsed = urlparse(url)
        canonical = parsed._replace(
            netloc=normalize_hostname(parsed.hostname),
            fragment="",
        ).geturl().rstrip("/")
        if canonical not in seen:
            selected.append(url)
            seen.add(canonical)

    if len(selected) >= max_sources:
        return selected[:max_sources]

    api_key = os.getenv("GEMINI_API_KEY")
    if not isinstance(api_key, str) or not api_key.strip():
        raise RuntimeError("GEMINI_API_KEY is not configured for source discovery.")

    domains = ", ".join(sorted(approved))
    seed_text = "\n".join(selected)
    prompt = f"""
Find additional official source pages for a SaaS buyer research project.

Topic ID: {topic_id}
Article title: {title}
Research scope: {research_prompt[:3500]}
Approved publisher domains (use only these exact domains or their www variant):
{domains}

Already supplied seed pages:
{seed_text}

Use Google Search to identify up to {MAX_DISCOVERY_CANDIDATES} additional,
distinct, directly relevant pages published by the approved vendor(s).
Prioritize official pricing details, plan comparison tables, feature/limit
documentation, billing terms, credits/usage rules, and official help-center
articles. Do not return search-result pages, social posts, third-party blogs,
affiliate pages, generic home pages, or duplicate/near-duplicate URLs.
Do not invent URLs. Return a short explanation only; the application will
extract actual URLs from Google Search grounding metadata and independently
fetch each page. Search snippets do not count as research evidence.
"""

    model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
    fallback_model = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite")
    client = genai.Client(api_key=api_key.strip())
    try:
        response, _ = generate_content_with_fallback(
            client,
            prompt,
            model,
            fallback_model,
            config=types.GenerateContentConfig(
                tools=[types.Tool(google_search=types.GoogleSearch())],
                max_output_tokens=1200,
            ),
        )
    finally:
        client.close()

    candidates = []
    response_candidates = getattr(response, "candidates", None) or []
    for candidate in response_candidates:
        metadata = getattr(candidate, "grounding_metadata", None)
        chunks = getattr(metadata, "grounding_chunks", None) or []
        for chunk in chunks:
            web = getattr(chunk, "web", None)
            uri = getattr(web, "uri", None) if web is not None else None
            if not isinstance(uri, str) or not uri.strip():
                continue
            try:
                parsed = validate_source_url(uri, approved)
            except (TypeError, ValueError):
                continue
            canonical = parsed._replace(
                netloc=normalize_hostname(parsed.hostname),
                fragment="",
            ).geturl().rstrip("/")
            if canonical in seen:
                continue
            seen.add(canonical)
            candidates.append(uri)
            if len(candidates) >= MAX_DISCOVERY_CANDIDATES:
                break
        if len(candidates) >= MAX_DISCOVERY_CANDIDATES:
            break

    selected.extend(candidates[: max_sources - len(selected)])
    if len(selected) < 5:
        raise ValueError(
            "Source discovery did not find enough approved official pages. "
            "Research is held before drafting."
        )
    return selected
