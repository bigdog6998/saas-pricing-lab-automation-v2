import json

from src.topic_idea_job_builder import build_validated_article_jobs
from scripts.prepare_topic_queue_proposal import prepare_queue_proposal
from src.topic_idea_catalog import save_catalog
from src.topic_idea_audit import append_audit_event


def _idea(status="validated", source="https://www.salesforce.com/services/pricing/"):
    return {
        "idea_id": "salesforce-success-plans-123456789abc",
        "title": "Salesforce Success Plans and Professional Services Pricing",
        "primary_keyword": "salesforce success plans professional services pricing",
        "category": "customer-support",
        "discovered_at": "2026-12-25T00:00:00Z",
        "status": status,
        "candidate_source_urls": [source],
        "official_source_urls": [source] if status == "validated" else [],
        "status_reason": "verified",
    }


def _audit(tmp_path, idea_id="salesforce-success-plans-123456789abc"):
    path = tmp_path / "audit.json"
    append_audit_event({
        "event_type": "idea_status_transition",
        "idea_id": idea_id,
        "from_status": "needs_sources",
        "to_status": "validated",
        "reason": "verified",
        "changed_at": "2026-12-25T12:00:00Z",
    }, path)
    from src.topic_idea_audit import load_audit_log
    return load_audit_log(path), path


def test_only_audited_validated_ideas_become_article_job_candidates(tmp_path):
    idea = _idea()
    audit, _ = _audit(tmp_path)
    jobs, held = build_validated_article_jobs(
        {"version": 1, "ideas": [idea]}, audit
    )
    assert len(jobs) == 1
    assert held == []
    assert jobs[0]["topic_id"] == idea["idea_id"]
    assert jobs[0]["source_url"] == idea["official_source_urls"][0]
    assert jobs[0]["vendor_domains"] == ["salesforce.com"]
    assert jobs[0]["word_target"] == 2200


def test_unverified_idea_cannot_become_article_job(tmp_path):
    idea = _idea(status="needs_sources")
    audit, _ = _audit(tmp_path)
    jobs, held = build_validated_article_jobs(
        {"version": 1, "ideas": [idea]}, audit
    )
    assert jobs == []
    assert held == []


def test_validated_status_without_audit_transition_is_held(tmp_path):
    jobs, held = build_validated_article_jobs(
        {"version": 1, "ideas": [_idea()]},
        {"version": 1, "events": []},
    )
    assert jobs == []
    assert held[0]["reason"] == "missing_current_validated_audit_transition"


def test_community_q_and_a_cannot_become_article_job(tmp_path):
    idea = _idea(source="https://learn.microsoft.com/en-us/answers/questions/123/mau-billing")
    idea["idea_id"] = "microsoft-mau-billing-123456789abc"
    idea["title"] = "Microsoft MAU Billing for Guest Users"
    idea["primary_keyword"] = "microsoft mau billing guest users"
    idea["official_source_urls"] = ["https://learn.microsoft.com/en-us/answers/questions/123/mau-billing"]
    audit, _ = _audit(tmp_path, idea["idea_id"])
    jobs, held = build_validated_article_jobs(
        {"version": 1, "ideas": [idea]}, audit
    )
    assert jobs == []
    assert "user-generated pages" in held[0]["reason"]


