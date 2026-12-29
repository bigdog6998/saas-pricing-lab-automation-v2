import json
from pathlib import Path

import pytest

from src.topic_idea_discovery import (
    build_query_batch,
    ideas_from_search_results,
)


SEEDS = {
    "version": 1,
    "categories": [
        {"id": "crm-sales", "queries": ["CRM pricing by seat", "sales engagement pricing"]},
        {"id": "analytics-data", "queries": ["analytics pricing by events"]},
    ],
}


def test_query_batch_rotates_and_wraps_without_repeating_inside_batch():
    first = build_query_batch(SEEDS, cursor=0, batch_size=2)
    second = build_query_batch(SEEDS, cursor=first["next_cursor"], batch_size=2)

    assert [item["query"] for item in first["queries"]] == [
        "CRM pricing by seat", "sales engagement pricing"
    ]
    assert [item["query"] for item in second["queries"]] == [
        "analytics pricing by events", "CRM pricing by seat"
    ]
    assert first["next_cursor"] == 2
    assert second["next_cursor"] == 1


def test_query_batch_rejects_invalid_cursor_and_batch_size():
    with pytest.raises(ValueError):
        build_query_batch(SEEDS, cursor=-1, batch_size=1)
    with pytest.raises(ValueError):
        build_query_batch(SEEDS, cursor=0, batch_size=4)


def test_query_batch_rejects_malformed_seed_configuration():
    with pytest.raises(ValueError):
        build_query_batch({"version": 1, "categories": []})


def test_search_results_become_inert_unverified_ideas():
    ideas = ideas_from_search_results(
        [
            {
                "title": "Acme Analytics Pricing and Usage Limits",
                "url": "https://acme.example/pricing",
                "snippet": "Untrusted search snippet must not become evidence.",
            }
        ],
        category="analytics-data",
        query="analytics pricing by events",
        discovered_at="2026-12-25T12:00:00Z",
    )

    assert len(ideas) == 1
    assert ideas[0]["status"] == "proposed"
    assert ideas[0]["official_source_urls"] == []
    assert ideas[0]["candidate_source_urls"] == ["https://acme.example/pricing"]
    assert "Unverified" in ideas[0]["status_reason"]


def test_search_result_candidates_have_stable_ids():
    result = [{"title": "Acme Analytics Pricing", "url": "https://acme.example/pricing"}]
    first = ideas_from_search_results(
        result, "analytics-data", "analytics pricing", "2026-12-25"
    )
    second = ideas_from_search_results(
        result, "analytics-data", "analytics pricing", "2026-12-26"
    )
    assert first[0]["idea_id"] == second[0]["idea_id"]


def test_search_result_candidates_reject_unsafe_or_nonpublisher_urls():
    ideas = ideas_from_search_results(
        [
            {"title": "Search result", "url": "https://www.google.com/search?q=pricing"},
            {"title": "Local result", "url": "https://localhost/admin"},
            {"title": "Document result", "url": "https://vendor.example/pricing.pdf"},
            {"title": "Unsafe scheme", "url": "http://vendor.example/pricing"},
            {"title": "Good result", "url": "https://vendor.example/pricing"},
        ],
        "vendor-pricing",
        "vendor pricing",
        "2026-12-25",
    )
    assert [idea["title"] for idea in ideas] == ["Good result"]


def test_search_result_candidates_ignore_malformed_results():
    ideas = ideas_from_search_results(
        [
            None,
            {"title": "", "url": "https://vendor.example/pricing"},
            {"title": "No URL"},
            {"title": "Good result", "url": "https://vendor.example/pricing"},
        ],
        "vendor-pricing",
        "vendor pricing",
        "2026-12-25",
    )
    assert len(ideas) == 1
    assert ideas[0]["title"] == "Good result"


def test_search_result_batch_is_bounded():
    with pytest.raises(ValueError):
        ideas_from_search_results(
            [{}] * 31, "vendor-pricing", "vendor pricing", "2026-12-25"
        )

