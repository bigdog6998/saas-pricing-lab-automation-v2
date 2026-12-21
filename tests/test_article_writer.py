import ast
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolate_gemini_usage_ledger(monkeypatch, tmp_path):
    ledger = tmp_path / "gemini_usage.json"
    ledger.write_text('{"version":1,"days":{},"months":{}}', encoding="utf-8")
    monkeypatch.setenv("GEMINI_USAGE_PATH", str(ledger))

from src import article_writer
from src.pipeline_contract import build_pipeline_contract
from src.research_policy import build_research_policy
from src.research_guardrails import evaluate_research_sources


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
        self.config = None

    def generate_content(self, model, contents, config=None):
        self.model = model
        self.contents = contents
        self.config = config

        if self.error:
            raise self.error

        return self.response


class FakeClient:
    def __init__(self, api_key, response=None, error=None, **kwargs):
        self.api_key = api_key
        self.models = FakeModels(response, error)
        self.closed = False

    def close(self):
        self.closed = True


def valid_research_record(word_target=2200):
    title = "Best CRM Software"
    prompt = "Research official CRM pricing."
    source_url = "https://example.com/pricing"
    checked_at = "2026-12-05T12:00:00+00:00"
    source_content = (
        "Official CRM pricing details from the vendor website. "
        "RAW_SOURCE_PAGE_SENTINEL."
    )
    source_record = {
        "source_url": source_url,
        "requested_source_url": source_url,
        "checked_at": checked_at,
        "content": source_content,
    }
    record = {
        "title": title,
        "prompt": prompt,
        "research": "Official research about CRM pricing.",
        "source_url": source_url,
        "checked_at": checked_at,
        "source_content": source_content,
        "source_content_length": len(source_content),
        "sources": [source_record],
        "vendor_domains": [],
        "research_policy": build_research_policy(title=title, prompt=prompt),
        "claim_evidence_map": [{
            "claim": "Official CRM pricing details are available.",
            "source_url": source_url,
            "quote": "Official CRM pricing details from the vendor website.",
            "qualification": "The source does not specify individual prices.",
            "evidence_status": "DIRECT",
        }],
    }
    record["source_quality_audit"] = evaluate_research_sources(record)
    record["pipeline_contract"] = build_pipeline_contract(
        title, prompt, word_target=word_target
    )
    return record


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
        lambda api_key, **kwargs: fake_client,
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
    assert result["model"] == "gemini-4-carbon"
    assert fake_client.models.config.max_output_tokens == 32768
    assert fake_client.models.config.thinking_config.thinking_level.value == "HIGH"
    assert "Official CRM pricing details from the vendor website." in fake_client.models.contents  # validated ledger excerpt
    assert "RAW_SOURCE_PAGE_SENTINEL" not in fake_client.models.contents
    assert fake_client.closed is True



def test_article_writer_removes_delimiters_from_source_quote_missing_from_direct_ledger(monkeypatch):
    fake_client = setup_fake_client(monkeypatch)
    record = valid_research_record()
    record["source_content"] += " Another statement."
    record["source_content_length"] = len(record["source_content"])
    invalid_article = (
        "# Best CRM Software\n\n"
        "A useful comparison article.\n\n"
        "## Pricing Considerations\n\n"
        "“Another statement.” [Source 1](https://example.com/pricing)"
    )
    corrected_article = (
        "# Best CRM Software\n\n"
        "A useful comparison article.\n\n"
        "## Pricing Considerations\n\n"
        "The vendor provides pricing details for evaluation. "
        "[Source 1](https://example.com/pricing)"
    )
    responses = [
        type("Response", (), {"text": invalid_article})(),
        type("Response", (), {"text": corrected_article})(),
    ]
    prompts = []

    def fake_generate(client, prompt, primary_model, fallback_model, config=None, **kwargs):
        prompts.append(prompt)
        return responses.pop(0), primary_model

    monkeypatch.setattr(
        article_writer,
        "generate_content_with_fallback",
        fake_generate,
    )

    result = article_writer.write_article(
        title="Best CRM Software",
        research_record=record,
        primary_keyword="best CRM software",
    )

    assert result["article"] == invalid_article.replace("“Another statement.”", "Another statement.")
    assert len(prompts) == 1
    assert "MANDATORY QUOTATION CORRECTION" not in prompts[0]
    assert fake_client.closed is True



