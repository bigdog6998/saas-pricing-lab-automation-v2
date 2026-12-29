from datetime import datetime, timezone

import pytest

from src.research_policy import build_research_policy
from src.research_guardrails import evaluate_research_sources
from src.approved_sources import source_role


def make_source(url, content, vendor_domains=None):
    return {
        "source_url": url,
        "content": content,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "source_role": source_role(url, vendor_domains or []),
    }


def test_pricing_policy_requires_two_first_party_article_urls():
    policy = build_research_policy(
        title="Acme CRM Pricing",
        prompt="Current Acme CRM pricing and plan costs",
    )
    assert policy["topic_class"] == "first_party_product_facts"
    assert policy["minimum_sources"] == 1
    assert policy["recommended_sources"] == 3
    assert policy["minimum_domains"] == 1
    assert policy["minimum_independent_domains"] == 0
    assert policy["target_sources"] > policy["minimum_sources"]


def test_vendor_specific_crm_software_pricing_is_not_misclassified_as_market_research():
    policy = build_research_policy(
        title="CRM Software Pricing Guide",
        prompt="Research official CRM pricing.",
    )
    assert policy["topic_class"] == "first_party_product_facts"
    assert policy["minimum_sources"] == 1
    assert policy["minimum_domains"] == 1


def test_general_saas_pricing_models_is_market_research_not_vendor_pricing():
    policy = build_research_policy(
        title="SaaS Pricing Models: Packaging, Billing, and Buyer Trade-offs",
        prompt=(
            "Explain subscription, per-seat, usage-based, tiered, flat-rate, "
            "freemium, and hybrid SaaS pricing models across the market."
        ),
    )
    assert policy["topic_class"] == "market_research"
    assert policy["minimum_sources"] == 1
    assert policy["minimum_domains"] == 1
    assert policy["minimum_independent_domains"] == 0
    assert policy["target_sources"] == 6
    assert policy["target_domains"] == 4
    assert policy["target_independent_domains"] == 4


def test_comparison_of_general_pricing_models_keeps_market_evidence_floor():
    policy = build_research_policy(
        title="Compare Usage-Based vs Per-Seat SaaS Pricing",
        prompt="Compare market-wide usage-based and per-seat pricing approaches.",
    )
    assert policy["topic_class"] == "market_research"
    assert policy["minimum_independent_domains"] == 0


def test_broad_pricing_strategy_is_market_research():
    policy = build_research_policy(prompt="How SaaS companies choose pricing strategies")
    assert policy["topic_class"] == "market_research"
    assert policy["minimum_sources"] == 1
    assert policy["minimum_domains"] == 1
    assert policy["minimum_independent_domains"] == 0


def test_customer_sentiment_policy_requires_two_verified_article_urls():
    policy = build_research_policy(prompt="Customer reviews and satisfaction with CRM tools")
    assert policy["topic_class"] == "customer_sentiment"
    assert policy["minimum_sources"] == 1
    assert policy["minimum_domains"] == 1
    assert policy["minimum_independent_domains"] == 0


def test_comparison_and_market_policies_use_stronger_evidence_floors():
    comparison = build_research_policy(prompt="Compare Acme CRM with alternatives")
    market = build_research_policy(prompt="CRM market size and industry forecast")
    assert comparison["minimum_sources"] == 1
    assert comparison["minimum_domains"] == 1
    assert comparison["minimum_independent_domains"] == 0
    assert market["minimum_sources"] == 1
    assert market["minimum_domains"] == 1
    assert market["minimum_independent_domains"] == 0


def test_general_policy_requires_two_reputable_article_urls():
    policy = build_research_policy(prompt="How do relational databases work?")
    assert policy["topic_class"] == "general_research"
    assert policy["minimum_sources"] == 1
    assert policy["minimum_domains"] == 1
    assert policy["minimum_independent_domains"] == 0


def test_source_guardrails_allow_one_high_quality_page_for_narrow_pricing_policy():
    policy = build_research_policy(prompt="Current Acme CRM pricing and plans")
    report = evaluate_research_sources({
        "title": "Acme CRM Pricing",
        "prompt": "Current Acme CRM pricing and plans",
        "research_policy": policy,
        "sources": [
            make_source(
                "https://acme.example/pricing",
                "Acme CRM pricing includes a monthly subscription plan with stated terms.",
            ),
            make_source(
                "https://acme.example/pricing-faq",
                "Acme CRM monthly plan terms and billing details are also documented.",
            ),
        ],
    })
    assert report["status"] == "pass"
    assert report["minimum_source_count"] == 1
    assert report["minimum_domain_count"] == 1


def test_source_guardrails_allow_one_reputable_page_but_keep_discovery_targets_for_market_research():
    policy = build_research_policy(
        title="SaaS Pricing Models",
        prompt="Explain market-wide SaaS pricing models and buyer trade-offs.",
    )
    report = evaluate_research_sources({
        "title": "SaaS Pricing Models",
        "prompt": "Explain market-wide SaaS pricing models and buyer trade-offs.",
        "research_policy": policy,
        "sources": [
            make_source(
                "https://techcrunch.com/saas-pricing",
                "A documented report explains SaaS subscriptions and packaging approaches.",
            ),
            make_source(
                "https://techcrunch.com/saas-pricing-packaging",
                "A second report documents SaaS pricing and packaging approaches.",
            ),
        ],
    })
    assert report["status"] == "pass"
    assert report["minimum_source_count"] == 1
    assert report["minimum_independent_domain_count"] == 0


