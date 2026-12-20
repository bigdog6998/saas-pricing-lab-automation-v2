import json

import pytest

from src import topic_discovery
from src.job_runner import load_article_jobs
from src.pipeline_contract import DEFAULT_WORD_TARGET


def test_discovery_generates_distinct_two_vendor_comparisons():
    base_jobs = load_article_jobs()
    candidates = topic_discovery.discover_comparison_jobs(base_jobs)

    assert len(candidates) == 6
    assert len({job["topic_id"] for job in candidates}) == 6
    assert all(len(job["additional_source_urls"]) == 1 for job in candidates)
    assert all(len(job["approved_domains"]) == 2 for job in candidates)
    assert all(" vs " in job["title"] for job in candidates)
    assert all(job["word_target"] == DEFAULT_WORD_TARGET for job in candidates)
    assert all(len(job["vendor_domains"]) == 2 for job in candidates)
    assert all("both supplied official vendor pricing pages" in job["research_prompt"] for job in candidates)


def test_discovery_skips_pairs_when_vendor_is_not_in_catalog():
    candidates = topic_discovery.discover_comparison_jobs(
        [load_article_jobs()[0]]
    )
    assert candidates == []


def test_discovery_rejects_duplicate_pairs(tmp_path):
    pair_file = tmp_path / "pairs.json"
    pair_file.write_text(
        json.dumps([
            {"left_topic_id": "hubspot-pricing", "right_topic_id": "salesforce-sales-pricing"},
            {"left_topic_id": "salesforce-sales-pricing", "right_topic_id": "hubspot-pricing"},
        ]),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicate pair"):
        topic_discovery.discover_comparison_jobs(
            load_article_jobs(),
            pairs_path=pair_file,
        )


def test_discovery_rejects_invalid_pair_config(tmp_path):
    pair_file = tmp_path / "pairs.json"
    pair_file.write_text(json.dumps([{"left_topic_id": "../unsafe"}]))
    with pytest.raises(ValueError, match="invalid format"):
        topic_discovery.discover_comparison_jobs(
            load_article_jobs(),
            pairs_path=pair_file,
        )


def test_discovery_does_not_repeat_a_pair_candidate():
    base_jobs = load_article_jobs()
    first = topic_discovery.discover_comparison_jobs(base_jobs)
    second = topic_discovery.discover_comparison_jobs(base_jobs + first)
    assert second == []



def test_discovery_rejects_self_comparison_pair(tmp_path):
    pair_file = tmp_path / "pairs.json"
    pair_file.write_text(
        json.dumps([{
            "left_topic_id": "hubspot-pricing",
            "right_topic_id": "hubspot-pricing",
        }]),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="two distinct vendor topics"):
        topic_discovery.discover_comparison_jobs(
            load_article_jobs(),
            pairs_path=pair_file,
        )
