"""Run one bounded, keyless web-discovery pass and persist inert ideas only."""
import json
import os
from concurrent.futures import ThreadPoolExecutor
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from src.topic_idea_audit import append_audit_events
from src.topic_idea_catalog import load_catalog, merge_ideas, save_catalog
from src.topic_idea_discovery import (
    _safe_candidate_url,
    build_query_batch,
    ideas_from_search_results,
)
from src.topic_idea_verification import idea_has_pricing_intent


SEEDS_PATH = Path("config/topic_idea_seeds.json")
CATALOG_PATH = Path("data/topic_ideas.json")
AUDIT_PATH = Path("data/topic_idea_audit.json")
STATE_PATH = Path("data/topic_idea_discovery_state.json")
QUERY_BATCH_SIZE = 8
RESULTS_PER_QUERY = 8
MAX_RESULTS_PER_PASS = 64
MAX_PARALLEL_SEARCH_WORKERS = 4


def _read_json(path, default):
    target = Path(path)
    if not target.exists():
        return default
    if target.is_symlink():
        raise ValueError(f"{target} must not be a symbolic link.")
    if target.stat().st_size > 100_000:
        raise ValueError(f"{target} exceeds the allowed size.")
    return json.loads(target.read_text(encoding="utf-8"))


def _atomic_json(path, value):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink():
        raise ValueError(f"{target} must not be a symbolic link.")
    encoded = (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    descriptor, temporary = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent)
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _matches_site_seed_domain(candidate_url, query):
    """Keep site-scoped search results on the vendor host named by the seed."""
    match = re.search(r"(?:^|\s)site:([^\s]+)", query, flags=re.IGNORECASE)
    if not match:
        return True
    site_target = match.group(1).strip().rstrip("/")
    expected_host, separator, expected_path = site_target.partition("/")
    expected_host = expected_host.casefold().rstrip(".")
    expected_path = ("/" + expected_path.strip("/")).casefold() if separator else ""
    if expected_host.startswith("www."):
        expected_host = expected_host[4:]
    actual_host = (urlparse(candidate_url).hostname or "").casefold().rstrip(".")
    if actual_host.startswith("www."):
        actual_host = actual_host[4:]
    host_matches = actual_host == expected_host or actual_host.endswith("." + expected_host)
    if not host_matches:
        return False
    if not expected_path:
        return True
    actual_path = (urlparse(candidate_url).path or "/").casefold().rstrip("/") or "/"
    return actual_path == expected_path or actual_path.startswith(expected_path + "/")


def _usable_result_url(result):
    """Prefer an absolute safe publisher URL; never accept search redirect tokens."""
    for candidate in (result.get("href"), result.get("url")):
        try:
            return _safe_candidate_url(candidate)
        except (TypeError, ValueError):
            continue
    return result.get("href") or result.get("url")