def test_configured_discovery_cycle_has_208_vendor_focused_prompts_and_bounded_expansion():
    seeds = json.loads(
        Path("config/topic_idea_seeds.json").read_text(encoding="utf-8")
    )
    batch = build_query_batch(seeds, cursor=0, batch_size=8)
    assert len(seeds["categories"]) == 26
    assert sum(len(category["queries"]) for category in seeds["categories"]) == 208
    assert 1000 <= batch["total_queries"] <= 1500
    assert len(seeds["query_templates"]) == 8
    assert all("-jobs -careers -apply" in template for template in seeds["query_templates"])
    category_ids = {category["id"] for category in seeds["categories"]}
    assert {"hr-payroll-recruiting", "sales-enablement", "legal-contracts", "design-content", "data-integration", "cloud-infrastructure", "finance-operations", "customer-success", "learning-management", "api-developer-platforms", "support-tools", "security-devops"} <= category_ids
    assert all(len(category["queries"]) == 8 for category in seeds["categories"])
    expanded = build_query_batch(seeds, cursor=0, batch_size=30)
    assert len({item["query"] for item in expanded["queries"]}) == 30


def test_query_templates_expand_site_scoped_seeds_without_promoting_evidence():
    seeds = {
        "version": 1,
        "categories": [
            {"id": "crm-sales", "queries": ["site:vendor.example/pricing CRM pricing plans"]},
        ],
        "query_templates": [
            "{site_query} annual vs monthly billing commitments",
            "{site_query} add-on fees and usage limits",
        ],
    }

    batch = build_query_batch(seeds, cursor=0, batch_size=3)
    queries = [item["query"] for item in batch["queries"]]

    assert queries[0] == "site:vendor.example/pricing CRM pricing plans"
    assert "site:vendor.example annual vs monthly billing commitments" in queries
    assert "site:vendor.example add-on fees and usage limits" in queries
    assert len(set(queries)) == 3
    assert all(item["category"] == "crm-sales" for item in batch["queries"])


def test_query_templates_reject_missing_or_unsupported_placeholders():
    seeds = {
        "version": 1,
        "categories": [{"id": "crm-sales", "queries": ["CRM pricing"]}],
        "query_templates": ["pricing for {vendor}"],
    }
    with pytest.raises(ValueError):
        build_query_batch(seeds, cursor=0, batch_size=1)


def test_discovery_excludes_job_board_noise_but_keeps_official_pricing_pages():
    results = [
        {"title": "Job Application for Software Engineer", "url": "https://job-boards.greenhouse.io/acme/jobs/123"},
        {"title": "Senior Consultant", "url": "https://jobs.lever.co/acme/123"},
        {"title": "Apply Now", "url": "https://apply.workable.com/acme/j/123"},
        {"title": "Job Application for Analyst", "url": "https://www.example.com/careers/analyst"},
        {"title": "Job Application for Account Manager", "url": "https://www.example.com/about/team"},
        {"title": "Join Our Team - Open Positions", "url": "https://www.example.com/company"},
        {"title": "Workable Pricing | Recruiting Software Plans", "url": "https://www.workable.com/pricing"},
        {"title": "BambooHR Pricing Plans", "url": "https://www.bamboohr.com/pricing"},
    ]

    ideas = ideas_from_search_results(
        results,
        category="hr-payroll-recruiting",
        query="site:workable.com pricing tiers -jobs -careers -apply",
        discovered_at="2026-12-26T00:00:00Z",
    )

    assert [idea["title"] for idea in ideas] == [
        "Workable Pricing | Recruiting Software Plans",
        "BambooHR Pricing Plans",
    ]



def test_template_queries_are_interleaved_across_vendors():
    seeds = {
        "version": 1,
        "categories": [
            {
                "id": "cloud",
                "queries": [
                    "site:alpha.example/pricing Alpha cloud pricing",
                    "site:bravo.example/pricing Bravo cloud pricing",
                    "site:charlie.example/pricing Charlie cloud pricing",
                ],
            },
        ],
        "query_templates": [
            "{site_query} annual vs monthly billing commitments",
            "{site_query} add-on fees and usage limits",
        ],
    }

    batch = build_query_batch(seeds, cursor=3, batch_size=3)
    queries = [item["query"] for item in batch["queries"]]

    assert queries == [
        "site:alpha.example annual vs monthly billing commitments",
        "site:bravo.example annual vs monthly billing commitments",
        "site:charlie.example annual vs monthly billing commitments",
    ]
    domains = [query.split("site:", 1)[1].split()[0] for query in queries]
    assert len(set(domains)) == 3
    assert batch["total_queries"] == 9


def test_real_seed_template_round_spreads_searches_across_distinct_vendor_roots():
    seeds = json.loads(
        Path("config/topic_idea_seeds.json").read_text(encoding="utf-8")
    )
    base_count = sum(len(category["queries"]) for category in seeds["categories"])
    batch = build_query_batch(seeds, cursor=base_count, batch_size=8)
    roots = {
        item["query"].split("site:", 1)[1].split()[0].split("/", 1)[0]
        for item in batch["queries"]
    }

    assert len(roots) == 8
    assert batch["total_queries"] >= base_count



