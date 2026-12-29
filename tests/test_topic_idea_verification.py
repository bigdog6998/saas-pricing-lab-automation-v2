from src.topic_idea_verification import (
    verify_idea_vendor_sources,
    verify_official_vendor_page,
)


def fake_fetch(url, approved_domains):
    return {
        "source_url": url,
        "checked_at": "2026-12-25T12:00:00Z",
        "content": "Vendor pricing plans and billing options. Starter costs $20 per user per month. Monthly and annual subscriptions are available.",
    }


def test_verifies_page_only_on_trusted_vendor_domain():
    result = verify_official_vendor_page(
        "https://acme.example/pricing", "acme.example", fake_fetch
    )
    assert result["vendor_domain"] == "acme.example"
    assert "pricing" in result["pricing_signals"]


def test_rejects_search_result_from_untrusted_domain():
    try:
        verify_official_vendor_page(
            "https://other.example/pricing", "acme.example", fake_fetch
        )
    except ValueError as error:
        assert "trusted vendor domain" in str(error)
    else:
        raise AssertionError("Untrusted publisher domain must be rejected")


def test_idea_verification_returns_report_and_requires_unique_vendor_mapping():
    idea = {
        "title": "Acme Pricing Plans and Billing",
        "primary_keyword": "acme pricing per user",
        "candidate_source_urls": ["https://acme.example/pricing"],
    }
    result = verify_idea_vendor_sources(
        idea, {"Acme": "acme.example"}, fake_fetch
    )
    assert result["passed"] is True
    assert result["official_source_urls"] == ["https://acme.example/pricing"]
    ambiguous = verify_idea_vendor_sources(
        idea, {"Acme": "acme.example", "Acme duplicate": "acme.example"}, fake_fetch
    )
    assert ambiguous["passed"] is False



def test_rejects_non_pricing_idea_even_when_vendor_page_contains_pricing_signals():
    idea = {
        "title": "4 Security Stipulations to Demand - LinkSquares",
        "primary_keyword": "4 security stipulations linksquares",
        "candidate_source_urls": ["https://linksquares.com/inhouse-insights/4-security-stipulations-to-demand/"],
    }
    result = verify_idea_vendor_sources(
        idea, {"LinkSquares": "linksquares.com"}, fake_fetch
    )
    assert result["passed"] is False
    assert result["official_source_urls"] == []
    assert "does not explicitly identify a pricing topic" in result["failures"][0]["reason"]


def test_rejects_navigation_only_pricing_content_without_hard_evidence():
    def navigation_fetch(url, approved_domains):
        return {
            "source_url": url,
            "checked_at": "2026-12-25T12:00:00Z",
            "content": "Vendor pricing plans and billing options are available in monthly and annual formats for different customers.",
        }

    try:
        verify_official_vendor_page(
            "https://acme.example/pricing", "acme.example", navigation_fetch
        )
    except ValueError as error:
        assert "explicit pricing evidence" in str(error)
    else:
        raise AssertionError("Navigation-only pricing terms must not pass")


def test_rejects_marketplace_and_user_generated_pricing_pages():
    for url in (
        "https://www.framer.com/marketplace/components/pricing-selector/",
        "https://webflow.com/made-in-webflow/pricing-table",
        "https://community.webflow.com/ask-answer/pricing-changes",
    ):
        try:
            verify_official_vendor_page(url, "framer.com" if "framer" in url else "webflow.com", fake_fetch)
        except ValueError as error:
            assert "not authoritative pricing sources" in str(error)
        else:
            raise AssertionError("Marketplace or user-generated page must be rejected")


def test_source_url_path_alone_cannot_establish_pricing_intent():
    idea = {
        "title": "Acme Customer Platform Overview",
        "primary_keyword": "acme customer platform",
        "candidate_source_urls": ["https://acme.example/pricing"],
    }
    result = verify_idea_vendor_sources(
        idea, {"Acme": "acme.example"}, fake_fetch
    )
    assert result["passed"] is False
    assert result["official_source_urls"] == []
    assert "does not explicitly identify a pricing topic" in result["failures"][0]["reason"]


