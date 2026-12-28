import json

import pytest

from src import topic_discovery
from src.job_runner import load_article_jobs


def test_discovery_generates_distinct_two_vendor_comparisons():
    base_jobs = load_article_jobs()
    candidates = topic_discovery.discover_comparison_jobs(base_jobs)

    assert len(candidates) == 6
    assert len({job["topic_id"] for job in candidates}) == 6
    assert all(len(job["additional_source_urls"]) == 1 for job in candidates)
    assert all(len(job["approved_domains"]) >= 2 for job in candidates)
    assert all(" vs " in job["title"] for job in candidates)
    assert all("Use each vendor's official pricing page as primary evidence only for that vendor's own facts" in job["research_prompt"] for job in candidates)
    assert all("Do not treat either vendor's page as independent publisher corroboration" in job["research_prompt"] for job in candidates)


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


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
def test_discovery_rejects_nonstandard_json_constants_in_pair_config(
    tmp_path, constant
):
    pair_file = tmp_path / "pairs.json"
    pair_file.write_text(
        '[{"left_topic_id":"hubspot-pricing","right_topic_id":"salesforce-sales-pricing","extra":'
        + constant + "}]",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="configuration is invalid"):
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
        json.dumps([
            {"left_topic_id": "hubspot-pricing", "right_topic_id": "hubspot-pricing"}
        ]),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="two different vendors"):
        topic_discovery.discover_comparison_jobs(
            load_article_jobs(),
            pairs_path=pair_file,
        )


def test_discovery_skips_pair_with_too_many_approved_domains():
    jobs = load_article_jobs()
    left = {**jobs[0], "approved_domains": [f"left{i}.example" for i in range(6)]}
    right = {**jobs[1], "approved_domains": [f"right{i}.example" for i in range(6)]}
    candidates = topic_discovery.discover_comparison_jobs([left, right])
    assert candidates == []


def test_discovery_skips_malformed_vendor_domain_lists_without_aborting():
    jobs = load_article_jobs()
    left = {**jobs[0], "approved_domains": "vendor.example"}
    right = {**jobs[1], "approved_domains": ["other.example"]}
    assert topic_discovery.discover_comparison_jobs([left, right]) == []


def test_discovery_skips_non_text_vendor_keywords_without_aborting():
    jobs = load_article_jobs()
    left = {**jobs[0], "primary_keyword": ["not", "text"]}
    assert topic_discovery.discover_comparison_jobs([left, jobs[1]]) == []