def test_queue_proposal_is_artifact_only_and_does_not_change_queue(tmp_path):
    catalog_path = tmp_path / "topic_ideas.json"
    audit_path = tmp_path / "topic_idea_audit.json"
    queue_path = tmp_path / "article_jobs.json"
    topics_path = tmp_path / "topics.json"
    progress_path = tmp_path / "progress.json"
    output_path = tmp_path / "artifacts" / "proposal.json"

    idea = _idea()
    save_catalog({"version": 1, "ideas": [idea]}, catalog_path)
    append_audit_event({
        "event_type": "idea_status_transition",
        "idea_id": idea["idea_id"],
        "from_status": "needs_sources",
        "to_status": "validated",
        "reason": "verified",
        "changed_at": "2026-12-25T12:00:00Z",
    }, audit_path)

    existing = [{
        "topic_id": "hubspot-pricing",
        "title": "HubSpot Customer Platform Pricing",
        "research_prompt": "Research HubSpot official pricing plans and billing terms.",
        "source_url": "https://www.hubspot.com/pricing/suite",
        "approved_domains": ["hubspot.com"],
        "vendor_domains": ["hubspot.com"],
        "primary_keyword": "HubSpot pricing",
        "word_target": 2200,
    }]
    queue_path.write_text(json.dumps(existing), encoding="utf-8")
    before = queue_path.read_bytes()

    result = prepare_queue_proposal(
        catalog_path, audit_path, queue_path, topics_path,
        progress_path, output_path, target_size=5,
    )
    after = queue_path.read_bytes()
    saved = json.loads(output_path.read_text(encoding="utf-8"))

    assert before == after
    assert result["article_queue_written"] is False
    assert result["article_jobs_executed"] == 0
    assert result["paid_model_calls"] == 0
    assert result["wordpress_actions"] == 0
    assert saved["proposed_topic_ids"] == [idea["idea_id"]]


def test_quickbooks_idea_uses_intuit_vendor_root_and_product_alias(tmp_path):
    url = "https://quickbooks.intuit.com/r/accounting/accounting-software-cost/"
    idea = {
        "idea_id": "quickbooks-accounting-pricing-123456789abc",
        "title": "QuickBooks Accounting Software Pricing and Costs",
        "primary_keyword": "quickbooks accounting software pricing",
        "category": "finance-operations",
        "discovered_at": "2026-12-25T00:00:00Z",
        "status": "validated",
        "candidate_source_urls": [url],
        "official_source_urls": [url],
        "status_reason": "verified",
    }
    audit, _ = _audit(tmp_path, idea["idea_id"])
    jobs, held = build_validated_article_jobs(
        {"version": 1, "ideas": [idea]}, audit
    )
    assert len(jobs) == 1
    assert held == []
    assert jobs[0]["approved_domains"] == ["intuit.com", "quickbooks.intuit.com"]
    assert jobs[0]["vendor_domains"] == ["intuit.com"]



def test_non_pricing_vendor_article_cannot_become_a_pricing_job(tmp_path):
    idea = _idea()
    idea["idea_id"] = "linksquares-security-stipulations-123456789abc"
    idea["title"] = "4 Security Stipulations to Demand - LinkSquares"
    idea["primary_keyword"] = "4 security stipulations linksquares"
    idea["candidate_source_urls"] = [
        "https://linksquares.com/inhouse-insights/4-security-stipulations-to-demand/"
    ]
    idea["official_source_urls"] = list(idea["candidate_source_urls"])
    audit, _ = _audit(tmp_path, idea["idea_id"])

    jobs, held = build_validated_article_jobs(
        {"version": 1, "ideas": [idea]}, audit
    )

    assert jobs == []
    assert "does not explicitly identify pricing intent" in held[0]["reason"]


def test_marketplace_pricing_component_cannot_become_vendor_pricing_job(tmp_path):
    idea = _idea()
    idea["idea_id"] = "framer-site-plans-pricing-123456789abc"
    idea["title"] = "Framer Site Plans and Pricing Overview"
    idea["primary_keyword"] = "framer site plans pricing"
    idea["category"] = "design-content"
    idea["candidate_source_urls"] = [
        "https://www.framer.com/marketplace/pricing-selector/"
    ]
    idea["official_source_urls"] = list(idea["candidate_source_urls"])
    audit, _ = _audit(tmp_path, idea["idea_id"])

    jobs, held = build_validated_article_jobs(
        {"version": 1, "ideas": [idea]}, audit
    )

    assert jobs == []
    assert "marketplace" in held[0]["reason"]



