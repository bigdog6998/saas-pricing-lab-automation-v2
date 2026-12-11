from src.fact_checker import (
    _claim_contexts,
    find_unsupported_numeric_claims,
    find_unsupported_claim_phrases,
)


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



def test_numeric_diagnostic_reports_line_and_short_context():
    article = "# Pricing\n\nThe plan includes 10 user seats."
    contexts = _claim_contexts(article, ["10"])
    assert len(contexts) == 1
    assert contexts[0].startswith("line 3:")
    assert "10 user seats" in contexts[0]


def test_claim_diagnostic_reports_unsupported_phrase_context_case_insensitively():
    article = "# Features\n\nThis tier includes API Access for every user."
    claims = find_unsupported_claim_phrases(article, "The tier includes reports.")
    contexts = _claim_contexts(article, claims, case_insensitive=True)
    assert len(contexts) == 1
    assert contexts[0].startswith("line 3:")
    assert "API Access" in contexts[0]


def test_claim_contexts_skip_headings_and_cap_excerpt_length():
    article = "## 10 features\n\n" + ("A" * 220) + " 10 users."
    contexts = _claim_contexts(article, ["10"])
    assert len(contexts) == 1
    assert contexts[0].startswith("line 3:")
    assert len(contexts[0]) <= 205



def test_exact_recorded_verification_date_is_not_mistaken_for_vendor_fact():
    article = """# Pricing

* **Verification Date:** 2026-12-10

The plan includes 10 user seats.
"""
    research = "The plan includes 10 user seats."

    assert find_unsupported_numeric_claims(
        article,
        research,
        trusted_verification_dates=["2026-12-10T11:00:00+00:00"],
    ) == []


def test_unrecorded_verification_date_still_requires_evidence():
    article = """# Pricing

* **Verification Date:** 2026-12-11
"""
    research = "The vendor publishes plan terms."

    assert find_unsupported_numeric_claims(
        article,
        research,
        trusted_verification_dates=["2026-12-10T11:00:00+00:00"],
    ) == ["11", "12", "2026"]


def test_extra_claim_on_verification_date_line_is_not_exempted():
    article = """# Pricing

* **Verification Date:** 2026-12-10; includes 500 seats
"""
    research = "The vendor publishes plan terms."

    assert find_unsupported_numeric_claims(
        article,
        research,
        trusted_verification_dates=["2026-12-10T11:00:00+00:00"],
    ) == ["10", "12", "2026", "500"]
