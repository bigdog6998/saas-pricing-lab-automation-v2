"""Run one bounded, keyless web-discovery pass and persist inert ideas only."""
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from src.topic_idea_audit import append_audit_event
from src.topic_idea_catalog import load_catalog, merge_ideas, save_catalog
from src.topic_idea_discovery import build_query_batch, ideas_from_search_results


SEEDS_PATH = Path("config/topic_idea_seeds.json")
CATALOG_PATH = Path("data/topic_ideas.json")
AUDIT_PATH = Path("data/topic_idea_audit.json")
STATE_PATH = Path("data/topic_idea_discovery_state.json")
QUERY_BATCH_SIZE = 8
RESULTS_PER_QUERY = 5
MAX_RESULTS_PER_PASS = 30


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


def run_discovery_batch(searcher, seeds=None, catalog_path=CATALOG_PATH,
                        audit_path=AUDIT_PATH, state_path=STATE_PATH,
                        discovered_at=None):
    """Search one rotating batch, add inert ideas, and persist the cursor."""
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
            successful_queries += 1
            normalized = []
            for result in raw_results[:min(RESULTS_PER_QUERY, remaining)]:
                if not isinstance(result, dict):
                    continue
                normalized.append({
                    "title": result.get("title"),
                    "url": result.get("href") or result.get("url"),
                    "snippet": result.get("body") or result.get("snippet", ""),
                })
            query_results.extend(normalized)
            converted = ideas_from_search_results(
                normalized, item["category"], item["query"], stamp
            )
            candidate_conversion_rejections += len(normalized) - len(converted)
            all_ideas.extend(converted)
            for result in normalized:
                if len(search_result_samples) >= 5:
                    break
                search_result_samples.append({
                    "title": result.get("title"),
                    "url": result.get("url"),
                })
        except Exception as error:
            failures.append({"query": item["query"], "reason": str(error)[:240]})

    # Advance only for queries actually attempted. If the result cap stopped
    # the batch early, the unattempted queries remain first in the next pass.
    all_queries_failed = bool(attempted_queries) and successful_queries == 0
    next_cursor = (
        state["cursor"] if all_queries_failed
        else (state["cursor"] + len(attempted_queries)) % batch["total_queries"]
    )

    # Enforce one overall bounded candidate batch before merging.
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
        "ideas_proposed": len(all_ideas),
        "candidate_conversion_rejections": candidate_conversion_rejections,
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


def main():
    from ddgs import DDGS

    client = DDGS(timeout=15)

    def searcher(query):
        return client.text(
            query, region="us-en", safesearch="moderate",
            max_results=RESULTS_PER_QUERY,
            backend="google,bing,brave,duckduckgo,mojeek,startpage,yahoo",
        )

    result = run_discovery_batch(searcher)
    print(json.dumps(result, indent=2))
    if result["all_queries_failed"]:
        raise SystemExit("All search queries failed; cursor was preserved for a safe retry.")


if __name__ == "__main__":
    main()
