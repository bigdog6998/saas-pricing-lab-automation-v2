"""Run one bounded, keyless web-discovery pass and persist inert ideas only."""
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from src.topic_idea_audit import append_audit_event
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
                        discovered_at=None):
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

    for item in batch["queries"]:
        remaining = MAX_RESULTS_PER_PASS - len(query_results)
        if remaining <= 0:
            break
        attempted_queries.append(item["query"])
        try:
            raw_results = searcher(item["query"])
            if not isinstance(raw_results, list):
                raise ValueError("Search provider returned a non-list result.")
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
                    _safe_candidate_url(result.get("url"))
                    usable.append(result)
                except (TypeError, ValueError):
                    continue

            if not usable:
                failures.append({
                    "query": item["query"],
                    "reason": "Search provider returned no usable absolute HTTPS publisher URLs.",
                })
            else:
                successful_queries += 1
                usable_result_count += len(usable)

            converted = ideas_from_search_results(
                normalized, item["category"], item["query"], stamp
            )
            candidate_conversion_rejections += len(normalized) - len(converted)
            eligible = [idea for idea in converted if idea_has_pricing_intent(idea)]
            pricing_intent_rejections += len(converted) - len(eligible)
            all_ideas.extend(eligible)
            for result in normalized:
                if len(search_result_samples) >= 5:
                    break
                search_result_samples.append({
                    "title": result.get("title"),
                    "url": result.get("url"),
                })
        except Exception as error:
            failures.append({"query": item["query"], "reason": str(error)[:240]})

    # Advance past every query actually attempted. Failed prompts remain in the
    # audit trail and are retried after the rotation wraps; one persistently
    # empty query must not starve the rest of the catalogue.
    all_queries_failed = bool(attempted_queries) and successful_queries == 0
    next_cursor = (
        state["cursor"] + len(attempted_queries)
    ) % batch["total_queries"]

    all_ideas = all_ideas[:MAX_RESULTS_PER_PASS]
    current = load_catalog(catalog_path)
    updated, added = merge_ideas(current, all_ideas)
    save_catalog(updated, catalog_path)

    for idea_id in added:
        append_audit_event({
            "event_type": "idea_discovered",
            "idea_id": idea_id,
            "discovered_at": stamp,
            "source_status": "unverified_candidate",
        }, audit_path)
    for failure in failures:
        append_audit_event({
            "event_type": "discovery_query_failed",
            "query": failure["query"],
            "reason": failure["reason"],
            "checked_at": stamp,
        }, audit_path)

    _atomic_json(state_path, {"version": 1, "cursor": next_cursor})
    return {
        "queries_attempted": len(attempted_queries),
        "queries_succeeded": successful_queries,
        "all_queries_failed": all_queries_failed,
        "search_results_seen": len(query_results),
        "search_results_usable": usable_result_count,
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
    client = DDGS(timeout=8)
    result = run_discovery_batch(make_ddgs_searcher(client))
    print(json.dumps(result, indent=2))
    if result["all_queries_failed"]:
        raise SystemExit("No queries returned usable publisher URLs; failures were recorded and the cursor advanced so other topics can be explored.")


if __name__ == "__main__":
    main()
