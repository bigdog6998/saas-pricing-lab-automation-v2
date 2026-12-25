"""Provider-neutral, no-network adapter for rolling topic discovery.

This module plans bounded query batches and turns external search-result
metadata into inert catalogue candidates. It never performs searches, fetches
pages, calls a model, validates official-source status, or creates article jobs.
"""
import hashlib
import re
from urllib.parse import urlsplit

from .topic_idea_catalog import validate_idea


MAX_QUERY_BATCH = 30
MAX_SEARCH_RESULTS = 30
BLOCKED_RESULT_HOSTS = {
    "google.com", "bing.com", "search.yahoo.com", "facebook.com",
    "instagram.com", "tiktok.com", "x.com", "twitter.com", "youtube.com",
    "youtu.be", "pinterest.com",
}


def _flatten_queries(seed_config):
    if not isinstance(seed_config, dict) or seed_config.get("version") != 1:
        raise ValueError("Discovery seed configuration is invalid.")
    categories = seed_config.get("categories")
    if not isinstance(categories, list) or not categories:
        raise ValueError("Discovery categories must be a non-empty list.")

    flattened = []
    seen_categories = set()
    for category in categories:
        if not isinstance(category, dict):
            raise ValueError("Discovery category must be an object.")
        category_id = category.get("id")
        queries = category.get("queries")
        if (
            not isinstance(category_id, str)
            or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", category_id)
            or category_id in seen_categories
            or not isinstance(queries, list)
            or not queries
        ):
            raise ValueError("Discovery category has an invalid ID or query list.")
        seen_categories.add(category_id)
        for query in queries:
            if (
                not isinstance(query, str)
                or not query.strip()
                or len(query) > 300
                or any(ord(char) < 32 for char in query)
            ):
                raise ValueError("Discovery query is invalid.")
            flattened.append({"category": category_id, "query": query.strip()})
    return flattened


def build_query_batch(seed_config, cursor=0, batch_size=8):
    """Return a bounded rotating query batch and the cursor for the next pass.

    The caller must persist next_cursor alongside its catalogue state. A full
    cycle is finite by design; new seed queries can extend the cycle later.
    """
    queries = _flatten_queries(seed_config)
    if (
        not isinstance(cursor, int)
        or isinstance(cursor, bool)
        or cursor < 0
        or not isinstance(batch_size, int)
        or isinstance(batch_size, bool)
        or not 1 <= batch_size <= min(MAX_QUERY_BATCH, len(queries))
    ):
        raise ValueError("Discovery cursor or batch size is outside its limits.")

    start = cursor % len(queries)
    batch = [queries[(start + offset) % len(queries)] for offset in range(batch_size)]
    return {
        "queries": batch,
        "next_cursor": (start + batch_size) % len(queries),
        "total_queries": len(queries),
    }


def _safe_candidate_url(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 2048:
        raise ValueError("Search result URL is invalid.")
    parsed = urlsplit(value.strip())
    if (
        parsed.scheme.lower() != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port not in (None, 443)
        or any(ord(char) < 32 or char.isspace() for char in value)
        or chr(92) in value
    ):
        raise ValueError("Search result URL must be a safe HTTPS URL.")
    hostname = parsed.hostname.lower().rstrip(".")
    if hostname.startswith("www."):
        hostname = hostname[4:]
    if hostname in BLOCKED_RESULT_HOSTS or any(
        hostname.endswith("." + blocked) for blocked in BLOCKED_RESULT_HOSTS
    ):
        raise ValueError("Search result is not a publisher page.")
    if parsed.path.lower().endswith((
        ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx"
    )):
        raise ValueError("Direct document downloads are not candidate pages.")
    return value.strip()


def ideas_from_search_results(results, category, query, discovered_at):
    """Convert untrusted search metadata into inert, source-pending ideas."""
    if (
        not isinstance(results, list)
        or len(results) > MAX_SEARCH_RESULTS
        or not isinstance(category, str)
        or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", category)
        or not isinstance(query, str)
        or not query.strip()
        or len(query) > 300
        or not isinstance(discovered_at, str)
        or not discovered_at.strip()
        or len(discovered_at) > 80
    ):
        raise ValueError("Search result batch metadata is invalid.")

    ideas = []
    for result in results:
        if not isinstance(result, dict):
            continue
        title = result.get("title")
        url = result.get("url")
        if (
            not isinstance(title, str)
            or not title.strip()
            or len(title.strip()) > 300
            or any(ord(char) < 32 for char in title)
        ):
            continue
        try:
            candidate_url = _safe_candidate_url(url)
        except (TypeError, ValueError):
            continue

        normalized_title = " ".join(re.findall(r"[a-z0-9]+", title.casefold()))
        if not normalized_title:
            continue
        digest = hashlib.sha256(
            (normalized_title + "|" + candidate_url).encode("utf-8")
        ).hexdigest()[:12]
        slug = re.sub(r"[^a-z0-9]+", "-", normalized_title).strip("-")[:70]
        keyword = " ".join(normalized_title.split()[:12])[:120]
        idea = {
            "idea_id": f"{slug or 'saas-topic'}-{digest}",
            "title": title.strip(),
            "primary_keyword": keyword,
            "category": category,
            "discovered_at": discovered_at.strip(),
            "status": "proposed",
            "candidate_source_urls": [candidate_url],
            "official_source_urls": [],
            "status_reason": (
                "Unverified public-search lead. Official ownership and relevance "
                "must be checked before promotion."
            ),
        }
        try:
            ideas.append(validate_idea(idea))
        except (TypeError, ValueError):
            continue
    return ideas