def test_article_writer_does_not_run_a_second_full_article_generation_for_quote_issues(monkeypatch):
    fake_client = setup_fake_client(monkeypatch)
    invalid = FakeResponse()
    invalid.text = invalid.text + '\\n\\nThe vendor says, “A fabricated quotation that is not in the source.” [Source](https://example.com/pricing)'
    corrected = FakeResponse()
    responses = [invalid, corrected]
    prompts = []
    def fake_generate(client, prompt, primary_model, fallback_model, config=None, **kwargs):
        prompts.append(prompt)
        return responses.pop(0), primary_model
    monkeypatch.setattr(article_writer, "generate_content_with_fallback", fake_generate)
    result = article_writer.write_article(
        title="Best CRM Software",
        research_record=valid_research_record(),
        primary_keyword="best CRM software",
    )
    expected = invalid.text.replace("“", "").replace("”", "")
    assert result["article"] == expected
    assert len(prompts) == 1
    assert "MANDATORY NO-QUOTATION CORRECTION" not in prompts[0]
    assert "A fabricated quotation that is not in the source." in result["article"]
    assert "“" not in result["article"] and "”" not in result["article"]
    assert fake_client.closed is True



def test_article_writer_fails_closed_instead_of_rewriting_after_quote_validation_error(monkeypatch):
    fake_client = setup_fake_client(monkeypatch)
    calls = []

    def fake_generate(client, prompt, primary_model, fallback_model, config=None, **kwargs):
        calls.append(prompt)
        return FakeResponse(), primary_model

    monkeypatch.setattr(article_writer, "generate_content_with_fallback", fake_generate)
    monkeypatch.setattr(
        article_writer,
        "validate_published_quotations",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            ValueError("simulated quotation validation failure")
        ),
    )

    with pytest.raises(ValueError, match="simulated quotation validation failure"):
        article_writer.write_article(
            title="Best CRM Software",
            research_record=valid_research_record(),
            primary_keyword="best CRM software",
        )

    assert len(calls) == 1
    assert fake_client.closed is True



def test_article_writer_rejects_non_direct_claim_from_unknown_source(monkeypatch):
    record = valid_research_record()
    record["claim_evidence_map"].append({
        "claim": "An unverified competitor comparison.",
        "source_url": "https://unlisted.example/review",
        "quote": "",
        "qualification": "Insufficient evidence.",
        "evidence_status": "AMBIGUOUS",
    })
    fake_client = setup_fake_client(monkeypatch)

    with pytest.raises(ValueError, match="outside the fetched source inventory"):
        article_writer.write_article(
            title="Best CRM Software",
            research_record=record,
            primary_keyword="best CRM software",
        )

    assert fake_client.models.contents is None
    assert fake_client.closed is False


def test_article_writer_includes_validated_claim_ledger_in_prompt(monkeypatch):
    fake_client = setup_fake_client(monkeypatch)
    result = article_writer.write_article(
        title="Best CRM Software",
        research_record=valid_research_record(),
        primary_keyword="best CRM software",
    )
    prompt = fake_client.models.contents
    assert "SHARED QUOTATION-INTEGRITY CONTRACT" in prompt
    assert "main drafting writer must not invent, introduce, or reproduce direct" in prompt
    assert "Ledger excerpts are internal evidence" in prompt
    assert "It should explain supported information in original wording" in prompt
    assert prompt.index("SHARED QUOTATION-INTEGRITY CONTRACT") < prompt.index(
        "EXPERT-LEVEL COMPREHENSION STANDARD"
    )
    assert "MANDATORY PIPELINE CONTRACT — STRICT REQUIREMENTS" in prompt
    assert "HANDOFF REQUIREMENT" in prompt
    assert "Contract ID:" in prompt
    assert "VALIDATED CLAIM-LEVEL EVIDENCE LEDGER" in prompt
    assert "LEDGER-FIRST DRAFTING RULES" in prompt
    assert "AdSense-only publication" in prompt
    assert "Do not include affiliate" in prompt
    assert "commission-tracking links" in prompt
    assert "Official CRM pricing details are available." in prompt
    assert "AMBIGUOUS, CONFLICTING, and ABSENT entries are not evidence" in prompt
    assert result["article"] == FakeResponse.text



