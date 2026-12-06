import pytest

from src import article_writer


class FakeResponse:
    text = "# Best CRM Software\n\nA useful comparison article."


class FakeModels:
    def generate_content(self, model, contents):
        self.model = model
        self.contents = contents
        return FakeResponse()


class FakeClient:
    def __init__(self, api_key):
        self.api_key = api_key
        self.models = FakeModels()
        self.closed = False

    def close(self):
        self.closed = True


def valid_research_record():
    return {
        "research": "Official research about CRM pricing.",
        "source_url": "https://example.com/pricing",
        "checked_at": "2026-12-05T12:00:00+00:00",
    }


def setup_fake_client(monkeypatch):
    fake_client = FakeClient("test-key")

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
    assert result["word_count"] > 0
    assert result["model"] == "gemini-3.8-flash"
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

    with pytest.raises(ValueError):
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

