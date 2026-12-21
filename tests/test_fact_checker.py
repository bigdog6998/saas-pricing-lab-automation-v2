import pytest

from src.fact_checker import (
    verify_research_record,
    find_unsupported_numeric_claims,
    check_article_against_research,
)


def valid_record():
    return {
        "topic_id": "crm-pricing",
        "prompt": "Research official CRM pricing.",
        "research": (
            "## Source-Based Findings\\nVerified pricing facts.\\n"
            "## Pricing and Plans\\nThe Basic plan costs $10 per month. "
            "The Pro plan costs $20 per month.\\n"
            "## Features and Limitations\\nBoth plans include customer support.\\n"
            "## Missing Information\\nNo additional details stated.\\n"
            "## Conflicting Information\\nNo conflicts found.\\n"
            "## General Observations\\nCompare plans before choosing."
        ),
        "source_url": "https://example.com/pricing",
        "checked_at": "2026-12-04T12:00:00Z",
        "model": "test-model",
        "source_content": "The Basic plan costs $10 per month. The Pro plan costs $20 per month. Both plans include customer support.",
        "source_content_length": len("The Basic plan costs $10 per month. The Pro plan costs $20 per month. Both plans include customer support."),
    }


def test_valid_research_record_passes():
    result = verify_research_record(valid_record())

    assert result["passed"] is True
    assert result["errors"] == []


def test_boolean_source_content_length_is_rejected():
    record = valid_record()
    record["source_content"] = "x"
    record["source_content_length"] = True

    result = verify_research_record(record)

    assert result["passed"] is False
    assert "Original official source evidence is missing or invalid." in result["errors"]


def test_missing_research_fails():
    record = valid_record()
    record["research"] = ""

    result = verify_research_record(record)

    assert result["passed"] is False
    assert "Research content is missing." in result["errors"]


def test_missing_source_url_fails():
    record = valid_record()
    record["source_url"] = ""

    result = verify_research_record(record)

    assert result["passed"] is False
    assert "Source URL is missing." in result["errors"]


def test_non_https_source_fails():
    record = valid_record()
    record["source_url"] = "http://example.com/pricing"

    result = verify_research_record(record)

    assert result["passed"] is False
    assert "Source URL must be a valid HTTPS address." in result["errors"]


def test_malformed_source_url_fails():
    record = valid_record()
    record["source_url"] = "not-a-valid-url"

    result = verify_research_record(record)

    assert result["passed"] is False
    assert "Source URL must be a valid HTTPS address." in result["errors"]


def test_source_url_with_credentials_fails():
    record = valid_record()
    record["source_url"] = "https://user:password@example.com/pricing"

    result = verify_research_record(record)

    assert result["passed"] is False
    assert "Source URL must be a valid HTTPS address." in result["errors"]


def test_missing_checked_date_warns():
    record = valid_record()
    record["checked_at"] = ""

    result = verify_research_record(record)

    assert result["passed"] is True
    assert "Source verification date is missing." in result["warnings"]


def test_non_dictionary_record_fails():
    result = verify_research_record(None)

    assert result["passed"] is False
    assert "Research record must be a dictionary." in result["errors"]


def test_unsupported_numbers_are_flagged():
    article = "The plan costs $10 per month and includes 50 users."
    research = "The plan costs $10 per month."

    result = find_unsupported_numeric_claims(article, research)

    assert "50" in result


def test_numbered_list_markers_are_not_treated_as_factual_numbers():
    article = """# CRM Guide

## Steps to compare plans

1. Review the official pricing page.
2. Compare the listed features.
3. Check the billing terms.

## Conclusion

Choose based on documented needs.
"""
    research = "The vendor publishes pricing and feature information."

    result = find_unsupported_numeric_claims(article, research)

    assert result == []


def test_numbered_heading_marker_is_not_treated_as_factual_number():
    article = """# CRM Guide

## 2. Pricing overview

Compare the documented plans and billing terms.
"""
    research = "The vendor publishes pricing and billing terms."

    result = find_unsupported_numeric_claims(article, research)

    assert result == []


def test_factual_number_inside_numbered_list_still_requires_evidence():
    article = """# CRM Guide

1. The plan includes 50 users.
"""
    research = "The vendor publishes pricing and feature information."

    result = find_unsupported_numeric_claims(article, research)

    assert "50" in result


def test_unsupported_decimal_is_flagged():
    article = "The product has a 99.9% uptime guarantee."
    research = "The product has a 99% uptime guarantee."

    result = find_unsupported_numeric_claims(article, research)

    assert "99.9%" in result


def test_unsupported_percentage_is_flagged():
    article = "The company offers a 25% discount."
    research = "The company offers a 10% discount."

    result = find_unsupported_numeric_claims(article, research)

    assert "25%" in result


def test_article_check_fails_on_unsupported_numbers():
    article = "The plan costs $10 per month and includes 50 users."

    result = check_article_against_research(
        article,
        valid_record(),
    )

    assert result["passed"] is False
    assert "50" in result["unsupported_numbers"]
    assert any(
        "Unverified numbers require review" in error
        for error in result["errors"]
    )


def test_empty_article_fails():
    result = check_article_against_research("", valid_record())

    assert result["passed"] is False
    assert "Article content is empty." in result["errors"]


def test_non_string_article_fails():
    result = check_article_against_research(123, valid_record())

    assert result["passed"] is False
    assert "Article content is empty." in result["errors"]


