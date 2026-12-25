import pytest

from src.topic_idea_job_builder import _job_from_idea


@pytest.mark.parametrize(
    "title,keyword,url,expected",
    [
        (
            "CRM Pricing Plans | Salesforce",
            "crm pricing plans salesforce",
            "https://www.salesforce.com/crm/pricing/?bc=OTH",
            "Salesforce CRM Pricing: Plans, Costs, and Limits",
        ),
        (
            "Mailchimp Pricing Plans | Get Started Today | Mailchimp",
            "mailchimp pricing plans get started today mailchimp",
            "https://mailchimp.com/pricing/marketing/",
            "Mailchimp Marketing Pricing: Plans, Costs, and Limits",
        ),
        (
            "Pricing: Mailchimp Transactional Email | Mandrill | Mailchimp",
            "pricing mailchimp transactional email mandrill mailchimp",
            "https://mailchimp.com/pricing/transactional-email/",
            "Mailchimp Transactional Email Pricing: Plans, Costs, and Limits",
        ),
        (
            "Zapier Tasks Explained: Plans, Limits, Zaps, MCP & More | Zapier",
            "zapier tasks explained plans limits zaps mcp more zapier",
            "https://zapier.com/pricing/rates",
            "Zapier Tasks Pricing: Plans, Costs, and Limits",
        ),
    ],
)
def test_noisy_verified_search_titles_are_canonicalized(title, keyword, url, expected):
    job = _job_from_idea({
        "idea_id": "verified-vendor-pricing-123456789abc",
        "title": title,
        "primary_keyword": keyword,
        "category": "software-pricing",
        "official_source_urls": [url],
    })
    assert job["title"] == expected
    assert "|" not in job["title"]
    assert "..." not in job["title"]


def test_clean_verified_title_is_preserved():
    title = "Salesforce Success Plans and Professional Services Pricing"
    job = _job_from_idea({
        "idea_id": "salesforce-success-plans-123456789abc",
        "title": title,
        "primary_keyword": "salesforce success plans professional services pricing",
        "category": "customer-support",
        "official_source_urls": ["https://www.salesforce.com/services/pricing/"],
    })
    assert job["title"] == title


def test_zoho_billing_title_omits_region_path_segment():
    job = _job_from_idea({
        "idea_id": "zoho-billing-pricing-123456789abc",
        "title": "Pricing Plans Comparison | Zoho Billing",
        "primary_keyword": "pricing plans comparison zoho billing",
        "category": "finance-operations",
        "official_source_urls": ["https://www.zoho.com/us/billing/pricing-comparison/"],
    })
    assert job["title"] == "Zoho Billing Pricing: Plans, Costs, and Limits"


def test_activecampaign_whatsapp_brand_casing_is_preserved():
    job = _job_from_idea({
        "idea_id": "activecampaign-whatsapp-pricing-123456789abc",
        "title": "WhatsApp Pricing | ActiveCampaign",
        "primary_keyword": "whatsapp pricing activecampaign",
        "category": "marketing",
        "official_source_urls": ["https://www.activecampaign.com/pricing/whatsapp"],
    })
    assert job["title"] == "ActiveCampaign WhatsApp Pricing: Plans, Costs, and Limits"


def test_mailchimp_sms_title_does_not_duplicate_marketing_descriptor():
    job = _job_from_idea({
        "idea_id": "mailchimp-sms-pricing-123456789abc",
        "title": "SMS pricing: Email and SMS are better together | Mailchimp",
        "primary_keyword": "sms pricing email and sms are better together mailchimp",
        "category": "marketing",
        "official_source_urls": ["https://mailchimp.com/pricing/sms-marketing/"],
    })
    assert job["title"] == "Mailchimp SMS Pricing: Plans, Costs, and Limits"