def test_unapproved_verbatim_quote_marks_are_removed_without_changing_words():
    source_text = (
        "Official CRM pricing details from the vendor website. "
        "Retention is 88% on annual plans and 76% on monthly ones."
    )
    article = (
        'The source describes “Retention is 88% on annual plans and 76% on monthly ones.” '
        '[Source](https://example.com/pricing).'
    )
    repaired = article_writer.remove_unapproved_quote_marks(
        article,
        [{"source_url": "https://example.com/pricing", "content": source_text}],
        [{
            "source_url": "https://example.com/pricing",
            "quote": "Official CRM pricing details from the vendor website.",
            "evidence_status": "DIRECT",
        }],
    )
    assert repaired == (
        "The source describes Retention is 88% on annual plans and 76% on monthly ones. "
        "[Source](https://example.com/pricing)."
    )
    # Removing delimiters is not a waiver: the normal quote validator still
    # accepts only the remaining direct-ledger quotations.
    article_writer.validate_published_quotations(
        repaired,
        [{"source_url": "https://example.com/pricing", "content": source_text}],
        [{
            "source_url": "https://example.com/pricing",
            "quote": "Official CRM pricing details from the vendor website.",
            "evidence_status": "DIRECT",
        }],
    )


def test_unapproved_quote_repair_preserves_exact_direct_ledger_quotes():
    quote = "Official CRM pricing details from the vendor website."
    article = f'The vendor states “{quote}” [Source](https://example.com/pricing).'
    repaired = article_writer.remove_unapproved_quote_marks(
        article,
        [{"source_url": "https://example.com/pricing", "content": quote}],
        [{
            "source_url": "https://example.com/pricing",
            "quote": quote,
            "evidence_status": "DIRECT",
        }],
    )
    assert repaired == article


def test_unapproved_quote_repair_does_not_hide_fabricated_quotations():
    fabricated = "A fabricated quotation that is not in the source."
    article = f'The vendor says “{fabricated}” [Source](https://example.com/pricing).'
    repaired = article_writer.remove_unapproved_quote_marks(
        article,
        [{
            "source_url": "https://example.com/pricing",
            "content": "Official CRM pricing details from the vendor website.",
        }],
        [{
            "source_url": "https://example.com/pricing",
            "quote": "Official CRM pricing details from the vendor website.",
            "evidence_status": "DIRECT",
        }],
    )
    assert repaired == article
    with pytest.raises(
        article_writer.PublishedQuotationLedgerMismatchError,
        match="not_found_in_fetched_source",
    ):
        article_writer.validate_published_quotations(
            repaired,
            [{
                "source_url": "https://example.com/pricing",
                "content": "Official CRM pricing details from the vendor website.",
            }],
            [{
                "source_url": "https://example.com/pricing",
                "quote": "Official CRM pricing details from the vendor website.",
                "evidence_status": "DIRECT",
            }],
        )


def test_article_writer_accepts_verbatim_quote_with_matching_source_link():
    quote = "Official CRM pricing details from the vendor website."
    article = f'The vendor states, "{quote}" [Source: official pricing page](https://example.com/pricing).'
    sources = [{
        "source_url": "https://example.com/pricing",
        "content": "Official CRM pricing details from the vendor website.",
    }]
    article_writer.validate_published_quotations(
        article, sources, [{
            "claim": "Official CRM pricing details are available.",
            "source_url": "https://example.com/pricing",
            "quote": quote,
            "qualification": "Direct statement.",
            "evidence_status": "DIRECT",
        }]
    )


def test_article_writer_rejects_quote_that_is_not_verbatim():
    article = (
        '"Official CRM pricing details from the vendor website today." '
        "[Source](https://example.com/pricing)."
    )
    sources = [{
        "source_url": "https://example.com/pricing",
        "content": "Official CRM pricing details from the vendor website.",
    }]
    with pytest.raises(
        article_writer.PublishedQuotationLedgerMismatchError,
        match="not_found_in_fetched_source",
    ) as error:
        article_writer.validate_published_quotations(article, sources)
    assert error.value.quotation == (
        "Official CRM pricing details from the vendor website today."
    )


def test_article_writer_rejects_verbatim_quote_without_clickable_source_link():
    article = '"Official CRM pricing details from the vendor website."'
    sources = [{
        "source_url": "https://example.com/pricing",
        "content": "Official CRM pricing details from the vendor website.",
    }]
    with pytest.raises(ValueError, match="clickable reference"):
        article_writer.validate_published_quotations(article, sources)


