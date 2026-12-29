"""Find official vendor pricing pages with free DDGS search, then verify deterministically.

Search results are untrusted leads. Only the existing official-page verifier can
promote an idea. Network/search failures never demote or delete catalogue records.
"""
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from src.approved_sources import (
    KNOWN_VENDOR_PUBLISHER_DOMAINS,
    VENDOR_DOMAIN_BRAND_ALIASES,
    vendor_brand_terms,
)
from src.official_sources import fetch_official_page, normalize_hostname
from src.source_discovery import validate_discovered_source_url
from src.topic_idea_audit import append_audit_events, load_audit_log
from src.topic_idea_catalog import load_catalog, save_catalog
from src.topic_idea_lifecycle import transition_idea_status
from src.topic_idea_verification import idea_has_pricing_intent, verify_idea_vendor_sources
from scripts.verify_topic_ideas import _matching_vendor_terms, _relevance_checked_fetcher, _vendor_root_for_url

CATALOG_PATH = Path("data/topic_ideas.json")
AUDIT_PATH = Path("data/topic_idea_audit.json")
OUTPUT_PATH = Path("artifacts/free_vendor_pricing_repair.json")
MAX_BATCH_SIZE = 100
SEARCH_BACKENDS = ("google", "bing", "brave", "duckduckgo", "startpage")
SEARCH_COOLDOWN = timedelta(days=7)
ERROR_RETRY_COOLDOWN = timedelta(hours=6)
GENERIC_VENDOR_ALIASES = {"cloud"}


def vendor_roots_for_idea(idea):
    """Return only an unambiguous curated vendor root named in the topic."""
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


def _recent_searches(audit_log, now):
    recent = {}
    for record in audit_log.get("events", []):
        event = record.get("event", {})
        if event.get("event_type") != "idea_free_vendor_pricing_search":
            continue
        idea_id = event.get("idea_id")
        value = event.get("searched_at")
        if not isinstance(idea_id, str) or not isinstance(value, str):
            continue
        try:
            stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            continue
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        stamp = stamp.astimezone(timezone.utc)
        retryable = event.get("retryable") is True
        previous = recent.get(idea_id)
        if previous is None or stamp >= previous[0]:
            recent[idea_id] = (stamp, retryable)
    return recent


def _query_for(idea, vendor_root):
    title = " ".join(str(idea.get("title", "")).split())[:180]
    keyword = " ".join(str(idea.get("primary_keyword", "")).split())[:140]
    aliases = sorted(vendor_brand_terms(vendor_root))
    brand = aliases[0] if aliases else vendor_root
    topic = re.sub(r"[^a-zA-Z0-9 -]", " ", f"{title} {keyword}")
    topic = " ".join(topic.split())[:220]
    return f'site:{vendor_root} {brand} pricing plans billing {topic}'[:500]


def _candidate_urls(searcher, idea, vendor_root):
    query = _query_for(idea, vendor_root)
    attempts = [query, f'{vendor_root} pricing plans billing {idea.get("primary_keyword", "")}']
    selected = []
    seen = set()
    diagnostics = []
    for search_query in attempts:
        for backend in SEARCH_BACKENDS:
            try:
                # DDGS may return a generator; consume it inside the try block so
                # iteration errors are recorded as backend failures, not lost.
                results = list(searcher.text(
                    search_query, region="us-en", safesearch="moderate",
                    max_results=8, backend=backend,
                ) or [])
                diagnostics.append({"backend": backend, "query": search_query, "status": "ok"})
            except Exception as error:
                diagnostics.append({
                    "backend": backend, "query": search_query,
                    "status": "error", "reason": f"{type(error).__name__}: {str(error)[:160]}",
                })
                continue
            for item in results:
                if not isinstance(item, dict):
                    continue
                raw_url = item.get("href") or item.get("url")
                try:
                    parsed = validate_discovered_source_url(raw_url)
                    host = normalize_hostname(parsed.hostname or "")
                except (TypeError, ValueError):
                    continue
                if not (host == vendor_root or host.endswith("." + vendor_root)):
                    continue
                canonical = parsed._replace(query="", fragment="").geturl().rstrip("/")
                if canonical in seen:
                    continue
                seen.add(canonical)
                selected.append(raw_url)
                if len(selected) >= 3:
                    return selected, diagnostics
            if selected:
                return selected, diagnostics
    if not selected:
        # Search providers can be unavailable or return no indexed result. Probe a
        # small set of conventional paths on the already-curated official vendor
        # domain; these are candidates only and cannot validate an idea by themselves.
        for path in ("/pricing", "/plans", "/pricing-and-packaging"):
            selected.append(f"https://{vendor_root}{path}")
    return selected[:3], diagnostics


