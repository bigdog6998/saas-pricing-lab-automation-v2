"""Provider-neutral, no-network adapter for rolling topic discovery.

This module plans bounded query batches and turns external search-result
metadata into inert catalogue candidates. It never performs searches, fetches
pages, calls a model, validates official-source status, or creates article jobs.
"""
import hashlib
import re
from urllib.parse import urlsplit

from .approved_sources import (
    KNOWN_VENDOR_PUBLISHER_DOMAINS,
    source_domain,
    vendor_brand_terms,
)
from .topic_idea_catalog import validate_idea


MAX_QUERY_BATCH = 30
MAX_SEARCH_RESULTS = 30
MAX_EXPANDED_QUERY_COUNT = 1500
NON_AUTHORITATIVE_HOST_LABELS = {
    "community", "forum", "forums", "jobs", "careers", "apply", "marketplace",
}
NON_AUTHORITATIVE_PATH_SEGMENTS = {
    "answers", "community", "forum", "forums", "questions", "discussions",
    "q-and-a", "q&a", "marketplace", "made-in-webflow", "tools", "showcase",
    "templates", "jobs", "careers", "apply",
}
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

    base_queries = []
    site_seeds = []
    seen_categories = set()
    seen_queries = set()
    templates = seed_config.get("query_templates", [])
    if not isinstance(templates, list) or len(templates) > 12:
        raise ValueError("Discovery query templates are invalid.")
    for template in templates:
        if (
            not isinstance(template, str)
            or template.count("{site_query}") != 1
            or template.count("{") != 1
            or template.count("}") != 1
            or len(template) > 240
            or any(ord(char) < 32 for char in template)
        ):
            raise ValueError("Discovery query template is invalid.")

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
            normalized_query = query.strip()
            if normalized_query.casefold() not in seen_queries:
                base_queries.append({"category": category_id, "query": normalized_query})
                seen_queries.add(normalized_query.casefold())
                if len(base_queries) > MAX_EXPANDED_QUERY_COUNT:
                    raise ValueError("Expanded discovery query pool exceeds its hard limit.")

            match = re.search(
                r"(?:^|\s)site:([^\s]+)", normalized_query, flags=re.IGNORECASE
            )
            if match:
                site_query = "site:" + match.group(1).split("/", 1)[0]
                site_seeds.append((category_id, site_query))

    # Keep one pass of the original curated prompts, then interleave each
    # buyer-intent template across vendors. This prevents an eight-query batch
    # from spending its entire search budget on one vendor's eight variants.
    expanded_queries = []
    for template in templates:
        for category_id, site_query in site_seeds:
            generated = template.replace("{site_query}", site_query).strip()
            key = generated.casefold()
            if len(generated) > 300:
                raise ValueError("Generated discovery query exceeds the allowed size.")
            if key not in seen_queries:
                expanded_queries.append({"category": category_id, "query": generated})
                seen_queries.add(key)
            if len(base_queries) + len(expanded_queries) > MAX_EXPANDED_QUERY_COUNT:
                raise ValueError("Expanded discovery query pool exceeds its hard limit.")

    flattened = base_queries + expanded_queries
    if not flattened:
        raise ValueError("Discovery query pool is empty.")
    return flattened

def build_query_batch(seed_config, cursor=0, batch_size=8):
    """Return a bounded rotating batch from the expanded, site-scoped query pool.

    Curated seed queries and their buyer-intent variants form a large rotating
    pool. The caller persists next_cursor; adding new seeds/templates expands
    the pool without turning search leads into verified ideas.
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


def _is_non_authoritative_candidate_url(candidate_url):
    """Reject community, forum, marketplace, and user-generated pages at discovery."""
    parsed = urlsplit(candidate_url)
    host_labels = (parsed.hostname or "").casefold().split(".")
    path_segments = {
        segment.casefold() for segment in parsed.path.split("/") if segment
    }
    return bool(
        (host_labels and host_labels[0] in NON_AUTHORITATIVE_HOST_LABELS)
        or path_segments & NON_AUTHORITATIVE_PATH_SEGMENTS
    )


def _query_vendor_alias(query, candidate_url):
    """Recover the curated vendor identity from a site-scoped search prompt."""
    match = re.search(r"(?:^|\s)site:([^\s]+)", query, flags=re.IGNORECASE)
    if not match:
        return ""
    target = match.group(1).split("/", 1)[0]
    try:
        root = source_domain("https://" + target)
        candidate_root = source_domain(candidate_url)
    except ValueError:
        return ""
    # A curated site: vendor alias may only be attached to results from that
    # vendor's own domain. Search batches can contain unrelated result pages.
    if candidate_root != root:
        return ""
    aliases = vendor_brand_terms(root)
    query_without_site = query[:match.start()] + " " + query[match.end():]
    query_text = " ".join(re.findall(r"[a-z0-9]+", query_without_site.casefold()))
    matched = sorted(
        (term for term in aliases if term and re.search(
            rf"(?<![a-z0-9]){re.escape(term.casefold())}(?![a-z0-9])", query_text
        )),
        key=len,
        reverse=True,
    )
    if matched:
        return matched[0]
    if root in KNOWN_VENDOR_PUBLISHER_DOMAINS:
        return root.split(".", 1)[0].replace("-", " ")
    return ""


def _is_job_board_result(title, candidate_url):
    parsed = urlsplit(candidate_url)
    host = (parsed.hostname or "").casefold()
    path = (parsed.path or "").casefold()
    if host.startswith(("jobs.", "job-boards.", "apply.", "careers.")):
        return True
    if re.search(r"/(?:jobs?|careers?|apply|postings?)(?:/|$)", path):
        return True
    title_text = " ".join(re.findall(r"[a-z0-9]+", title.casefold()))
    return bool(re.search(
        r"\b(job application|job posting|job opening|job description|"
        r"apply now|careers at|career opportunities|open positions|"
        r"now hiring|join our team|job board)\b",
        title_text,
    ))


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
        # More than two title/brand separators commonly indicates that a
        # search backend concatenated several unrelated result titles.
        if title.count(" | ") > 2:
            continue
        try:
            candidate_url = _safe_candidate_url(url)
        except (TypeError, ValueError):
            continue

        if _is_job_board_result(title, candidate_url):
            continue
        if _is_non_authoritative_candidate_url(candidate_url):
            continue
        vendor_alias = _query_vendor_alias(query, candidate_url)
        if vendor_alias and not re.search(
            rf"(?<![a-z0-9]){re.escape(vendor_alias.casefold())}(?![a-z0-9])",
            title.casefold(),
        ):
            title = f"{title.strip()} | {vendor_alias.title()}"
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