@pytest.mark.parametrize(
    "source_link",
    [
        '[Source 1](https://example.com/pricing "Official pricing page")',
        '[Source 1](<https://example.com/pricing>)',
        '[Source 1][pricing-source]\n\n[pricing-source]: https://example.com/pricing',
        '<https://example.com/pricing>',
    ],
)
def test_article_writer_accepts_clickable_markdown_source_link_variants(source_link):
    article = (
        '"Official CRM pricing details from the vendor website." '
        + source_link
    )
    sources = [{
        "source_url": "https://example.com/pricing",
        "content": "Official CRM pricing details from the vendor website.",
    }]
    article_writer.validate_published_quotations(article, sources)



def test_article_writer_rejects_missing_claim_ledger(monkeypatch):
    record = valid_research_record()
    record.pop("claim_evidence_map")
    with pytest.raises(ValueError, match="claim-level evidence map"):
        article_writer.write_article(
            title="Best CRM Software",
            research_record=record,
            primary_keyword="best CRM software",
        )


def test_article_writer_rejects_whitespace_changed_direct_evidence_quote(monkeypatch):
    record = valid_research_record()
    record["claim_evidence_map"][0]["quote"] = (
        "Official CRM pricing\n details from the vendor website."
    )
    with pytest.raises(ValueError, match="does not match its fetched source"):
        article_writer.write_article(
            title="Best CRM Software",
            research_record=record,
            primary_keyword="best CRM software",
        )


def test_article_writer_rejects_case_changed_published_quote():
    article = (
        '"official CRM pricing details from the vendor website." '
        "[Source](https://example.com/pricing)."
    )
    sources = [{
        "source_url": "https://example.com/pricing",
        "content": "Official CRM pricing details from the vendor website.",
    }]
    with pytest.raises(ValueError, match="not_found_in_fetched_source"):
        article_writer.validate_published_quotations(article, sources)


def test_article_writer_rejects_direct_claim_quote_not_in_source(monkeypatch):
    record = valid_research_record()
    record["claim_evidence_map"][0]["quote"] = "The Pro plan costs $999."
    with pytest.raises(ValueError, match="does not match its fetched source"):
        article_writer.write_article(
            title="Best CRM Software",
            research_record=record,
            primary_keyword="best CRM software",
        )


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
        "https://127.0.0.1/pricing",
        "https://10.0.0.1/pricing",
        "https://[::1]/pricing",
        "https://localhost/pricing",
        "https://example.com/pricing with spaces",
        "https://example.com/pricing ",
        "https://example.com\\\\@evil.example/pricing",
        "https://example.com/pricing\\nnext",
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
            word_target=0,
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


def test_article_writer_accepts_articles_over_the_old_30000_character_limit(monkeypatch):
    long_article = (
        "# Best CRM Software\n\n"
        "## Pricing Considerations\n\n"
        + ("Useful article content. " * 1500)
    )
    assert len(long_article) > 30000
    fake_client = setup_fake_client(
        monkeypatch,
        response=type("Response", (), {"text": long_article})(),
    )

    result = article_writer.write_article(
        title="Best CRM Software",
        research_record=valid_research_record(),
        primary_keyword="best CRM software",
    )

    assert result["article"] == long_article.strip()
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
            "content": "Official CRM pricing details from the vendor website.",
        },
        {
            "source_url": "https://example.com/features",
            "checked_at": "2026-12-05T12:05:00+00:00",
            "content": "Official feature comparison page.",
        },
    ]
    record["source_quality_audit"] = evaluate_research_sources(record)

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


