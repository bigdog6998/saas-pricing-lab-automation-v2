from src.fact_checker import find_unsupported_numeric_claims


def test_number_in_descriptive_heading_is_not_mistaken_for_vendor_fact():
    article = """# HubSpot Pricing

## 10 things to check before choosing a plan

Compare the published plan terms and verify details on the official page.
"""
    research = "The vendor publishes plan terms and pricing details."

    assert find_unsupported_numeric_claims(article, research) == []


def test_unsupported_numeric_claim_in_prose_still_blocks():
    article = """# HubSpot Pricing

## Plan limits

The plan includes 10 user seats.
"""
    research = "The vendor publishes plan terms and pricing details."

    assert find_unsupported_numeric_claims(article, research) == ["10"]


def test_supported_price_and_percentage_are_not_flagged():
    article = """# Pricing

The plan costs $10 per month and offers a 20% discount.
"""
    research = "The plan costs $10 per month and offers a 20% discount."

    assert find_unsupported_numeric_claims(article, research) == []


def test_unsupported_currency_and_percentage_still_flagged():
    article = """# Pricing

The plan costs $15 per month and offers a 25% discount.
"""
    research = "The plan costs $10 per month and offers a 20% discount."

    assert find_unsupported_numeric_claims(article, research) == ["15", "25%"]


def test_urls_with_numeric_identifiers_do_not_create_false_claims():
    article = """# Source

See https://example.com/plans/10 for current plan details.
"""
    research = "The vendor publishes current plan details."

    assert find_unsupported_numeric_claims(article, research) == []
