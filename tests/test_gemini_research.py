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
    assert "DEEP-DOMAIN EXPERT STANDARD — APPLY TO EVERY SUBJECT" in fake_client.received_prompt
    assert "EXACT-QUOTATION INTEGRITY — NON-NEGOTIABLE" in fake_client.received_prompt
    assert "Copy one contiguous passage directly from that text" in fake_client.received_prompt
    assert "Never quote from model memory" in fake_client.received_prompt
    assert "The deterministic verifier will reject any DIRECT quotation" in fake_client.received_prompt
    assert "The proposition must be no broader than the quotation" in fake_client.received_prompt
    assert "Do not invent prices" in fake_client.received_prompt
    assert "narrow the article's scope to those supported questions" in fake_client.received_prompt
    assert "Do not treat every unanswered sub-question as a critical blocker" in fake_client.received_prompt
    assert "topic-adaptive research policy" in fake_client.received_prompt
    assert "Apply that stated minimum evidence floor exactly" in " ".join(fake_client.received_prompt.split())
    assert "require at least two successfully fetched" not in fake_client.received_prompt
    assert "Starter plan costs $20 per month." in fake_client.received_prompt
    assert fake_client.closed is True



def test_research_accepts_brief_within_expanded_size_ceiling(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "test-model")

    expected = "Verified source-backed finding. " * 2500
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
    assert "\\n" not in result
    assert "\nDecision: READY\n" in result
    assert "Core questions covered: What plans and prices are documented?" in result
    assert "Critical gaps: Independent market comparison is not covered." in result
    assert "Return exactly one JSON object" in fake_client.received_prompt
    assert "EXISTING RESEARCH BRIEF:" in fake_client.received_prompt
    assert "FETCHED OFFICIAL SOURCE TEXT:" not in fake_client.received_prompt
    assert "Official source: Starter costs $20 per month." not in fake_client.received_prompt
    assert fake_client.received_config.max_output_tokens == 350
    assert fake_client.received_config.response_mime_type == "application/json"
    assert fake_client.received_config.response_schema is not None
    assert fake_client.closed is True


def test_readiness_recovery_receives_mandatory_pipeline_contract(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    from src.pipeline_contract import build_pipeline_contract

    contract = build_pipeline_contract(
        "SaaS pricing overview",
        "Research documented SaaS pricing and plan details.",
    )

    class ReadinessClient(FakeClient):
        def generate_content(self, model, contents, config=None):
            self.received_prompt = contents
            return type("Response", (), {
                "text": (
                    "DECISION: READY\n"
                    "CORE: Published plan and pricing details.\n"
                    "GAPS: Contract-specific enterprise terms."
                )
            })()

    fake_client = ReadinessClient("test-key")
    monkeypatch.setattr(
        gemini_research.genai,
        "Client",
        lambda api_key, **kwargs: fake_client,
    )

    result = gemini_research.complete_research_readiness(
        "## Source-Based Findings\nVerified pricing facts.",
        "Fetched source text is not copied into this prompt.",
        pipeline_contract=contract,
    )

    assert "Decision: READY" in result
    assert contract["contract_id"] in fake_client.received_prompt
    assert "Stage: research_readiness" in fake_client.received_prompt
    assert "Return exactly one JSON object" in fake_client.received_prompt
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



def test_missing_evidence_sections_are_recovered_before_readiness(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    class RecoveryResponse:
        text = (
            "## Features and Limitations\n"
            "The supplied sources document the listed features; no additional "
            "limitations are stated.\n"
            "## Missing Information\n"
            "The sources do not state contract-specific enterprise terms.\n"
            "## Conflicting Information\n"
            "No conflicting statements were identified in the supplied evidence.\n"
            "## General Observations\n"
            "The documented plans can be compared using the published terms."
        )

    fake_client = FakeClient("test-key")
    monkeypatch.setattr(
        gemini_research.genai,
        "Client",
        lambda api_key, **kwargs: fake_client,
    )
    monkeypatch.setattr(
        gemini_research,
        "generate_content_with_fallback",
        lambda *args, **kwargs: (RecoveryResponse(), "gemini-test"),
    )

    original = (
        "## Source-Based Findings\nVerified source-backed findings.\n"
        "## Pricing and Plans\nVerified pricing.\n"
        "## Research Readiness\nDecision: READY\n"
        "Core questions covered: plan pricing\nCritical gaps: none"
    )
    result = gemini_research.complete_missing_evidence_sections(
        original,
        "Fetched source evidence.",
    )

    assert result.index("## Features and Limitations") < result.index("## Research Readiness")
    assert result.index("## Missing Information") < result.index("## Research Readiness")
    assert result.index("## Conflicting Information") < result.index("## Research Readiness")
    assert result.index("## General Observations") < result.index("## Research Readiness")
    assert "Verified pricing." in result
    assert fake_client.closed is True


def test_missing_evidence_section_recovery_skips_complete_brief(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    complete = (
        "## Features and Limitations\nFeatures.\n"
        "## Missing Information\nNot stated.\n"
        "## Conflicting Information\nNo conflicts identified.\n"
        "## General Observations\nEvidence-based observation."
    )
    assert gemini_research.complete_missing_evidence_sections(
        complete,
        "Fetched source evidence.",
    ) == complete


def test_missing_evidence_section_recovery_rejects_incomplete_model_output(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    class IncompleteResponse:
        text = "## Features and Limitations\nSupported features only."

    fake_client = FakeClient("test-key")
    monkeypatch.setattr(
        gemini_research.genai,
        "Client",
        lambda api_key, **kwargs: fake_client,
    )
    monkeypatch.setattr(
        gemini_research,
        "generate_content_with_fallback",
        lambda *args, **kwargs: (IncompleteResponse(), "gemini-test"),
    )

    with pytest.raises(ValueError, match="every missing research section"):
        gemini_research.complete_missing_evidence_sections(
            "## Source-Based Findings\nEvidence.",
            "Fetched source evidence.",
        )
    assert fake_client.closed is True