@pytest.mark.parametrize("word_target", [800, 1500, 2200, 4000])
def test_article_writer_uses_advisory_target_and_completeness_floor(
    monkeypatch,
    word_target,
):
    fake_client = setup_fake_client(monkeypatch)
    calls = []

    def fake_generate(client, prompt, primary_model, fallback_model, config=None, **kwargs):
        calls.append(prompt)
        return FakeResponse(), primary_model

    monkeypatch.setattr(
        article_writer,
        "generate_content_with_fallback",
        fake_generate,
    )

    result = article_writer.write_article(
        title="Best CRM Software",
        research_record=valid_research_record(word_target=word_target),
        primary_keyword="best CRM software",
        word_target=word_target,
    )

    assert len(calls) == 1
    assert f"Aim for approximately {word_target} words" in calls[0]
    normalized_prompt = " ".join(calls[0].split())
    assert "meaningful editorial target" in normalized_prompt
    assert "not a rigid quota" in normalized_prompt
    assert "There is no maximum article length" in normalized_prompt
    assert "at least 300 words" in normalized_prompt
    assert "one section heading for 300–499 words" in normalized_prompt
    assert "two for 500–1,199 words" in normalized_prompt
    assert "three for 1,200 words" in normalized_prompt
    assert "1,200+ words is preferred, not mandatory" in normalized_prompt
    assert "Never omit material facts merely to" in normalized_prompt
    assert "NO-DIRECT-QUOTATION RULE" in calls[0]
    assert "Do not include direct quotations" in calls[0]
    assert "COPY EACH DIRECT QUOTATION" not in calls[0]
    assert result["word_count"] < 500
    assert fake_client.closed is True


def test_article_writer_accepts_the_full_ten_source_research_limit(monkeypatch):
    fake_client = setup_fake_client(monkeypatch)
    record = valid_research_record()
    source_records = []
    for index in range(10):
        url = (
            "https://example.com/pricing"
            if index == 0 else f"https://example.com/source-{index}"
        )
        content = (
            "Official CRM pricing details from the vendor website."
            if index == 0 else f"Official supplemental evidence page {index}."
        )
        source_records.append({
            "source_url": url,
            "checked_at": f"2026-12-05T12:{index:02d}:00+00:00",
            "content": content,
        })
    record["sources"] = source_records
    record["source_quality_audit"] = evaluate_research_sources(record)

    result = article_writer.write_article(
        title="Best CRM Software",
        research_record=record,
        primary_keyword="best CRM software",
    )

    assert len(result["source_urls"]) == 10
    assert result["source_urls"][-1] == "https://example.com/source-9"
    assert fake_client.closed is True

def test_article_writer_accepts_combined_source_evidence_over_30k(monkeypatch):
    setup_fake_client(monkeypatch)
    record = valid_research_record()
    record["source_content"] = (
        "x" * 40000 + " Official CRM pricing details from the vendor website."
    )
    record["source_content_length"] = len(record["source_content"])
    record["sources"][0]["content"] = record["source_content"]
    record["source_quality_audit"] = evaluate_research_sources(record)

    result = article_writer.write_article(
        title="Best CRM Software",
        research_record=record,
        primary_keyword="best CRM software",
    )

    assert result["article"] == FakeResponse.text


def test_article_writer_uses_safeguards_as_an_editorial_blueprint(monkeypatch):
    fake_client = setup_fake_client(monkeypatch)
    article_writer.write_article(
        title="Best CRM Software",
        research_record=valid_research_record(),
        primary_keyword="best CRM software",
    )
    prompt = fake_client.models.contents
    assert "SAFEGUARD-GUIDED RESEARCH AND EDITORIAL BLUEPRINT" in prompt
    assert "source-role matching, independence, page-level evidence" in prompt
    assert "A retrieval timestamp is not a publisher update date." in prompt
    assert "Role-based scores are heuristic." in prompt
    assert "independent fact, citation, quality, specialist, and publication checks remain mandatory" in prompt
    assert "SOURCE TRANSPARENCY AND CITATION POLICY" in prompt
    assert "Do not include direct quotations" in prompt
    assert "Exact source passages in the claim ledger are internal evidence only" in " ".join(prompt.split())
    assert "exact_quote" in prompt
    assert "COPY EACH DIRECT QUOTATION" not in prompt
    assert "If even one character differs" not in prompt
    assert "No normalization is allowed" not in prompt


def test_article_writer_rejects_failed_source_quality_audit(monkeypatch):
    record = valid_research_record()
    record["source_quality_audit"]["status"] = "review"
    with pytest.raises(ValueError, match="passed source-quality audit"):
        article_writer.write_article(
            title="Best CRM Software",
            research_record=record,
            primary_keyword="best CRM software",
        )

def test_article_writer_accepts_html_entities_without_changing_visible_punctuation():
    source_quote = "The “Pro” plan costs $20–$30 per month."
    article = (
        '"The &ldquo;Pro&rdquo; plan costs&#160;$20&#8211;$30 per month." '
        "[Source](https://example.com/pricing)"
    )
    sources = [{
        "source_url": "https://example.com/pricing",
        "content": source_quote,
    }]
    ledger = [{
        "claim": "The Pro plan has a monthly price range.",
        "source_url": "https://example.com/pricing",
        "quote": source_quote,
        "qualification": "As stated on the pricing page.",
        "evidence_status": "DIRECT",
    }]
    article_writer.validate_published_quotations(article, sources, ledger)


