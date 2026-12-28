"""One-call-per-topic, grounded Google Search for official vendor pricing URLs.

Search results are untrusted candidates. This module never validates or changes
catalogue status; a separate keyless job performs deterministic page checks.
"""
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from google import genai
from google.genai import types

from scripts.verify_topic_ideas import _matching_vendor_terms
from src.ai_controls import EmergencyStopError, GeminiBudgetExceeded, assert_not_stopped
from src.approved_sources import (
    KNOWN_VENDOR_PUBLISHER_DOMAINS,
    VENDOR_DOMAIN_BRAND_ALIASES,
    vendor_brand_terms,
)
from src.gemini_retry import (
    GeminiAuthenticationError,
    GeminiConfigurationError,
    generate_content_with_fallback,
    gemini_http_options,
)
from src.topic_idea_audit import load_audit_log
from src.topic_idea_catalog import load_catalog
from src.topic_idea_verification import idea_has_pricing_intent
from src.official_sources import normalize_hostname
from src.source_discovery import (
    _grounding_publisher_domain,
    _publisher_urls_from_grounding_text,
    validate_discovered_source_url,
)

CATALOG_PATH = Path("data/topic_ideas.json")
AUDIT_PATH = Path("data/topic_idea_audit.json")
OUTPUT_PATH = Path("artifacts/paid_vendor_pricing_candidates.json")
MAX_BATCH_SIZE = 500
SEARCH_COOLDOWN = timedelta(days=7)
GENERIC_VENDOR_ALIASES = {"cloud"}


def _vendor_roots_for_idea(idea):
    """Return curated roots whose known brand names appear in the topic."""
    topic_text = f'{idea.get("title", "")} {idea.get("primary_keyword", "")}'
    explicit = {
        normalize_hostname(domain)
        for domain, aliases in VENDOR_DOMAIN_BRAND_ALIASES.items()
        if _matching_vendor_terms(
            {term for term in aliases if term.casefold() not in GENERIC_VENDOR_ALIASES},
            topic_text,
        )
    }
    if explicit:
        return sorted(explicit)

    matches = set()
    for domain in KNOWN_VENDOR_PUBLISHER_DOMAINS:
        root = normalize_hostname(domain)
        if _matching_vendor_terms(
            {term for term in vendor_brand_terms(root)
             if term.casefold() not in GENERIC_VENDOR_ALIASES},
            topic_text,
        ):
            matches.add(root)
    return sorted(matches)


def _recent_paid_search_ids(audit_log, now):
    recent = set()
    for record in audit_log.get("events", []):
        event = record.get("event", {})
        if event.get("event_type") != "idea_paid_vendor_pricing_search":
            continue
        if event.get("outcome") == "search_error":
            continue
        value = event.get("searched_at")
        if not isinstance(value, str):
            continue
        try:
            stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            continue
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        if now - stamp.astimezone(timezone.utc) < SEARCH_COOLDOWN:
            idea_id = event.get("idea_id")
            if isinstance(idea_id, str):
                recent.add(idea_id)
    return recent


def _candidate_urls(response, expected_root):
    """Keep only printed URLs whose host was independently named in grounding metadata."""
    publisher_domains = set()
    for candidate in getattr(response, "candidates", None) or []:
        metadata = getattr(candidate, "grounding_metadata", None)
        for chunk in getattr(metadata, "grounding_chunks", None) or []:
            web = getattr(chunk, "web", None)
            domain = _grounding_publisher_domain(web)
            if domain:
                publisher_domains.add(domain)

    response_text = getattr(response, "text", "") or ""
    urls = _publisher_urls_from_grounding_text(response_text, publisher_domains)
    selected = []
    seen = set()
    for url in urls:
        try:
            parsed = validate_discovered_source_url(url)
            host = normalize_hostname(parsed.hostname)
        except (TypeError, ValueError):
            continue
        if not (host == expected_root or host.endswith("." + expected_root)):
            continue
        canonical = parsed._replace(query="", fragment="").geturl().rstrip("/")
        if canonical not in seen:
            seen.add(canonical)
            selected.append(url)
        if len(selected) >= 3:
            break
    return selected


def _prompt(idea, vendor_root):
    title = " ".join(str(idea.get("title", "" )).split())[:240]
    keyword = " ".join(str(idea.get("primary_keyword", "")).split())[:200]
    brand_terms = sorted(vendor_brand_terms(vendor_root))
    return f"""
Use Google Search now to locate the official vendor pricing page for this
specific pricing topic.

Topic title: {title}
Primary keyword: {keyword}
Curated vendor website root: {vendor_root}
Known brand names: {", ".join(brand_terms)}

Return the exact full HTTPS URL of the vendor's own current pricing, plans,
billing, or official pricing-help page. The URL must be on {vendor_root} or
one of its subdomains. Prefer a direct pricing page, not a homepage, blog,
review site, marketplace, community, or search-results page.

Do not guess or construct a URL. Do not return a third-party page. If Google
Search does not surface an official page, clearly say that no suitable
official URL was found. The application will independently fetch and verify
every proposed URL; your answer is only a search lead.
"""


