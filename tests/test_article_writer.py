import pytest

from src import article_writer


class FakeResponse:
    text = (
        "# Best CRM Software\n\n"
        "A useful comparison article.\n\n"
        "## Pricing Considerations\n\n"
        "Compare plans, features, and billing terms."
    )


class FakeModels:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.model = None
        self.contents = None

    def generate_content(self, model, contents):
        self.model = model
        self.contents = contents

        if self.error:
            raise self.error

        return self.response


class FakeClient:
    def __init__(self, api_key, response=None, error=None):
        self.api_key = api_key
        self.models = FakeModels(response, error)
        self.closed = False

    def close(self):
        self.closed = True


def valid_research_record():
    return {
        "research": "Official research about CRM pricing.",
        "source_url": "https://example.com/pricing",
        "checked_at": "2026-12-05T12:00:00+00:00",
        "source_content": "Official CRM pricing details from the vendor website.",
        "source_content_length": len("Official CRM pricing details from the vendor website."),
    }


def setup_fake_client(monkeypatch, response=None, error=None):
    fake_client = FakeClient(
        "test-key",
        response=response or FakeResponse(),
        error=error,
    )

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(
        article_writer.genai,
        "Client",
        lambda api_key: fake_client,
    )

    return fake_client


def test_article_writer_returns_article_and_source(monkeypatch):
    fake_client = setup_fake_client(monkeypatch)

    result = article_writer.write_article(
        title="Best CRM Software",
        research_record=valid_research_record(),
        primary_keyword="best CRM software",
    )

    assert result["title"] == "Best CRM Software"
    assert result["primary_keyword"] == "best CRM software"
    assert result["article"] == FakeResponse.text
    assert result["source_url"] == "https://example.com/pricing"
    assert result["source_checked_at"] == "2026-12-05T12:00:00+00:00"
    assert result["word_count"] > 0
    assert result["model"] == "gemini-3.8-flash"
    assert "Official CRM pricing details from the vendor website." in fake_client.models.contents
    assert fake_client.closed is True


def test_article_writer_rejects_missing_research():
    record = valid_research_record()
    record["research"] = ""

    with pytest.raises(ValueError, match="Verified research"):
        article_writer.write_article(
            title="Best CRM Software",
            research_record=record,
            primary_keyword="best CRM software",
        )


def test_article_writer_rejects_invalid_source():
    record = valid_research_record()
    record["source_url"] = "http://example.com/pricing"

    with pytest.raises(ValueError, match="HTTPS source URL"):
        article_writer.write_article(
            title="Best CRM Software",
            research_record=record,
            primary_keyword="best CRM software",
        )


@pytest.mark.parametrize(
    "source_url",
    [
        "https://user:password@example.com/pricing",
        "https://example.com:8443/pricing",
        "https:///pricing",
        "https://",
        "https://example.com:invalid/pricing",
        "ftp://example.com/pricing",
        "javascript:alert(1)",
    ],
)
def test_article_writer_rejects_unsafe_source_urls(source_url):
    record = valid_research_record()
    record["source_url"] = source_url

    with pytest.raises(ValueError, match="HTTPS source URL"):
        article_writer.write_article(
            title="Best CRM Software",
            research_record=record,
            primary_keyword="best CRM software",
        )


@pytest.mark.parametrize(
    "checked_at",
    [
        "",
        123,
        None,
        "not-a-date",
    ],
)
def test_article_writer_rejects_invalid_verification_date(checked_at):
    record = valid_research_record()
    record["checked_at"] = checked_at

    with pytest.raises(ValueError, match="verification date"):
        article_writer.write_article(
            title="Best CRM Software",
            research_record=record,
            primary_keyword="best CRM software",
        )


def test_article_writer_rejects_invalid_word_target():
    with pytest.raises(ValueError, match="Word target"):
        article_writer.write_article(
            title="Best CRM Software",
            research_record=valid_research_record(),
            primary_keyword="best CRM software",
            word_target=100,
        )


def test_article_writer_requires_api_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        article_writer.write_article(
            title="Best CRM Software",
            research_record=valid_research_record(),
            primary_keyword="best CRM software",
        )


@pytest.mark.parametrize(
    "response_text",
    [
        "",
        "   \n  ",
        "Hello",
        "Just a few words without an article.",
    ],
)
def test_article_writer_rejects_non_article_responses(
    monkeypatch,
    response_text,
):
    fake_client = setup_fake_client(
        monkeypatch,
        response=type("Response", (), {"text": response_text})(),
    )

    with pytest.raises(RuntimeError, match="article"):
        article_writer.write_article(
            title="Best CRM Software",
            research_record=valid_research_record(),
            primary_keyword="best CRM software",
        )

    assert fake_client.closed is True