@pytest.mark.parametrize(
    "changed_quote",
    [
        'The "Pro" plan costs $20–$30 per month.',
        "The “Pro” plan costs $20-$30 per month.",
        "The “Pro” plan costs $20—$30 per month.",
    ],
)
def test_article_writer_rejects_visible_punctuation_changes(changed_quote):
    article = f'“{changed_quote}” [Source](https://example.com/pricing)'
    source_quote = "The “Pro” plan costs $20–$30 per month."
    sources = [{
        "source_url": "https://example.com/pricing",
        "content": source_quote,
    }]
    ledger = [{
        "claim": "The Pro plan has a monthly price range.",
        "source_url": "https://example.com/pricing",
        "quote": source_quote,
        "qualification": "As stated on the pricing page.",
        "evidence_status": "DIRECT",
    }]
    with pytest.raises(ValueError, match="Published quotation validation failed"):
        article_writer.validate_published_quotations(article, sources, ledger)


def test_article_writer_still_rejects_changed_numeric_values_after_normalization():
    article = (
        '"The &ldquo;Pro&rdquo; plan costs $20&#8211;$31 per month." '
        "[Source](https://example.com/pricing)"
    )
    sources = [{
        "source_url": "https://example.com/pricing",
        "content": "The “Pro” plan costs $20–$30 per month.",
    }]
    with pytest.raises(ValueError, match="not_found_in_fetched_source"):
        article_writer.validate_published_quotations(article, sources)



def test_writer_removes_marks_from_source_verbatim_wording_missing_from_direct_ledger(monkeypatch):
    setup_fake_client(monkeypatch)
    record = valid_research_record()
    record["source_content"] += " Another statement."
    record["source_content_length"] = len(record["source_content"])
    source_verbatim_article = (
        "# Best CRM Software\n\n"
        "A useful comparison article.\n\n"
        "## Pricing Considerations\n\n"
        "“Another statement.” [Source 1](https://example.com/pricing)"
    )
    prompts = []

    def fake_generate(client, prompt, primary_model, fallback_model, config=None, **kwargs):
        prompts.append(prompt)
        return type("Response", (), {"text": source_verbatim_article})(), primary_model

    monkeypatch.setattr(article_writer, "generate_content_with_fallback", fake_generate)
    result = article_writer.write_article(
        title="Best CRM Software",
        research_record=record,
        primary_keyword="best CRM software",
    )

    assert len(prompts) == 1
    assert "Another statement." in result["article"]
    assert "“Another statement.”" not in result["article"]
    assert "Another statement." in record["source_content"]



def test_missing_quote_link_is_restored_only_from_exact_direct_ledger_entry():
    source_url = "https://example.com/pricing"
    quote = "The Pro plan costs $20 per month."
    article = '# Pricing Guide\n\nThe vendor states, "' + quote + '"'
    sources = [{"source_url": source_url, "content": quote}]
    ledger = [{
        "claim": "The Pro plan costs $20 per month.",
        "source_url": source_url,
        "quote": quote,
        "qualification": "As stated on the pricing page.",
        "evidence_status": "DIRECT",
    }]

    repaired = article_writer.add_missing_direct_quote_links(
        article, sources, ledger
    )

    assert f'[Source]({source_url})' in repaired
    article_writer.validate_published_quotations(repaired, sources, ledger)


def test_missing_quote_link_is_not_restored_without_direct_ledger_entry():
    source_url = "https://example.com/pricing"
    quote = "The Pro plan costs $20 per month."
    article = '# Pricing Guide\n\nThe vendor states, "' + quote + '"'
    sources = [{"source_url": source_url, "content": quote}]
    ledger = [{
        "claim": "The Pro plan costs $20 per month.",
        "source_url": source_url,
        "quote": quote,
        "qualification": "Not independently established.",
        "evidence_status": "AMBIGUOUS",
    }]

    repaired = article_writer.add_missing_direct_quote_links(
        article, sources, ledger
    )

    assert f'[Source]({source_url})' not in repaired
    with pytest.raises(ValueError, match="not_a_DIRECT_quote_for_matching_source"):
        article_writer.validate_published_quotations(repaired, sources, ledger)