@pytest.mark.parametrize(
    "source_url",
    [
        "ftp://example.com/pricing",
        "https://",
        "https://example.com:8080/pricing",
        "https://user@example.com/pricing",
        "https://127.0.0.1/pricing",
        "https://10.0.0.1/pricing",
        "https://[::1]/pricing",
        "https://localhost/pricing",
    ],
)
def test_invalid_source_variations_fail(source_url):
    record = valid_record()
    record["source_url"] = source_url

    result = verify_research_record(record)

    assert result["passed"] is False
    assert "Source URL must be a valid HTTPS address." in result["errors"]


@pytest.mark.parametrize(
    "checked_at",
    [
        "not-a-date",
        "2026-12-04T12:00:00",
        "2026-99-99T99:99:99Z",
    ],
)
def test_malformed_verification_dates_warn(checked_at):
    record = valid_record()
    record["checked_at"] = checked_at

    result = verify_research_record(record)

    assert result["passed"] is False
    assert result["warnings"]


def test_non_string_research_fails():
    record = valid_record()
    record["research"] = 123

    result = verify_research_record(record)

    assert result["passed"] is False


def test_non_string_source_url_fails():
    record = valid_record()
    record["source_url"] = 123

    result = verify_research_record(record)

    assert result["passed"] is False


def test_non_string_verification_date_is_handled():
    record = valid_record()
    record["checked_at"] = 123

    result = verify_research_record(record)

    assert result["passed"] is False


def test_research_with_only_whitespace_fails():
    record = valid_record()
    record["research"] = "   \n\t  "

    result = verify_research_record(record)

    assert result["passed"] is False
    assert "Research content is missing." in result["errors"]




def test_missing_original_source_evidence_fails_closed():
    record = valid_record()
    record.pop("source_content")
    record.pop("source_content_length")

    result = check_article_against_research(
        "The plan costs $10 per month.",
        record,
    )

    assert result["passed"] is False
    assert "Original official source evidence is missing or invalid." in result["errors"]


def test_numeric_claims_are_checked_against_original_source_not_summary():
    record = valid_record()
    record["research"] += " The plan supports 500 users."
    article = "The plan supports 500 users."

    result = check_article_against_research(article, record)

    assert result["passed"] is False
    assert "500" in result["unsupported_numbers"]


def test_evidence_sections_are_checked_in_structured_research_not_source_page():
    record = valid_record()
    record["source_content"] = (
        "The Basic plan costs $10 per month."
    )
    record["source_content_length"] = len(record["source_content"])
    record["research"] = """## Source-Based Findings
Verified findings.

## Pricing and Plans
Plan information.

## Features and Limitations
Feature information.

## Missing Information
Not stated.

## Conflicting Information
None found.

## General Observations
General context.
"""

    result = check_article_against_research(
        "The plan is available to teams.",
        record,
    )

    assert result["missing_evidence_sections"] == []
    assert result["passed"] is True


def test_missing_research_sections_are_reported_from_research_summary():
    record = valid_record()
    record["source_content"] = (
        "## Source-Based Findings\n"
        "## Pricing and Plans\n"
        "## Features and Limitations\n"
        "## Missing Information\n"
        "## Conflicting Information\n"
        "## General Observations"
    )
    record["source_content_length"] = len(record["source_content"])
    record["research"] = "A short unstructured summary without required sections."

    result = check_article_against_research(
        "The plan is available to teams.",
        record,
    )

    assert "Pricing and Plans" in result["missing_evidence_sections"]
    assert result["passed"] is False
    assert any(
        "required evidence sections" in error
        for error in result["errors"]
    )




def test_editorial_reference_to_price_lock_guarantees_is_not_a_vendor_claim():
    from src.fact_checker import find_unsupported_claim_phrases

    article = (
        "Review auto-renewal clauses, price-lock guarantees, and data-export "
        "policies prior to signing."
    )
    assert find_unsupported_claim_phrases(article, "The vendor publishes its pricing terms.") == []


def test_asserted_vendor_guarantee_still_requires_research_evidence():
    from src.fact_checker import find_unsupported_claim_phrases

    article = "The vendor guarantees a price lock for annual contracts."
    assert find_unsupported_claim_phrases(article, "The vendor publishes annual plans.") == ["guarantees"]


def test_verified_vendor_guarantee_phrase_is_not_flagged():
    from src.fact_checker import find_unsupported_claim_phrases

    article = "The vendor guarantees a price lock for annual contracts."
    research = "The vendor guarantees a price lock for annual contracts."
    assert find_unsupported_claim_phrases(article, research) == []


def test_reader_advice_about_security_and_compliance_terms_is_not_a_vendor_claim():
    from src.fact_checker import find_unsupported_claim_phrases

    article = (
        "Review GDPR requirements and ask vendors about SSO before choosing "
        "a provider."
    )
    assert find_unsupported_claim_phrases(article, "The vendor publishes product documentation.") == []


def test_vendor_feature_assertion_inside_advice_line_is_still_screened():
    from src.fact_checker import find_unsupported_claim_phrases

    article = "Review this carefully: the vendor includes SSO on every plan."
    assert find_unsupported_claim_phrases(article, "The vendor publishes product documentation.") == ["SSO"]

def test_research_record_accepts_research_over_30k_when_within_pipeline_limit():
    record = valid_record()
    record["research"] = (
        record["research"] + "\\n\\n" + ("Verified source-backed research. " * 1200)
    )

    result = verify_research_record(record)

    assert len(record["research"]) > 30000
    assert len(record["research"]) <= 100000
    assert result["passed"] is True
    assert result["errors"] == []


def test_research_record_accepts_combined_source_evidence_over_30k():
    record = valid_record()
    record["source_content"] = (
        "The Basic plan costs $10 per month. " + ("official evidence " * 3000)
    )
    record["source_content_length"] = len(record["source_content"])

    result = verify_research_record(record)

    assert result["passed"] is True
    assert result["errors"] == []