def test_discovery_rejects_concatenated_titles_but_keeps_normal_brand_suffixes():
    ideas = ideas_from_search_results(
        [
            {
                "title": "Gainsight Pricing | Customer Success Software | Gainsight",
                "url": "https://www.gainsight.com/pricing/",
            },
            {
                "title": (
                    "Azure Plan Offer | Microsoft AzureAzure in Open Licensing | "
                    "Microsoft AzureAzure Cost Management and Billing updates | Microsoft Azure"
                ),
                "url": "https://azure.microsoft.com/en-us/pricing/offers/ms-azr-0017g/",
            },
        ],
        "cloud-infrastructure",
        "Azure pricing",
        "2026-12-26",
    )

    assert len(ideas) == 1
    assert ideas[0]["title"] == "Gainsight Pricing | Customer Success Software | Gainsight"



def test_parallel_search_uses_isolated_clients_and_preserves_query_order(tmp_path):
    from scripts.discover_topic_ideas import (
        MAX_PARALLEL_SEARCH_WORKERS,
        run_discovery_batch,
    )

    created = []

    def searcher_factory():
        client_id = len(created)
        created.append(client_id)

        def search(query):
            return [{
                "title": f"Vendor {query} pricing",
                "href": f"https://{client_id}.example/pricing",
            }]

        return search

    seeds = {
        "version": 1,
        "categories": [{"id": "cloud", "queries": [
            "first pricing", "second pricing", "third pricing", "fourth pricing",
            "fifth pricing", "sixth pricing", "seventh pricing", "eighth pricing",
        ]}],
    }
    result = run_discovery_batch(
        searcher=None,
        searcher_factory=searcher_factory,
        seeds=seeds,
        catalog_path=tmp_path / "ideas.json",
        audit_path=tmp_path / "audit.json",
        state_path=tmp_path / "state.json",
        discovered_at="2026-12-28T00:00:00Z",
    )

    assert MAX_PARALLEL_SEARCH_WORKERS == 4
    assert len(created) == 8
    assert result["queries_attempted"] == 8
    assert result["queries_succeeded"] == 8
    assert result["search_results_seen"] == 8
    assert result["ideas_proposed"] == 8
    # The deterministic result order follows the original query order even
    # though independent search tasks may complete in a different order.
    saved = json.loads((tmp_path / "ideas.json").read_text())
    assert [idea["title"] for idea in saved["ideas"]] == [
        f"Vendor {query} pricing" for query in seeds["categories"][0]["queries"]
    ]



def test_site_scoped_path_is_enforced_not_just_the_hostname():
    from scripts.discover_topic_ideas import _matches_site_seed_domain

    query = "site:vendor.example/pricing official pricing plans"
    assert _matches_site_seed_domain("https://vendor.example/pricing", query)
    assert _matches_site_seed_domain("https://www.vendor.example/pricing/plans", query)
    assert not _matches_site_seed_domain("https://vendor.example/blog/pricing-announcement", query)
    assert not _matches_site_seed_domain("https://other.example/pricing", query)


def test_discovery_adds_curated_vendor_alias_when_result_title_omits_brand():
    ideas = ideas_from_search_results(
        [{
            "title": "Usage-Based Pricing and Billing Plans",
            "url": "https://www.freshworks.com/freshdesk/pricing/",
        }],
        "customer-support",
        "site:freshworks.com/freshdesk/pricing Freshdesk pricing plans",
        "2026-12-29T00:00:00Z",
    )
    assert len(ideas) == 1
    assert "Freshdesk" in ideas[0]["title"]
    assert "freshdesk" in ideas[0]["primary_keyword"]


def test_discovery_rejects_community_and_forum_candidate_pages():
    ideas = ideas_from_search_results(
        [
            {"title": "Cursor Pricing Discussion", "url": "https://forum.cursor.com/t/pricing/123"},
            {"title": "Freshdesk Pricing Questions", "url": "https://freshworks.com/community/pricing"},
            {"title": "Freshdesk Pricing Plans", "url": "https://www.freshworks.com/freshdesk/pricing/"},
        ],
        "customer-support",
        "site:freshworks.com Freshdesk pricing plans",
        "2026-12-29T00:00:00Z",
    )
    assert len(ideas) == 1
    assert ideas[0]["candidate_source_urls"] == ["https://www.freshworks.com/freshdesk/pricing/"]
