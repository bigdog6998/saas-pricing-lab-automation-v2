from src.fact_checker import (
    verify_research_record,
    find_unsupported_numeric_claims,
    check_article_against_research,
)


def valid_record():
    return {
        "research": (
            "The Basic plan costs $10 per month. "
            "The Pro plan costs $20 per month. "
            "Both plans include customer support."
        ),
        "source_url": "https://example.com/pricing",
        "checked_at": "2026-12-04T12:00:00Z",
    }


def test_valid_research_record_passes():
    result = verify_research_record(valid_record())

    assert result["passed"] is True
    assert result["errors"] == []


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


def test_missing_checked_date_warns():
    record = valid_record()
    record["checked_at"] = ""

    result = verify_research_record(record)

    assert result["passed"] is True
    assert "Source verification date is missing." in result["warnings"]


def test_unsupported_numbers_are_flagged():
    article = "The plan costs $10 per month and includes 50 users."
    research = "The plan costs $10 per month."

    result = find_unsupported_numeric_claims(article, research)

    assert "50" in result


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

