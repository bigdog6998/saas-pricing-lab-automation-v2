"""Discover distinct comparison topics from the approved vendor catalog.

This is a deterministic seed-catalog discovery layer, not a keyword-volume tool.
It proposes a small number of high-intent comparisons and leaves final article
approval to the existing research and editorial gates.
"""
import difflib
import json
import re
from pathlib import Path

from .official_sources import normalize_approved_domains, validate_source_url


DEFAULT_COMPARISON_PAIRS_PATH = (
    Path(__file__).resolve().parent.parent / "config" / "comparison_pairs.json"
)
MAX_PAIR_CONFIG_BYTES = 20_000


def _reject_json_constant(value):
    raise ValueError(f"Invalid JSON constant: {value}")


def _normalized_title(value):
    return " ".join(re.findall(r"[a-z0-9]+", value.lower()))


def _load_pairs(path):
    try:
        with Path(path).open("rb") as handle:
            raw = handle.read(MAX_PAIR_CONFIG_BYTES + 1)
    except OSError as error:
        raise ValueError("Comparison discovery configuration is unavailable.") from error
    if len(raw) > MAX_PAIR_CONFIG_BYTES:
        raise ValueError("Comparison discovery configuration exceeds its size limit.")
    try:
        pairs = json.loads(
            raw.decode("utf-8"),
            parse_constant=_reject_json_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError) as error:
        raise ValueError("Comparison discovery configuration is invalid.") from error
    if not isinstance(pairs, list) or len(pairs) > 50:
        raise ValueError("Comparison discovery configuration is invalid.")
    return pairs


def discover_comparison_jobs(base_jobs, pairs_path=DEFAULT_COMPARISON_PAIRS_PATH):
    """Generate deduplicated, two-vendor pricing comparison jobs."""
    if not isinstance(base_jobs, list):
        raise ValueError("The approved vendor catalog must be a list.")
    catalog = {}
    for job in base_jobs:
        if isinstance(job, dict) and isinstance(job.get("topic_id"), str):
            catalog[job["topic_id"]] = job

    pairs = _load_pairs(pairs_path)
    candidates = []
    seen_pairs = set()
    existing_ids = set(catalog)
    existing_titles = [
        _normalized_title(job.get("title", ""))
        for job in base_jobs
        if isinstance(job, dict) and isinstance(job.get("title"), str)
    ]

    for pair in pairs:
        if (
            not isinstance(pair, dict)
            or set(pair) != {"left_topic_id", "right_topic_id"}
            or not all(isinstance(pair.get(key), str) for key in pair)
        ):
            raise ValueError("A comparison pair has an invalid format.")

        left_id = pair["left_topic_id"]
        right_id = pair["right_topic_id"]
        if left_id == right_id:
            raise ValueError("A comparison pair must contain two different vendors.")
        pair_key = tuple(sorted((left_id, right_id)))
        if pair_key in seen_pairs:
            raise ValueError("Comparison discovery contains a duplicate pair.")
        seen_pairs.add(pair_key)

        left = catalog.get(left_id)
        right = catalog.get(right_id)
        if left is None or right is None:
            continue

        left_keyword = left.get("primary_keyword", "")
        right_keyword = right.get("primary_keyword", "")
        if not isinstance(left_keyword, str) or not isinstance(right_keyword, str):
            continue
        left_vendor = re.sub(r"\s+pricing$", "", left_keyword, flags=re.I).strip()
        right_vendor = re.sub(r"\s+pricing$", "", right_keyword, flags=re.I).strip()
        if not left_vendor or not right_vendor:
            continue

        title = f"{left_vendor} vs {right_vendor}: Pricing and Plan Comparison"
        normalized_title = _normalized_title(title)
        if any(
            difflib.SequenceMatcher(None, normalized_title, existing).ratio() >= 0.86
            for existing in existing_titles
        ):
            continue

        topic_id = re.sub(
            r"[^a-z0-9]+",
            "-",
            f"{left_id}-vs-{right_id}-pricing",
        ).strip("-")
        if len(topic_id) > 100:
            topic_id = topic_id[:100].rstrip("-")
        if topic_id in existing_ids:
            continue

        source_url = left.get("source_url")
        additional_source_url = right.get("source_url")
        left_domains = left.get("approved_domains")
        right_domains = right.get("approved_domains")
        if (
            not isinstance(left_domains, (list, tuple))
            or not isinstance(right_domains, (list, tuple))
            or any(not isinstance(domain, str) for domain in left_domains)
            or any(not isinstance(domain, str) for domain in right_domains)
        ):
            continue
        domains = sorted(set([*left_domains, *right_domains]))
        # A generated pair must fit the same bounded allowlist as a manually
        # configured job. Skip oversized pairs rather than letting one bad
        # catalog combination abort the entire scheduled queue.
        if len(domains) > 10:
            continue
        try:
            approved = normalize_approved_domains(domains)
            validate_source_url(source_url, approved)
            validate_source_url(additional_source_url, approved)
        except (TypeError, ValueError):
            continue

        prompt = (
            f"Create a careful US buyer comparison of {left_vendor} and {right_vendor}. "
            "Use each vendor's official pricing page as primary evidence only for that vendor's own facts. "
            "Do not treat either vendor's page as independent publisher corroboration for the other vendor's claims. "
            "Compare only like-for-like facts: plan names, public USD prices, billing period, "
            "per-seat basis, minimums, usage allowances, feature limits, AI credits or metered "
            "charges, onboarding fees, add-ons, discounts, and contract conditions. "
            "Show when the products or plan units are not directly comparable. "
            "Never calculate an annualized total unless the source provides the billing term. "
            "Do not assume either vendor is cheaper or better. Cite each fact to the correct "
            "vendor source, preserve disagreements, and explicitly mark information not "
            "published by either vendor. Include a date checked for each source and a practical "
            "buyer checklist based on the reader's team size and actual feature needs."
        )

        candidate = {
            "topic_id": topic_id,
            "title": title,
            "research_prompt": prompt,
            "source_url": source_url,
            "additional_source_urls": [additional_source_url],
            "approved_domains": domains,
            "primary_keyword": f"{left_vendor} vs {right_vendor} pricing",
            "word_target": 800,
        }
        candidates.append(candidate)
        existing_ids.add(topic_id)
        existing_titles.append(normalized_title)

    return candidates
