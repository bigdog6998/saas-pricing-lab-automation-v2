import pytest


@pytest.fixture(autouse=True)
def isolate_gemini_usage_ledger(monkeypatch, tmp_path):
    ledger = tmp_path / "gemini_usage.json"
    ledger.write_text('{"version":1,"days":{},"months":{}}', encoding="utf-8")
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(ledger))

from src import gemini_research


class FakeResponse:
    text = "The official source lists a Starter plan."


class FakeClient:
    def __init__(self, api_key, **kwargs):
        self.api_key = api_key
        self.models = self
        self.closed = False
        self.received_prompt = None

    def count_tokens(self, model, contents):
        self.counted_prompt = contents
        return type("TokenCount", (), {"total_tokens": 1000})()

    def generate_content(self, model, contents, config=None):
        self.received_prompt = contents
        self.received_config = config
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
            "x" * (gemini_research.MAX_SOURCE_CONTENT_LENGTH + 1),
        )


def test_research_uses_gemini_and_closes_client(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "test-model")

    fake_client = FakeClient("test-key")

    monkeypatch.setattr(
        gemini_research.genai,
        "Client",
        lambda api_key, **kwargs: fake_client,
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
    assert "narrow, atomic factual proposition" in fake_client.received_prompt
    assert "rigorous cross-domain research analyst" in fake_client.received_prompt
    assert "EXACT-QUOTATION INTEGRITY — NON-NEGOTIABLE" in fake_client.received_prompt
    assert "copy the exact contiguous passage" in fake_client.received_prompt
    assert "Never quote from model memory" in fake_client.received_prompt
    assert "The deterministic verifier will reject any DIRECT quotation" in fake_client.received_prompt
    assert "The proposition must be no broader than the quotation" in fake_client.received_prompt
    assert "Do not invent prices" in fake_client.received_prompt
    assert "useful narrower article is supported" in fake_client.received_prompt
    assert "list broader unanswered questions as limitations" in fake_client.received_prompt
    assert "topic-adaptive minimum evidence floor" in fake_client.received_prompt
    assert "Apply the appended topic-adaptive minimum evidence floor exactly" in fake_client.received_prompt
    assert "require at least two successfully fetched" not in fake_client.received_prompt
    assert "Starter plan costs $20 per month." in fake_client.received_prompt
    assert fake_client.received_config.max_output_tokens == 12_288
    assert fake_client.received_config.thinking_config.thinking_level.value == "MEDIUM"
    assert fake_client.closed is True



def test_research_accepts_brief_within_expanded_size_ceiling(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "test-model")

    expected = "Verified source-backed finding. " * 1000
    class LargeResponse:
        text = expected

    class LargeClient(FakeClient):
        def generate_content(self, model, contents, config=None):
            return LargeResponse()

    fake_client = LargeClient("test-key")
    monkeypatch.setattr(
        gemini_research.genai,
        "Client",
        lambda api_key, **kwargs: fake_client,
    )

    result = gemini_research.research(
        "Prepare a concise evidence-based research brief.",
        "Official source content supports the finding.",
    )

    assert result["research"] == expected.strip()
    assert len(result["research"]) < gemini_research.MAX_RESEARCH_LENGTH
    assert fake_client.closed is True


def test_research_rejects_empty_gemini_response(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    class EmptyResponse:
        text = ""

    class EmptyClient(FakeClient):
        def generate_content(self, model, contents, config=None):
            return EmptyResponse()

    fake_client = EmptyClient("test-key")

    monkeypatch.setattr(
        gemini_research.genai,
        "Client",
        lambda api_key, **kwargs: fake_client,
    )

    with pytest.raises(RuntimeError, match="empty research response"):
        gemini_research.research(
            "Summarize pricing.",
            "Official pricing content.",
        )

    assert fake_client.closed is True



def test_readiness_recovery_uses_strict_plain_text_protocol(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "test-model")

    class ReadinessResponse:
        text = (
            "DECISION: READY\n"
            "CORE: What plans and prices are documented?\n"
            "GAPS: Independent market comparison is not covered."
        )

    class ReadinessClient(FakeClient):
        def generate_content(self, model, contents, config=None):
            self.received_prompt = contents
            self.received_config = config
            return ReadinessResponse()

    fake_client = ReadinessClient("test-key")
    monkeypatch.setattr(
        gemini_research.genai,
        "Client",
        lambda api_key, **kwargs: fake_client,
    )

    result = gemini_research.complete_research_readiness(
        "## Claim-Level Evidence Map\nClaim: Plans are documented.",
        "Official source: Starter costs $20 per month.",
    )

    assert "Decision: READY" in result
    assert "Core questions covered: What plans and prices are documented?" in result
    assert "Critical gaps: Independent market comparison is not covered." in result
    assert "Return exactly these three plain-text lines" in fake_client.received_prompt
    assert "Return ONLY valid JSON" not in fake_client.received_prompt
    assert fake_client.received_config.max_output_tokens == 1024
    assert fake_client.received_config.thinking_config.thinking_level.value == "MINIMAL"
    assert fake_client.received_config.response_schema is None
    assert fake_client.closed is True


def test_readiness_recovery_rejects_malformed_plain_text(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    class InvalidReadinessResponse:
        text = '{"decision": READY, "core": "plans"}'

    class InvalidReadinessClient(FakeClient):
        def generate_content(self, model, contents, config=None):
            return InvalidReadinessResponse()

    fake_client = InvalidReadinessClient("test-key")
    monkeypatch.setattr(
        gemini_research.genai,
        "Client",
        lambda api_key, **kwargs: fake_client,
    )

    with pytest.raises(ValueError, match="invalid research-readiness"):
        gemini_research.complete_research_readiness(
            "A source-backed research brief.",
            "Official source text.",
        )

    assert fake_client.closed is True


def test_targeted_quote_repair_receives_only_one_fetched_source(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    fake_client = FakeClient("test-key")
    monkeypatch.setattr(
        gemini_research.genai, "Client", lambda api_key, **kwargs: fake_client
    )
    prompts = []

    def fake_generate(client, prompt, primary_model, fallback_model, config=None, **kwargs):
        prompts.append(prompt)
        response = type("QuoteResponse", (), {
            "text": (
                "Claim: Annual subscriptions receive a 20% discount.\n"
                "Source URL: https://example.com/pricing\n"
                "Exact quotation: Annual subscriptions receive a 20% discount.\n"
                "Qualification: Applies to annual subscriptions only.\n"
                "Evidence status: DIRECT"
            )
        })()
        return response, primary_model

    monkeypatch.setattr(
        gemini_research, "generate_content_with_fallback", fake_generate
    )
    result = gemini_research.repair_claim_quote(
        "Annual subscriptions receive a 20% discount.",
        "https://example.com/pricing",
        "Annual plans get 20% off",
        "Annual subscriptions receive a 20% discount.",
    )
    assert "Annual subscriptions receive a 20% discount." in result["research"]
    assert "Annual subscriptions receive a 20% discount." in prompts[0]
    assert "full research brief" not in prompts[0].casefold()
    assert fake_client.closed is True


def test_targeted_quote_repair_rejects_source_text_above_30k(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    with pytest.raises(ValueError, match="exceeds its size limit"):
        gemini_research.repair_claim_quote(
            "A claim.",
            "https://example.com/pricing",
            "A rejected quote.",
            "x" * 30_001,
        )


def test_readiness_recovery_uses_compact_source_references_not_raw_page_content(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    fake_client = FakeClient("test-key")

    class ReadyResponse:
        text = (
            "DECISION: READY\n"
            "CORE: Pricing plans are documented.\n"
            "GAPS: Market comparison is not covered."
        )

    def generate_content(model, contents, config=None):
        fake_client.received_prompt = contents
        fake_client.received_config = config
        return ReadyResponse()

    fake_client.generate_content = generate_content
    monkeypatch.setattr(
        gemini_research.genai, "Client", lambda api_key, **kwargs: fake_client
    )
    gemini_research.complete_research_readiness(
        "A concise evidence-based research brief.",
        "https://example.com/pricing | role=vendor | checked=2026-12-20",
    )
    assert "https://example.com/pricing" in fake_client.received_prompt
    assert "raw page text" not in fake_client.received_prompt
    assert fake_client.closed is True