def run_discovery_batch(searcher, seeds=None, catalog_path=CATALOG_PATH,
                        audit_path=AUDIT_PATH, state_path=STATE_PATH,
                        discovered_at=None, searcher_factory=None):
    """Search one rotating batch, add inert ideas, and audit failures for retry after rotation."""
    seeds = seeds if seeds is not None else _read_json(SEEDS_PATH, {})
    state = _read_json(state_path, {"version": 1, "cursor": 0})
    if not isinstance(state, dict) or set(state) != {"version", "cursor"} or state["version"] != 1:
        raise ValueError("Discovery state file is invalid.")
    stamp = discovered_at or datetime.now(timezone.utc).isoformat()
    batch = build_query_batch(seeds, cursor=state["cursor"], batch_size=QUERY_BATCH_SIZE)
    all_ideas = []
    query_results = []
    failures = []
    attempted_queries = []
    successful_queries = 0
    candidate_conversion_rejections = 0
    pricing_intent_rejections = 0
    usable_result_count = 0
    search_result_samples = []
    curated_seed_url_fallbacks = 0
    curated_fallback_domains = set()
    curated_fallback_events = []
    site_domain_rejections = 0
    curated_seed_index = _curated_pricing_seed_index(seeds)

    prefetched_results = None
    if searcher_factory is not None:
        # Search is the only concurrent stage. Each task gets a fresh client;
        # executor.map preserves query order, while all catalogue/audit/cursor
        # mutations remain in this single writer thread.
        def search_with_isolated_client(item):
            try:
                isolated_searcher = searcher_factory()
                return isolated_searcher(item["query"])
            except Exception as error:
                # Preserve per-query failure handling in the single-writer loop.
                return error

        with ThreadPoolExecutor(max_workers=MAX_PARALLEL_SEARCH_WORKERS) as executor:
            prefetched_results = list(executor.map(search_with_isolated_client, batch["queries"]))

    for query_index, item in enumerate(batch["queries"]):
        remaining = MAX_RESULTS_PER_PASS - len(query_results)
        if remaining <= 0:
            break
        attempted_queries.append(item["query"])
        search_error = None
        try:
            raw_results = (
                prefetched_results[query_index]
                if prefetched_results is not None
                else searcher(item["query"])
            )
            if isinstance(raw_results, Exception):
                raise raw_results
            if not isinstance(raw_results, list):
                raise ValueError("Search provider returned a non-list result.")
        except Exception as error:
            raw_results = []
            search_error = str(error)[:240]

        normalized = []
        for result in raw_results[:min(RESULTS_PER_QUERY, remaining)]:
            if not isinstance(result, dict):
                continue
            normalized.append({
                "title": result.get("title"),
                "url": _usable_result_url(result),
                "snippet": result.get("body") or result.get("snippet", ""),
            })
        query_results.extend(normalized)
        usable = []
        for result in normalized:
            try:
                candidate_url = _safe_candidate_url(result.get("url"))
            except (TypeError, ValueError):
                continue
            if not _matches_site_seed_domain(candidate_url, item["query"]):
                site_domain_rejections += 1
                continue
            usable.append(result)
        # Third-party directories and review sites are not vendor evidence.
        # For a site-scoped seed, only keep results hosted by that vendor.
        normalized = usable

        conversion_category = item["category"]
        used_curated_fallback = False
        if usable:
            successful_queries += 1
            usable_result_count += len(usable)
        else:
            # Explicit curated pricing paths remain unverified leads if search
            # engines fail. The independent official-source verifier still
            # decides whether any lead can enter the article queue.
            fallback = _curated_seed_url_candidate(item["query"], curated_seed_index)
            if fallback and fallback["domain"] not in curated_fallback_domains:
                normalized = [{
                    "title": fallback["title"],
                    "url": fallback["url"],
                    "snippet": "",
                }]
                conversion_category = fallback["category"]
                used_curated_fallback = True
                curated_fallback_domains.add(fallback["domain"])
                curated_seed_url_fallbacks += 1
                curated_fallback_events.append({
                    "query": item["query"],
                    "url": fallback["url"],
                    "domain": fallback["domain"],
                })
            else:
                failures.append({
                    "query": item["query"],
                    "reason": (
                        "Search provider returned no usable absolute HTTPS publisher URLs."
                        + (f" Search error: {search_error}" if search_error else "")
                    ),
                })

        if normalized:
            converted = ideas_from_search_results(
                normalized, conversion_category, item["query"], stamp
            )
            candidate_conversion_rejections += len(normalized) - len(converted)
            eligible = [idea for idea in converted if idea_has_pricing_intent(idea)]
            pricing_intent_rejections += len(converted) - len(eligible)
            all_ideas.extend(eligible)
            for result in normalized if not used_curated_fallback else []:
                if len(search_result_samples) >= 5:
                    break
                search_result_samples.append({
                    "title": result.get("title"),
                    "url": result.get("url"),
                })

    # Advance past every query actually attempted. Failed prompts remain in the
    # audit trail and are retried after the rotation wraps; one persistently
    # empty query must not starve the rest of the catalogue.
    all_queries_failed = bool(attempted_queries) and successful_queries == 0
    no_usable_discovery_leads = all_queries_failed and curated_seed_url_fallbacks == 0
    next_cursor = (
        state["cursor"] + len(attempted_queries)
    ) % batch["total_queries"]

    all_ideas = all_ideas[:MAX_RESULTS_PER_PASS]
    current = load_catalog(catalog_path)
    updated, added = merge_ideas(current, all_ideas)
    save_catalog(updated, catalog_path)

    audit_events = []
    for idea_id in added:
        audit_events.append({
            "event_type": "idea_discovered",
            "idea_id": idea_id,
            "discovered_at": stamp,
            "source_status": "unverified_candidate",
        })
    for fallback in curated_fallback_events:
        audit_events.append({
            "event_type": "curated_seed_url_fallback",
            "query": fallback["query"],
            "url": fallback["url"],
            "domain": fallback["domain"],
            "checked_at": stamp,
            "source_status": "unverified_candidate",
        })
    for failure in failures:
        audit_events.append({
            "event_type": "discovery_query_failed",
            "query": failure["query"],
            "reason": failure["reason"],
            "checked_at": stamp,
        })
    if audit_events:
        append_audit_events(audit_events, audit_path)

    _atomic_json(state_path, {"version": 1, "cursor": next_cursor})
    return {
        "queries_attempted": len(attempted_queries),
        "queries_succeeded": successful_queries,
        "curated_seed_url_fallbacks": curated_seed_url_fallbacks,
        "all_queries_failed": all_queries_failed,
        "no_usable_discovery_leads": no_usable_discovery_leads,
        "search_results_seen": len(query_results),
        "search_results_usable": usable_result_count,
        "site_domain_rejections": site_domain_rejections,
        "ideas_proposed": len(all_ideas),
        "candidate_conversion_rejections": candidate_conversion_rejections,
        "pricing_intent_rejections": pricing_intent_rejections,
        "search_result_samples": search_result_samples,
        "ideas_added": len(added),
        "idea_ids_added": added,
        "query_failures": failures,
        "next_cursor": next_cursor,
        "catalogue_size": len(updated["ideas"]),
        "paid_model_calls": 0,
        "article_jobs_created": 0,
        "wordpress_actions": 0,
    }