def test_article_writer_rejects_oversized_article(monkeypatch):
    oversized_text = (
        "# Best CRM Software\n\n"
        + ("Useful article content. " * 5000)
    )

    fake_client = setup_fake_client(
        monkeypatch,
        response=type("Response", (), {"text": oversized_text})(),
    )

    with pytest.raises(ValueError, match="allowed size"):
        article_writer.write_article(
            title="Best CRM Software",
            research_record=valid_research_record(),
            primary_keyword="best CRM software",
        )

    assert fake_client.closed is True


def test_article_writer_closes_client_when_generation_fails(monkeypatch):
    fake_client = setup_fake_client(
        monkeypatch,
        error=RuntimeError("Temporary test failure"),
    )

    with pytest.raises(RuntimeError, match="Temporary test failure"):
        article_writer.write_article(
            title="Best CRM Software",
            research_record=valid_research_record(),
            primary_keyword="best CRM software",
        )

    assert fake_client.closed is True





def test_article_writer_lists_every_verified_official_source(monkeypatch):
    fake_client = setup_fake_client(monkeypatch)
    record = valid_research_record()
    record["sources"] = [
        {
            "source_url": "https://example.com/pricing",
            "checked_at": "2026-12-05T12:00:00+00:00",
            "content": "Official pricing page.",
        },
        {
            "source_url": "https://example.com/features",
            "checked_at": "2026-12-05T12:05:00+00:00",
            "content": "Official feature comparison page.",
        },
    ]

    result = article_writer.write_article(
        title="Best CRM Software",
        research_record=record,
        primary_keyword="best CRM software",
    )

    assert result["source_urls"] == [
        "https://example.com/pricing",
        "https://example.com/features",
    ]
    assert "https://example.com/pricing" in fake_client.models.contents
    assert "https://example.com/features" in fake_client.models.contents


def test_production_article_gets_one_bounded_expansion_attempt(monkeypatch):
    fake_client = setup_fake_client(monkeypatch)
    expanded = (
        "# Best CRM Software\n\n"
        "## Introduction\n\n"
        + ("CRM software buyers should compare supported pricing details and practical requirements. " * 220)
        + "\n\n## Conclusion\n\nReview verified vendor information before deciding."
    )
    calls = []

    def fake_generate(client, prompt, primary_model, fallback_model):
        calls.append(prompt)
        if len(calls) == 1:
            return FakeResponse(), primary_model
        return type("Response", (), {"text": expanded})(), primary_model

    monkeypatch.setattr(
        article_writer,
        "generate_content_with_fallback",
        fake_generate,
    )

    result = article_writer.write_article(
        title="Best CRM Software",
        research_record=valid_research_record(),
        primary_keyword="best CRM software",
        word_target=2200,
    )

    assert len(calls) == 2
    assert "at least 2000" in calls[1]
    assert "words" in calls[1]
    assert result["word_count"] >= 2000
    assert fake_client.closed is True


def test_production_article_stops_after_one_failed_expansion(monkeypatch):
    fake_client = setup_fake_client(monkeypatch)

    with pytest.raises(RuntimeError, match="after one expansion attempt"):
        article_writer.write_article(
            title="Best CRM Software",
            research_record=valid_research_record(),
            primary_keyword="best CRM software",
            word_target=2200,
        )

    assert fake_client.closed is True


def test_bounded_500_word_article_gets_one_expansion_attempt(monkeypatch):
    fake_client = setup_fake_client(monkeypatch)
    expanded = (
        "# HubSpot Pricing\\n\\n"
        "## Introduction\\n\\n"
        + ("Buyers should review documented plan details and compare their requirements carefully. " * 75)
        + "\\n\\n## Pricing Considerations\\n\\n"
        + ("Review the official billing terms and confirm which limits apply. " * 15)
        + "\\n\\n## Conclusion\\n\\n"
        + "Use the verified vendor information to guide the final decision."
    )
    calls = []

    def fake_generate(client, prompt, primary_model, fallback_model):
        calls.append(prompt)
        if len(calls) == 1:
            return FakeResponse(), primary_model
        return type("Response", (), {"text": expanded})(), primary_model

    monkeypatch.setattr(
        article_writer,
        "generate_content_with_fallback",
        fake_generate,
    )

    result = article_writer.write_article(
        title="HubSpot Pricing",
        research_record=valid_research_record(),
        primary_keyword="HubSpot pricing",
        word_target=500,
    )

    assert len(calls) == 2
    assert "at least 500" in calls[1]
    assert result["word_count"] >= 500
    assert fake_client.closed is True