def test_two_independent_groups_plus_hard_evidence_are_sufficient():
    def overlapping_fetch(url, approved_domains):
        return {
            "source_url": url,
            "checked_at": "2026-12-26T00:00:00Z",
            "content": (
                "Vendor pricing and price plans are explained here. "
                "The entry option costs $20. This page describes the product "
                "and customer support in detail for more than eighty characters."
            ),
        }

    result = verify_official_vendor_page(
        "https://acme.example/pricing", "acme.example", overlapping_fetch
    )
    assert set(result["pricing_signal_groups"]) == {"price_terms", "plan_terms"}


def test_reports_independent_pricing_signal_groups():
    result = verify_official_vendor_page(
        "https://acme.example/pricing", "acme.example", fake_fetch
    )
    assert len(result["pricing_signal_groups"]) >= 2
    assert "price_terms" in result["pricing_signal_groups"]
    assert "billing_terms" in result["pricing_signal_groups"]



def test_explicit_plan_comparison_keyword_is_pricing_intent_even_with_noisy_title():
    from src.topic_idea_verification import idea_has_pricing_intent

    idea = {
        "title": (
            "Enterprise Dev/Test | Microsoft AzureAzure Support Plans Comparison | "
            "Microsoft AzureVisual Studio Enterprise Credit | Azure Local Pricing"
        ),
        "primary_keyword": (
            "enterprise dev test microsoft azureazure support plans comparison "
            "microsoft azurevisual studio enterprise"
        ),
    }
    assert idea_has_pricing_intent(idea) is True


def test_rejects_cost_management_and_cost_optimization_as_pricing_intent():
    for keyword in (
        "azure cost management and billing updates august 2021",
        "4 cloud cost optimization strategies with microsoft azure",
    ):
        idea = {
            "title": keyword.title() + " | Microsoft Azure Local Pricing",
            "primary_keyword": keyword,
            "candidate_source_urls": ["https://azure.microsoft.com/en-us/pricing/"],
        }
        result = verify_idea_vendor_sources(idea, {"Microsoft": "microsoft.com"}, fake_fetch)
        assert result["passed"] is False
        assert result["official_source_urls"] == []


def test_accepts_specific_buyer_pricing_and_license_intent_phrases():
    from src.topic_idea_verification import idea_has_pricing_intent

    for keyword in (
        "salesforce pricing plans",
        "clickup ai credits",
        "microsoft entra id governance licensing for guest users",
        "freshworks buy more licenses",
        "framer site plans overview",
        "framer change your billing cycle",
        "software costs per user",
        "how much does crm software cost",
        "mailchimp marketing plan comparisons mailchimp",
        "freshdesk free vs paid plans overview freshworks",
        "salesforce compare plans and features",
    ):
        assert idea_has_pricing_intent({"title": "Generic title", "primary_keyword": keyword})


def test_rejects_account_billing_administration_and_old_billing_updates():
    from src.topic_idea_verification import idea_has_pricing_intent

    for keyword in (
        "change your account billing settings mailchimp",
        "manage billing and subscriptions help gong io",
        "azure cost management and billing updates august 2021",
    ):
        assert not idea_has_pricing_intent({"title": "Pricing", "primary_keyword": keyword})



def test_plan_comparison_topics_still_require_official_page_pricing_evidence():
    ideas = [
        {
            "title": "Mailchimp Marketing Plan Comparisons | Mailchimp",
            "primary_keyword": "mailchimp marketing plan comparisons mailchimp",
            "candidate_source_urls": ["https://mailchimp.com/pricing/marketing/compare-plans/"],
        },
        {
            "title": "Freshdesk Free vs Paid Plans Overview | Freshworks",
            "primary_keyword": "freshdesk free vs paid plans overview freshworks",
            "candidate_source_urls": ["https://www.freshworks.com/freshdesk/pricing/free-vs-paid/"],
        },
    ]
    for idea, domain in zip(ideas, ("mailchimp.com", "freshworks.com")):
        result = verify_idea_vendor_sources(
            idea, {domain: domain}, fake_fetch
        )
        assert result["passed"] is True
        assert len(result["official_source_urls"]) == 1


def test_fetch_allows_candidate_subdomain_and_curated_vendor_root_redirects():
    received = {}

    def recording_fetch(url, approved_domains):
        received["approved_domains"] = approved_domains
        return {
            "source_url": "https://acme.example/pricing",
            "checked_at": "2026-12-28T12:00:00Z",
            "content": (
                "Acme pricing plans cost $20 per user per month. "
                "Monthly and annual billing options are available."
            ),
        }

    result = verify_official_vendor_page(
        "https://docs.acme.example/pricing", "acme.example", recording_fetch
    )

    assert received["approved_domains"] == ["acme.example", "docs.acme.example"]
    assert result["source_url"] == "https://acme.example/pricing"



