Continued from
Automate AdSense Content Publishing (42)
Done
Great. At the top of the editor, find the filename/path field. It should currently say:

tests/tests/test_gemini_research.py

Change it to:

tests/test_gemini_research.py

Don't change the code. Tell me when you've changed the path, before committing.

This might also interest you.



It only allows me to change the file name not the others so it still shows three tests
That's okay. GitHub's mobile editor sometimes makes moving files difficult.

Let's use a safer method: create a new file in the correct folder, copy the test code into it, and only then remove the old copy. That way, we won't lose anything.

First, leave the editor without committing any changes. Go back to the tests folder and open the Add file menu.

Tell me when you see the option to create a new file.




import pytest

from src import gemini_research


class FakeResponse:
    text = "The official source lists a Starter plan."


class FakeClient:
    def __init__(self, api_key):
        self.api_key = api_key
        self.models = self
        self.closed = False
        self.received_prompt = None

    def generate_content(self, model, contents):
        self.received_prompt = contents
        return FakeResponse()

    def close(self):
        self.closed = True


def test_research_requires_api_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    with pytest.raises(RuntimeError, match="not configured"):
        gemini_research.research(
            "Research pricing",
            "Official pricing content",
        )


def test_research_rejects_empty_prompt(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    with pytest.raises(ValueError, match="prompt"):
        gemini_research.research(
            " ",
            "Official pricing content",
        )


def test_research_requires_source_content(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    with pytest.raises(ValueError, match="required"):
        gemini_research.research("Research pricing", "")


def test_research_rejects_non_text_source(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    with pytest.raises(ValueError, match="must be text"):
        gemini_research.research(
            "Research pricing",
            None,
        )


def test_research_rejects_oversized_source(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    with pytest.raises(ValueError, match="exceeds"):
        gemini_research.research(
            "Research pricing",
            "x" * 30001,
        )


def test_research_uses_gemini_and_closes_client(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "test-model")

    fake_client = FakeClient("test-key")

    monkeypatch.setattr(
        gemini_research.genai,
        "Client",
        lambda api_key: fake_client,
    )

    result = gemini_research.research(
        "Summarize the pricing plans.",
        "Starter plan costs $20 per month.",
    )

    assert result["research"] == "The official source lists a Starter plan."
    assert result["model"] == "test-model"
    assert result["source_content_length"] == len(
        "Starter plan costs $20 per month."
    )
    assert "Do not invent prices" in fake_client.received_prompt
    assert "Starter plan costs $20 per month." in fake_client.received_prompt
    assert fake_client.closed is True


def test_research_rejects_empty_gemini_response(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    class EmptyResponse:
        text = ""

    class EmptyClient(FakeClient):
        def generate_content(self, model, contents):
            return EmptyResponse()

    fake_client = EmptyClient("test-key")

    monkeypatch.setattr(
        gemini_research.genai,
        "Client",
        lambda api_key: fake_client,
    )

    with pytest.raises(RuntimeError, match="empty research response"):
        gemini_research.research(
            "Summarize pricing.",
            "Official pricing content.",
        )

    assert fake_client.closed is True