def test_repair_changed_quote_loses_quote_marks_but_keeps_wording():
    original = '# Pricing Guide\n\nThe vendor states, "The Basic plan costs $10 monthly."'
    repaired = '# Pricing Guide\n\nThe vendor states, “The Basic plan costs $12 monthly.”'
    result = article_writer.remove_repair_changed_quote_marks(original, repaired)
    assert result == '# Pricing Guide\n\nThe vendor states, The Basic plan costs $12 monthly.'
    article_writer.validate_repair_quotation_continuity(original, result)


def test_repair_new_quote_loses_quote_marks_but_keeps_wording():
    original = '# Pricing Guide\n\nExisting article text.'
    repaired = '# Pricing Guide\n\nThe vendor says, “A newly introduced statement from repair.”'
    result = article_writer.remove_repair_changed_quote_marks(original, repaired)
    assert result == '# Pricing Guide\n\nThe vendor says, A newly introduced statement from repair.'
    article_writer.validate_repair_quotation_continuity(original, result)


def test_repair_unchanged_original_quote_keeps_quote_marks():
    original = '# Pricing Guide\n\nThe vendor states, "The Basic plan costs $10 monthly."'
    repaired = '# Pricing Guide\n\nThe vendor states, "The Basic plan costs $10 monthly."'
    assert article_writer.remove_repair_changed_quote_marks(original, repaired) == repaired


def test_repair_quotation_continuity_allows_original_exact_quotation():
    original = '# Pricing Guide\n\nThe vendor states, "The Basic plan costs $10 monthly."'
    repaired = '# Pricing Guide\n\nAccording to the vendor, “The Basic plan costs $10 monthly.”'

    article_writer.validate_repair_quotation_continuity(original, repaired)


@pytest.mark.parametrize(
    "repaired_quote",
    [
        "The Basic plan costs $20 monthly.",
        "The Basic plan costs $10 per month.",
        "A newly added direct quotation from the vendor.",
    ],
)
def test_repair_quotation_continuity_rejects_new_or_rewritten_quotations(
    repaired_quote,
):
    original = '# Pricing Guide\n\nThe vendor states, "The Basic plan costs $10 monthly."'
    repaired = f'# Pricing Guide\n\nThe vendor states, "{repaired_quote}"'

    with pytest.raises(ValueError, match="introduced a new or rewritten direct quotation"):
        article_writer.validate_repair_quotation_continuity(original, repaired)


def test_repair_quotation_continuity_ignores_markdown_link_titles():
    original = '# Guide\n\nSee [the pricing page](https://example.com "Official pricing").'
    repaired = '# Guide\n\nSee [the updated pricing page](https://example.com "Official pricing").'

    article_writer.validate_repair_quotation_continuity(original, repaired)



def test_article_writer_accepts_research_at_pipeline_content_limit(monkeypatch):
    fake_client = setup_fake_client(monkeypatch)
    record = valid_research_record()
    record["research"] = "Verified research detail. " * 1600
    assert len(record["research"]) > 30000
    assert len(record["research"]) <= article_writer.MAX_RESEARCH_LENGTH

    result = article_writer.write_article(
        title="Best CRM Software",
        research_record=record,
        primary_keyword="best CRM software",
    )

    assert result["article"] == FakeResponse.text
    assert fake_client.closed is True



def test_article_writer_preserves_long_claim_qualification_in_prompt(monkeypatch):
    fake_client = setup_fake_client(monkeypatch)
    record = valid_research_record()
    quote_text = ("Official CRM pricing details from the vendor website. " + ("Additional source detail. " * 50)).strip()
    qualification = ("The listed amount applies only under the stated conditions. " * 30).strip()
    record["source_content"] = quote_text
    record["source_content_length"] = len(quote_text)
    record["sources"][0]["content"] = quote_text
    record["source_quality_audit"] = evaluate_research_sources(record)
    record["claim_evidence_map"][0]["quote"] = quote_text
    record["claim_evidence_map"][0]["qualification"] = qualification

    article_writer.write_article(
        title="Best CRM Software",
        research_record=record,
        primary_keyword="best CRM software",
    )

    assert qualification in fake_client.models.contents
    assert quote_text in fake_client.models.contents