def run_paid_search(batch_size=20, catalog_path=CATALOG_PATH,
                    audit_path=AUDIT_PATH, output_path=OUTPUT_PATH):
    if (not isinstance(batch_size, int) or isinstance(batch_size, bool)
            or not 1 <= batch_size <= MAX_BATCH_SIZE):
        raise ValueError(f"batch_size must be between 1 and {MAX_BATCH_SIZE}.")

    api_key = os.getenv("GEMINI_API_KEY")
    if not isinstance(api_key, str) or not api_key.strip():
        raise GeminiConfigurationError("GEMINI_API_KEY is not configured.")
    assert_not_stopped()

    catalog = load_catalog(catalog_path)
    audit = load_audit_log(audit_path)
    now = datetime.now(timezone.utc)
    recent_ids = _recent_paid_search_ids(audit, now)

    eligible = []
    skipped = {"no_unique_curated_vendor": 0, "no_pricing_intent": 0,
               "recently_searched": 0}
    for idea in catalog["ideas"]:
        if idea.get("status") != "needs_sources":
            continue
        if not idea_has_pricing_intent(idea):
            skipped["no_pricing_intent"] += 1
            continue
        if idea.get("idea_id") in recent_ids:
            skipped["recently_searched"] += 1
            continue
        roots = _vendor_roots_for_idea(idea)
        if len(roots) != 1:
            skipped["no_unique_curated_vendor"] += 1
            continue
        eligible.append((idea, roots[0]))

    eligible.sort(key=lambda pair: (
        pair[0].get("discovered_at", ""),
        pair[0].get("idea_id", ""),
    ))
    batch = eligible[:batch_size]
    if not batch:
        result = {
            "batch_size": batch_size, "eligible_topics": 0,
            "ideas_searched": 0, "paid_model_calls": 0,
            "grounded_candidates": 0, "skipped": skipped, "items": [],
        }
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        Path(output_path).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        return result

    model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip()
    fallback_model = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite").strip()
    client = genai.Client(api_key=api_key.strip(), http_options=gemini_http_options())
    items = []
    paid_calls = 0
    grounded_count = 0
    try:
        for idea, vendor_root in batch:
            assert_not_stopped()
            item = {
                "idea_id": idea["idea_id"],
                "vendor_root": vendor_root,
                "model": model,
                "candidate_urls": [],
                "outcome": "no_grounded_official_url",
                "error_type": None,
            }
            try:
                paid_calls += 1
                response, used_model = generate_content_with_fallback(
                    client,
                    _prompt(idea, vendor_root),
                    model,
                    fallback_model,
                    config=types.GenerateContentConfig(
                        tools=[types.Tool(google_search=types.GoogleSearch())],
                        max_output_tokens=1200,
                    ),
                    max_attempts=1,
                    fallback_max_attempts=1,
                    allow_fallback=False,
                )
                item["model"] = used_model
                urls = _candidate_urls(response, vendor_root)
                item["candidate_urls"] = urls
                if urls:
                    item["outcome"] = "grounded_candidate_found"
                    grounded_count += len(urls)
            except (EmergencyStopError, GeminiBudgetExceeded,
                    GeminiAuthenticationError, GeminiConfigurationError):
                raise
            except Exception as error:
                item["outcome"] = "search_error"
                item["error_type"] = type(error).__name__[:100]
                items.append(item)
                # Authentication/configuration/provider errors are not repaired
                # by spending more calls on the remaining topics in this batch.
                break
            items.append(item)
    finally:
        client.close()

    result = {
        "created_at": now.isoformat(),
        "batch_size": batch_size,
        "eligible_topics": len(eligible),
        "ideas_searched": len(items),
        "paid_model_calls": paid_calls,
        "grounded_candidates": grounded_count,
        "skipped": skipped,
        "items": items,
        "article_jobs_created": 0,
        "wordpress_actions": 0,
    }
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    Path(output_path).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch-size", type=int, default=20)
    parser.add_argument("--output", default=str(OUTPUT_PATH))
    args = parser.parse_args()
    print(json.dumps(run_paid_search(args.batch_size, output_path=args.output), indent=2))


if __name__ == "__main__":
    main()