def test_concatenated_search_title_cannot_become_a_pricing_job(tmp_path):
    idea = _idea()
    idea["title"] = (
        "Azure Plan Offer | Microsoft AzureAzure in Open Licensing | "
        "Microsoft AzureAzure Cost Management and Billing updates | Microsoft Azure"
    )
    idea["primary_keyword"] = "azure in open licensing microsoft azure"
    idea["candidate_source_urls"] = ["https://azure.microsoft.com/en-us/pricing/offers/ms-azr-0017g/"]
    idea["official_source_urls"] = list(idea["candidate_source_urls"])
    audit, _ = _audit(tmp_path, idea["idea_id"])

    jobs, held = build_validated_article_jobs(
        {"version": 1, "ideas": [idea]}, audit
    )

    assert jobs == []
    assert "concatenate multiple unrelated page titles" in held[0]["reason"]



def test_azure_support_plan_comparison_noise_is_blocked_after_intent_match(tmp_path):
    idea = _idea()
    idea["title"] = (
        "Enterprise Dev/Test | Microsoft AzureAzure Support Plans Comparison | "
        "Microsoft AzureVisual Studio Enterprise Credit | Microsoft AzureAzure "
        "EA Sponsorship Offer | Microsoft AzureAzure Local Pricing | Microsoft Azure"
    )
    idea["primary_keyword"] = (
        "enterprise dev test microsoft azureazure support plans comparison "
        "microsoft azurevisual studio enterprise"
    )
    idea["candidate_source_urls"] = [
        "https://azure.microsoft.com/en-us/pricing/offers/ms-azr-0148p/"
    ]
    idea["official_source_urls"] = list(idea["candidate_source_urls"])
    audit, _ = _audit(tmp_path, idea["idea_id"])

    jobs, held = build_validated_article_jobs(
        {"version": 1, "ideas": [idea]}, audit
    )

    assert jobs == []
    assert "concatenate multiple unrelated page titles" in held[0]["reason"]


def test_subscription_administration_and_coaching_topics_are_not_pricing_jobs(tmp_path):
    cases = [
        (
            "Manage your Slack subscription and billing details | Slack",
            "manage your slack subscription and billing details slack",
            "https://slack.com/intl/en-gb/help/articles/218915087-Manage-your-Slack-subscription-and-billing-details",
            "does not explicitly identify pricing intent",
        ),
        (
            "Turn recurring billing on or off for a Microsoft subscription",
            "turn recurring billing on or off for a microsoft subscription",
            "https://support.microsoft.com/en-us/accounts-billing/subscriptions/turn-recurring-billing-on-or-off-for-a-microsoft-subscription",
            "does not explicitly identify pricing intent",
        ),
        (
            "How to Price Coaching Services Without Undercharging - Kajabi",
            "how to price coaching services without undercharging kajabi",
            "https://www.kajabi.com/blog/how-to-price-coaching-services",
            "Coaching-service pricing",
        ),
        (
            "For Enterprise Pricing - General - Kong Nation",
            "for enterprise pricing general kong nation",
            "https://discuss.konghq.com/t/for-enterprise-pricing/9146",
            "Community, marketplace, tool, job, and user-generated pages",
        ),
    ]
    ideas = []
    for index, (title, keyword, url, _) in enumerate(cases):
        idea = _idea()
        idea["idea_id"] = f"excluded-pricing-case-{index:02d}"
        idea["title"] = title
        idea["primary_keyword"] = keyword
        idea["candidate_source_urls"] = [url]
        idea["official_source_urls"] = [url]
        ideas.append(idea)

    audit = {"version": 1, "events": []}
    for idea in ideas:
        audit["events"].append({
            "event": {
                "event_type": "idea_status_transition",
                "idea_id": idea["idea_id"],
                "from_status": "needs_sources",
                "to_status": "validated",
                "reason": "verified",
                "changed_at": "2026-12-29T00:00:00Z",
            }
        })

    jobs, held = build_validated_article_jobs(
        {"version": 1, "ideas": ideas}, audit
    )

    assert jobs == []
    assert len(held) == 4
    for hold, case in zip(held, cases):
        assert case[3] in hold["reason"]