def test_article_writer_has_no_duplicate_top_level_definitions():
    module_path = Path(article_writer.__file__)
    syntax_tree = ast.parse(module_path.read_text(encoding="utf-8"))
    names = [
        node.name
        for node in syntax_tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    ]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    assert duplicates == []


def test_repair_quotation_continuity_accepts_exact_source_verified_correction():
    source_url = "https://example.com/pricing"
    original = '# Pricing Guide\n\nThe vendor states, "The Basic plan costs $10 monthly."'
    corrected_quote = "The Basic plan costs $12 monthly."
    repaired = f'# Pricing Guide\n\nThe vendor states, "{corrected_quote}"'
    sources = [{"source_url": source_url, "content": corrected_quote}]
    ledger = [{
        "claim": corrected_quote,
        "source_url": source_url,
        "quote": corrected_quote,
        "qualification": "As stated on the official pricing page.",
        "evidence_status": "DIRECT",
    }]

    article_writer.validate_repair_quotation_continuity(
        original, repaired, sources, ledger
    )


def test_repair_quotation_continuity_rejects_correction_not_exactly_in_source():
    source_url = "https://example.com/pricing"
    original = '# Pricing Guide\n\nThe vendor states, "The Basic plan costs $10 monthly."'
    repaired = '# Pricing Guide\n\nThe vendor states, "The Basic plan costs $12 monthly."'
    sources = [{"source_url": source_url, "content": "The Basic plan costs $12 per month."}]
    ledger = [{
        "claim": "The Basic plan costs $12 monthly.",
        "source_url": source_url,
        "quote": "The Basic plan costs $12 monthly.",
        "qualification": "As stated.",
        "evidence_status": "DIRECT",
    }]

    with pytest.raises(ValueError, match="does not exactly match"):
        article_writer.validate_repair_quotation_continuity(
            original, repaired, sources, ledger
        )


def test_short_quoted_term_is_not_exempt_from_exact_source_validation():
    article = 'The vendor calls this the “Pro” plan.'
    sources = [{
        "source_url": "https://example.com/pricing",
        "content": 'The vendor calls this the “Pro” plan.',
    }]
    with pytest.raises(ValueError, match="not_a_DIRECT_quote_for_matching_source"):
        article_writer.validate_published_quotations(article, sources, [])


def test_short_new_quote_is_removed_by_repair_continuity_guard():
    original = "# Pricing Guide\\n\\nThe vendor offers a standard plan."
    repaired = '# Pricing Guide\\n\\nThe vendor calls it “Pro”.'
    result = article_writer.remove_repair_changed_quote_marks(original, repaired)
    assert "“" not in result
    assert "”" not in result
    assert "Pro" in result


def test_short_changed_original_quote_is_detected_by_continuity_guard():
    original = 'The vendor calls it “Basic”.'
    repaired = 'The vendor calls it “Pro”.'
    with pytest.raises(ValueError, match="introduced a new or rewritten direct quotation"):
        article_writer.validate_repair_quotation_continuity(original, repaired)


def test_final_article_policy_rejects_source_verified_direct_quote():
    article = (
        'The vendor states, "Official CRM pricing details from the vendor website." '
        "[Source](https://example.com/pricing)."
    )
    with pytest.raises(ValueError, match="Finished article contains direct quotation"):
        article_writer.validate_no_direct_quotations(article)


def test_final_article_policy_rejects_curly_quotes_and_single_quoted_terms():
    with pytest.raises(ValueError, match="Finished article contains direct quotation"):
        article_writer.validate_no_direct_quotations("The page calls this “annual billing.”")
    with pytest.raises(ValueError, match="Finished article contains direct quotation"):
        article_writer.validate_no_direct_quotations("The plan is labelled 'premium'.")


def test_final_article_policy_allows_contractions_and_markdown_link_titles():
    article = (
        "The vendor doesn't publish every billing detail. "
        '[Source](https://example.com/pricing "Official pricing page").'
    )
    article_writer.validate_no_direct_quotations(article)


def test_final_article_policy_allows_paraphrased_prose_without_quotes():
    article = (
        "# CRM Pricing\\n\\n"
        "The vendor provides pricing details on its official website.\\n\\n"
        "## What buyers should compare\\n\\n"
        "Review billing periods and included features before choosing a plan."
    )
    article_writer.validate_no_direct_quotations(article)