def test_accepts_idea_when_at_least_one_official_candidate_page_passes():
    def mixed_fetch(url, approved_domains):
        if url.endswith("/broken"):
            raise OSError("Temporary upstream connection reset")
        return fake_fetch(url, approved_domains)

    idea = {
        "title": "Acme Pricing Plans and Billing",
        "primary_keyword": "acme pricing per user",
        "candidate_source_urls": [
            "https://acme.example/broken",
            "https://acme.example/pricing",
        ],
    }
    result = verify_idea_vendor_sources(
        idea, {"Acme": "acme.example"}, mixed_fetch
    )

    assert result["passed"] is True
    assert result["official_source_urls"] == ["https://acme.example/pricing"]
    assert len(result["results"]) == 1
    assert len(result["failures"]) == 1
    assert result["failures"][0]["url"] == "https://acme.example/broken"
    assert "Temporary upstream connection reset" in result["failures"][0]["reason"]



def test_saved_official_source_urls_are_rechecked_when_candidate_list_is_empty():
    idea = {
        "title": "Acme Pricing Plans and Billing",
        "primary_keyword": "acme pricing per user",
        "candidate_source_urls": [],
        "official_source_urls": ["https://acme.example/pricing"],
    }
    result = verify_idea_vendor_sources(idea, {"Acme": "acme.example"}, fake_fetch)
    assert result["passed"] is True
    assert result["official_source_urls"] == ["https://acme.example/pricing"]


def test_source_verification_marks_network_failures_retryable():
    def broken_fetch(url, approved_domains):
        raise OSError("Temporary upstream connection reset")

    idea = {
        "title": "Acme Pricing Plans and Billing",
        "primary_keyword": "acme pricing per user",
        "candidate_source_urls": ["https://acme.example/pricing"],
    }
    result = verify_idea_vendor_sources(idea, {"Acme": "acme.example"}, broken_fetch)
    assert result["passed"] is False
    assert result["failures"][0]["failure_type"] == "OSError"
    assert result["failures"][0]["retryable"] is True


def test_unknown_value_error_is_retryable_but_known_policy_failure_is_not():
    from src.topic_idea_verification import _is_retryable_source_error

    assert _is_retryable_source_error(ValueError("Unexpected upstream response")) is True
    assert _is_retryable_source_error(
        ValueError("Community, marketplace, tool, job, and user-generated pages are not authoritative pricing sources.")
    ) is False


def test_missing_source_is_retryable_and_requires_source_discovery():
    idea = {
        "title": "Acme Pricing Plans and Billing",
        "primary_keyword": "acme pricing per user",
        "candidate_source_urls": [],
        "official_source_urls": [],
    }
    result = verify_idea_vendor_sources(idea, {"Acme": "acme.example"}, fake_fetch)
    assert result["passed"] is False
    assert result["failures"][0]["failure_type"] == "MissingSource"
    assert result["failures"][0]["retryable"] is True
    assert "source discovery is required" in result["failures"][0]["reason"]

 
def test_clean_title_can_supply_pricing_intent_when_keyword_is_incomplete():
    from src.topic_idea_verification import idea_has_pricing_intent

    assert idea_has_pricing_intent({
        "title": "Acme CRM Pricing: Plans and Usage Tiers",
        "primary_keyword": "acme crm plans",
    })


def test_noisy_or_administrative_keyword_cannot_be_rescued_by_title():
    from src.topic_idea_verification import idea_has_pricing_intent

    assert not idea_has_pricing_intent({
        "title": "Azure Cost Management | Azure Pricing",
        "primary_keyword": "azure cost management",
    })
    assert not idea_has_pricing_intent({
        "title": "Azure Support | Microsoft Pricing | Visual Studio",
        "primary_keyword": "azure support plans",
    })


def test_expanded_buyer_pricing_terms_are_recognized():
    from src.topic_idea_verification import idea_has_pricing_intent

    for keyword in (
        "acme pricing tiers",
        "acme subscription packages",
        "acme seat based pricing",
        "acme usage credits",
        "acme add-on pricing",
    ):
        assert idea_has_pricing_intent({
            "title": "Generic product overview",
            "primary_keyword": keyword,
        })
