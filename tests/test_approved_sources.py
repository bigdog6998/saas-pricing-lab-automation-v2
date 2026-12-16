from src.approved_sources import (
    APPROVED_INDEPENDENT_SOURCE_DOMAINS,
    MIN_DISTINCT_SOURCE_DOMAINS,
    expand_approved_domains,
    source_domain,
    source_role,
    distinct_independent_source_domain_count,
)


def test_curated_catalogue_contains_exactly_100_unique_domains():
    assert len(APPROVED_INDEPENDENT_SOURCE_DOMAINS) == 100
    assert len(set(APPROVED_INDEPENDENT_SOURCE_DOMAINS)) == 100


def test_catalogue_expands_job_domains_without_dropping_them():
    approved = expand_approved_domains(["vendor.example"])
    assert len(APPROVED_INDEPENDENT_SOURCE_DOMAINS) == 100
    assert "vendor.example" in approved
    assert "nist.gov" in approved


def test_source_roles_distinguish_primary_and_independent_publishers():
    assert source_role("https://vendor.example/pricing", ["vendor.example"]) == "vendor_primary"
    assert source_role("https://nist.gov/cyberframework", ["vendor.example"]) == "standards"
    assert source_role("https://techcrunch.com/example", ["vendor.example"]) == "industry_reporting"
    assert source_role("https://g2.com/products/example/reviews", ["vendor.example"]) == "independent_review"


def test_subdomains_collapse_to_same_publisher():
    assert source_domain("https://docs.nist.gov/example") == "nist.gov"
    assert source_domain("https://www.techcrunch.com/example") == "techcrunch.com"


def test_minimum_independent_publisher_threshold_is_three():
    assert MIN_DISTINCT_SOURCE_DOMAINS == 3


def test_catalogue_domains_keep_their_independent_roles_when_allowlist_is_expanded():
    expanded = expand_approved_domains(["vendor.example"])
    assert source_role("https://nist.gov/cyberframework", ["vendor.example"]) == "standards"
    assert "techcrunch.com" in expanded
    assert source_role("https://techcrunch.com/example", ["vendor.example"]) == "industry_reporting"
    assert source_role("https://vendor.example/pricing", ["vendor.example"]) == "vendor_primary"



def test_explicit_vendor_identity_overrides_a_general_catalogue_role():
    assert source_role("https://www.mckinsey.com/pricing", []) == "analyst_research"
    assert source_role("https://www.mckinsey.com/pricing", ["mckinsey.com"]) == "vendor_primary"


def test_known_research_publishers_have_explicit_source_roles():
    assert source_role("https://onlinelibrary.wiley.com/doi/example", []) == "academic_research"
    assert source_role("https://www.sciencedirect.com/science/article/example", []) == "academic_research"
    assert source_role("https://www.empact.partners/research/example", []) == "industry_research"
    assert source_role("https://www.paddle.com/blog/example", []) == "vendor_primary"



def test_government_and_academic_suffixes_receive_authority_roles():
    assert source_role("https://www.consumerfinance.gov/rules", []) == "government"
    assert source_role("https://research.example.edu/papers", []) == "academic_research"
    assert source_role("https://www.university.ac.uk/research", []) == "academic_research"



def test_known_saas_vendor_publishers_are_not_counted_as_independent_sources():
    assert source_role("https://www.hubspot.com/pricing", []) == "vendor_primary"
    assert source_role("https://stripe.com/pricing", []) == "vendor_primary"
    assert source_role("https://www.salesforce.com/pricing", []) == "vendor_primary"
    assert source_role("https://www.chargebee.com/pricing", []) == "vendor_primary"



def test_unknown_publisher_is_unclassified_not_independent():
    records = [
        {"source_url": "https://new-publisher.example/report",
         "source_role": source_role("https://new-publisher.example/report", [])},
        {"source_url": "https://techcrunch.com/market-report",
         "source_role": source_role("https://techcrunch.com/market-report", [])},
    ]
    assert records[0]["source_role"] == "unclassified_publisher"
    assert distinct_independent_source_domain_count(records) == 1


def test_unknown_domains_do_not_satisfy_independent_publisher_minimums():
    records = [
        {"source_url": "https://publisher-one.example/report",
         "source_role": source_role("https://publisher-one.example/report", [])},
        {"source_url": "https://publisher-two.example/report",
         "source_role": source_role("https://publisher-two.example/report", [])},
    ]
    assert distinct_independent_source_domain_count(records) == 0



def test_community_directory_is_not_an_independent_publisher():
    records = [{
        "source_url": "https://producthunt.com/products/example",
        "source_role": source_role("https://producthunt.com/products/example", []),
    }]
    assert records[0]["source_role"] == "community_directory"
    assert distinct_independent_source_domain_count(records) == 0