def _curated_pricing_seed_index(seeds):
    """Index only explicit HTTPS pricing paths from the curated seed file."""
    index = {}
    if not isinstance(seeds, dict):
        return index
    for category in seeds.get("categories", []):
        if not isinstance(category, dict):
            continue
        category_id = category.get("id")
        for query in category.get("queries", []):
            if not isinstance(query, str):
                continue
            match = re.search(r"(?:^|\s)site:([^\s]+)", query, flags=re.IGNORECASE)
            if not match:
                continue
            target = match.group(1).strip().rstrip("/")
            host, separator, path = target.partition("/")
            if not separator or not re.search(
                r"(?:^|/)(?:pricing|prices?|plans?|rates?|billing)(?:/|$)",
                "/" + path, flags=re.IGNORECASE,
            ):
                continue
            url = "https://" + target
            try:
                _safe_candidate_url(url)
            except (TypeError, ValueError):
                continue
            hostname = host.casefold().removeprefix("www.")
            description = (query[:match.start()] + " " + query[match.end():]).strip()
            description = re.sub(r"\s+", " ", description)
            brand = hostname.split(".", 1)[0].replace("-", " ").title()
            title = description if brand.casefold() in description.casefold() else f"{brand} {description}"
            title = title[:300].strip()
            if title and category_id:
                index.setdefault(hostname, {
                    "domain": hostname, "url": url,
                    "title": title, "category": category_id,
                })
    return index


def _curated_seed_url_candidate(query, index):
    """Return one stable, explicitly curated pricing URL as an unverified lead."""
    if not isinstance(query, str):
        return None
    match = re.search(r"(?:^|\s)site:([^\s]+)", query, flags=re.IGNORECASE)
    if not match:
        return None
    hostname = match.group(1).split("/", 1)[0].casefold().removeprefix("www.")
    return index.get(hostname)


SEARCH_BACKENDS = ("brave", "duckduckgo", "startpage", "yahoo", "mojeek")


def _fallback_search_query(query):
    """Broaden a restrictive site:path query without treating results as trusted."""
    match = re.search(r"(?:^|\s)site:([^\s]+)", query, flags=re.IGNORECASE)
    if not match:
        return None
    site_target = match.group(1)
    hostname = site_target.split("/", 1)[0].strip()
    remainder = (query[:match.start()] + " " + query[match.end():]).strip()
    remainder = re.sub(r"\s+", " ", remainder)
    fallback = f"{hostname} {remainder}".strip()
    return fallback if fallback and fallback != query else None


def make_ddgs_searcher(client, backends=SEARCH_BACKENDS):
    """Try individual DDGS engines, then a bounded unscoped vendor-query fallback."""
    if not backends or any(
        not isinstance(backend, str) or not backend.strip() or "," in backend
        for backend in backends
    ):
        raise ValueError("Search backends must be non-empty individual engine names.")

    def search_with_backends(search_query, selected_backends):
        diagnostics = []
        for backend in selected_backends:
            try:
                results = client.text(
                    search_query, region="us-en", safesearch="moderate",
                    max_results=RESULTS_PER_QUERY, backend=backend,
                )
                usable = []
                for item in results if isinstance(results, list) else []:
                    if not isinstance(item, dict):
                        continue
                    try:
                        _safe_candidate_url(_usable_result_url(item))
                        usable.append(item)
                    except (TypeError, ValueError):
                        continue
                if usable:
                    return usable, diagnostics
                diagnostics.append(
                    f"{backend}: returned no usable absolute HTTPS publisher URLs"
                )
            except Exception as error:  # Search engines fail independently.
                detail = str(error).replace("\n", " ")[:120]
                diagnostics.append(
                    f"{backend}: {type(error).__name__}: {detail}"
                )
        return [], diagnostics

    def searcher(query):
        results, diagnostics = search_with_backends(query, backends)
        if results:
            return results

        fallback_query = _fallback_search_query(query)
        if fallback_query:
            # Limit the broader retry to two engines so worst-case discovery
            # remains bounded while giving site-restricted prompts another path.
            fallback_backends = backends[:2]
            fallback_results, fallback_diagnostics = search_with_backends(
                fallback_query, fallback_backends
            )
            if fallback_results:
                return fallback_results
            diagnostics.extend(
                f"fallback {fallback_query!r} — {detail}"
                for detail in fallback_diagnostics
            )

        raise RuntimeError(
            "All individual DDGS backends failed or returned no results: "
            + "; ".join(diagnostics)
        )

    return searcher

def main():
    from ddgs import DDGS

    # Five primary engines plus a two-engine unscoped fallback × eight queries
    # × an eight-second timeout remains bounded within the multi-pass workflow.
    result = run_discovery_batch(
        searcher=None,
        searcher_factory=lambda: make_ddgs_searcher(DDGS(timeout=8)),
    )
    print(json.dumps(result, indent=2))
    if result["no_usable_discovery_leads"]:
        raise SystemExit("No queries returned usable publisher URLs and no explicit curated pricing URLs were available; failures were recorded and the cursor advanced so other topics can be explored.")


if __name__ == "__main__":
    main()
