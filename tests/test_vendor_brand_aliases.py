from src.approved_sources import (
    KNOWN_VENDOR_PUBLISHER_DOMAINS,
    SOURCE_ROLE_VERSION,
    source_role,
    vendor_brand_terms,
)


def test_intuit_root_recognizes_quickbooks_product_brand():
    assert "intuit.com" in KNOWN_VENDOR_PUBLISHER_DOMAINS
    assert vendor_brand_terms("quickbooks.intuit.com") == frozenset({"intuit", "quickbooks"})


def test_added_saas_vendors_are_classified_as_vendor_primary():
    for domain in (
        "pipedrive.com", "mailchimp.com", "activecampaign.com",
        "zapier.com", "semrush.com", "maxio.com", "klaviyo.com",
        "livechat.com", "1password.com", "okta.com",
    ):
        assert source_role(f"https://www.{domain}/pricing", []) == "vendor_primary"


def test_source_role_version_bumps_when_vendor_catalogue_changes():
    assert SOURCE_ROLE_VERSION == 5