def run_repair_batch(batch_size=50, catalog_path=CATALOG_PATH,
                     audit_path=AUDIT_PATH, output_path=OUTPUT_PATH,
                     searcher=None, fetcher=None, checked_at=None):
    if not isinstance(batch_size, int) or isinstance(batch_size, bool) or not 1 <= batch_size <= MAX_BATCH_SIZE:
        raise ValueError(f"batch_size must be between 1 and {MAX_BATCH_SIZE}.")
    stamp = checked_at or datetime.now(timezone.utc).isoformat()
    now = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now = now.astimezone(timezone.utc)

    if searcher is None:
        from ddgs import DDGS
        searcher = DDGS(timeout=8)
    page_fetcher = fetcher or fetch_official_page
    catalog = load_catalog(catalog_path)
    audit = load_audit_log(audit_path)
    recent = _recent_searches(audit, now)

    eligible = []
    skipped = {"no_pricing_intent": 0, "no_unique_curated_vendor": 0, "recent_search": 0}
    for idea in catalog["ideas"]:
        if idea.get("status") != "needs_sources":
            continue
        if not idea_has_pricing_intent(idea):
            skipped["no_pricing_intent"] += 1
            continue
        roots = vendor_roots_for_idea(idea)
        if len(roots) != 1:
            skipped["no_unique_curated_vendor"] += 1
            continue
        last = recent.get(idea["idea_id"])
        if last:
            last_checked, was_retryable = last
            cooldown = ERROR_RETRY_COOLDOWN if was_retryable else SEARCH_COOLDOWN
            if now - last_checked < cooldown:
                skipped["recent_search"] += 1
                continue
        eligible.append((idea, roots[0]))
    eligible.sort(key=lambda pair: (pair[0].get("discovered_at", ""), pair[0].get("idea_id", "")))
    batch = eligible[:batch_size]

    events = []
    items = []
    checked = validated = failed = transient = 0
    for idea, root in batch:
        checked += 1
        urls, diagnostics = _candidate_urls(searcher, idea, root)
        verified = None
        failures = []
        for url in urls:
            try:
                actual_root = _vendor_root_for_url(url)
                if actual_root != root:
                    continue
                candidate = dict(idea)
                candidate["candidate_source_urls"] = [url]
                candidate["official_source_urls"] = []
                report = verify_idea_vendor_sources(
                    candidate, {root: root},
                    fetcher=_relevance_checked_fetcher(idea, page_fetcher),
                )
                if report.get("passed") is True:
                    verified = report
                    break
                failures.extend(
                    f.get("reason", "verification_failed")
                    for f in report.get("failures", []) if isinstance(f, dict)
                )
            except (TypeError, ValueError, OSError) as error:
                failures.append(f"{type(error).__name__}: {str(error)[:180]}")

        if verified is not None:
            current = next(x for x in catalog["ideas"] if x["idea_id"] == idea["idea_id"])
            current["official_source_urls"] = list(verified["official_source_urls"])
            catalog, transition = transition_idea_status(
                catalog, idea["idea_id"], "validated",
                "Free public search located an official vendor page that passed the deterministic vendor, topic-relevance, and pricing-evidence checks.",
                stamp,
                source_validation={
                    "passed": True,
                    "official_source_urls": list(verified["official_source_urls"]),
                    "checked_at": verified["checked_at"],
                },
            )
            events.append(transition)
            validated += 1
            outcome = "validated"
        else:
            failed += 1
            text = " ".join(failures).casefold()
            is_transient = any(token in text for token in (
                "timeout", "timed out", "connection reset", "connection refused",
                "network is unreachable", "could not be resolved", "http error 429",
                "http error 500", "http error 502", "http error 503", "http error 504",
                "cloudflare", "captcha", "temporarily",
            ))
            transient += int(is_transient)
            outcome = "no_verified_candidate" if urls else "no_search_candidate"
        events.append({
            "event_type": "idea_free_vendor_pricing_search",
            "idea_id": idea["idea_id"],
            "searched_at": stamp,
            "vendor_root": root,
            "candidate_urls": urls,
            "outcome": outcome,
            # Any unsuccessful lookup can be retried; the shorter six-hour
            # cooldown prevents transient provider failures blocking a full week.
            "retryable": (
                outcome != "validated"
                and (
                    is_transient
                    or not any(d.get("status") == "ok" for d in diagnostics)
                )
            ),
            "failure_reasons": failures[:5],
            "search_diagnostics": diagnostics[:9],
            "paid_model_calls": 0,
        })
        items.append({
            "idea_id": idea["idea_id"], "title": idea["title"],
            "vendor_root": root, "candidate_urls": urls,
            "outcome": outcome, "failure_reasons": failures[:5],
        })

    save_catalog(catalog, catalog_path)
    if events:
        append_audit_events(events, audit_path)
    result = {
        "batch_size": batch_size, "eligible_topics": len(eligible),
        "ideas_searched": checked, "ideas_validated": validated,
        "ideas_not_validated": failed, "transient_failures": transient,
        "eligible_remaining_before_cooldown": max(0, len(eligible) - checked),
        "skipped": skipped, "catalogue_size": len(catalog["ideas"]),
        "validated_total": sum(1 for idea in catalog["ideas"] if idea.get("status") == "validated"),
        "items": items, "paid_model_calls": 0, "article_jobs_created": 0,
        "wordpress_actions": 0,
    }
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    Path(output_path).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    if searcher is not None and hasattr(searcher, "close"):
        searcher.close()
    return result


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch-size", type=int, default=50)
    parser.add_argument("--output", default=str(OUTPUT_PATH))
    args = parser.parse_args()
    print(json.dumps(run_repair_batch(args.batch_size, output_path=args.output), indent=2))


if __name__ == "__main__":
    main()