def test_unknown_single_publisher_can_be_evaluated_without_an_independent_source_count_gate():
    policy = build_research_policy(
        title="SaaS Pricing Models",
        prompt="Explain market-wide SaaS pricing models.",
    )
    report = evaluate_research_sources({
        "title": "SaaS Pricing Models",
        "prompt": "Explain market-wide SaaS pricing models.",
        "research_policy": policy,
        "sources": [
            make_source(
                "https://unknown-publisher.example/saas-pricing",
                "A page describes SaaS subscriptions and packaging approaches.",
            ),
            make_source(
                "https://unknown-publisher.example/saas-pricing-models",
                "A second page describes SaaS subscription and packaging approaches.",
            ),
        ],
    })
    assert report["status"] == "pass"
    assert report["independent_domain_count"] == 0
    assert report["minimum_independent_domain_count"] == 0


def test_source_guardrails_allow_one_page_for_narrow_customer_sentiment_scope():
    policy = build_research_policy(prompt="Customer reviews and satisfaction for CRM software")
    report = evaluate_research_sources({
        "title": "CRM Customer Reviews",
        "prompt": "Customer reviews and satisfaction for CRM software",
        "title": "CRM Customer Reviews",
        "prompt": "Customer reviews and satisfaction for CRM software",
        "research_policy": policy,
        "sources": [
            make_source(
                "https://g2.com/acme",
                "Customers describe onboarding support and setup experiences.",
            ),
            make_source(
                "https://g2.com/acme/reviews",
                "Additional verified customer reviews describe CRM usability and support.",
            ),
        ],
    })
    assert report["status"] == "pass"
    assert report["minimum_source_count"] == 1
    assert report["minimum_independent_domain_count"] == 0


def test_source_guardrails_accept_three_independent_domains_for_sentiment():
    policy = build_research_policy(prompt="Customer reviews and satisfaction for CRM software")
    report = evaluate_research_sources({
        "title": "CRM Customer Reviews",
        "prompt": "Customer reviews and satisfaction for CRM software",
        "research_policy": policy,
        "sources": [
            make_source(
                "https://g2.com/acme",
                "Customers describe onboarding support and setup experiences.",
            ),
            make_source(
                "https://capterra.com/acme",
                "Users report product usability and customer service experiences.",
            ),
            make_source(
                "https://trustradius.com/acme",
                "Buyers discuss reliability, support and product limitations.",
            ),
        ],
    })
    assert report["status"] == "pass"
    assert report["independent_domain_count"] == 3



def test_vendor_primary_source_does_not_count_toward_market_independent_floor():
    policy = build_research_policy(
        title="SaaS Pricing Models",
        prompt="Explain market-wide SaaS pricing models.",
    )
    sources = [
        make_source(
            "https://vendor.example/pricing-models",
            "A vendor describes its preferred SaaS pricing approaches.",
            vendor_domains=["vendor.example"],
        ),
        make_source(
            "https://techcrunch.com/pricing-models",
            "An independent report compares subscription and usage pricing.",
        ),
        make_source(
            "https://g2.com/pricing-models",
            "A second independent study compares SaaS billing models.",
        ),
    ]
    sources[0]["source_role"] = "vendor_primary"
    report = evaluate_research_sources({
        "title": "SaaS Pricing Models",
        "prompt": "Explain market-wide SaaS pricing models.",
        "research_policy": policy,
        "sources": sources,
        "vendor_domains": ["vendor.example"],
    })
    assert report["status"] == "pass"
    assert report["distinct_domain_count"] == 3
    assert report["independent_domain_count"] == 2
    assert report["minimum_independent_domain_count"] == 0


def test_two_vendor_primary_urls_satisfy_narrow_first_party_fact_policy():
    policy = build_research_policy(prompt="Current Acme CRM pricing and plans")
    source = make_source(
        "https://acme.example/pricing",
        "Acme CRM pricing includes a monthly subscription plan with stated terms.",
        vendor_domains=["acme.example"],
    )
    source["source_role"] = "vendor_primary"
    second_source = make_source(
        "https://acme.example/billing",
        "Acme CRM billing terms and plan renewal details are documented.",
        vendor_domains=["acme.example"],
    )
    second_source["source_role"] = "vendor_primary"
    report = evaluate_research_sources({
        "title": "Acme CRM Pricing",
        "prompt": "Current Acme CRM pricing and plans",
        "research_policy": policy,
        "sources": [source, second_source],
        "vendor_domains": ["acme.example"],
    })
    assert report["status"] == "pass"
    assert report["independent_domain_count"] == 0


@pytest.mark.parametrize(
    "prompt,expected_class",
    [
        ("Customer reviews and user satisfaction for CRM", "customer_sentiment"),
        ("Compare CRM products and alternatives", "comparison"),
        ("Security and regulatory compliance requirements", "security_regulatory"),
        ("How do relational databases work?", "general_research"),
        ("SaaS pricing models across the market", "market_research"),
    ],
)
def test_every_independent_research_class_requires_two_article_urls(prompt, expected_class):
    policy = build_research_policy(prompt=prompt)
    assert policy["topic_class"] == expected_class
    assert policy["minimum_sources"] == 1
    assert policy["minimum_domains"] == 1
    assert policy["minimum_independent_domains"] == 0
    assert policy["target_sources"] > policy["minimum_sources"]
