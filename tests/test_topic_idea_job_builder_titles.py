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
