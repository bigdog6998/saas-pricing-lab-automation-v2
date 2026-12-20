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


class FakeResponse:
    text = (
        "# Best CRM Software\n\n"
        + "Businesses should compare pricing terms, billing rules, and product limits carefully. " * 30
        + "\n\n## Pricing Considerations\n\n"
        + "Compare plans, features, and billing terms."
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


def valid_research_record(word_target=1800):
    record = {
        "research": "Official research about CRM pricing.",
        "source_url": "https://example.com/pricing",
        "checked_at": "2026-12-05T12:00:00+00:00",
        "source_content": "Official CRM pricing details from the vendor website.",
        "source_content_length": len("Official CRM pricing details from the vendor website."),
        "research_policy": {
            "topic_class": "first_party_product_facts",
            "minimum_sources": 1,
            "minimum_domains": 1,
            "target_sources": 5,
            "target_domains": 3,
            "rationale": "First-party source can establish a narrow vendor fact.",
        },
        "source_quality_audit": {
            "status": "pass",
            "source_count": 1,
            "independent_domain_count": 1,
            "authority": [{
                "source_url": "https://example.com/pricing",
                "source_role": "vendor_primary",
                "category": "vendor_primary",
                "authority_score": 0.96,
                "authority_note": "Role-based triage only.",
            }],
            "corroboration": {
                "status": "single_domain_only",
                "independent_domain_count": 1,
                "score": 0.55,
                "note": "One publisher only.",
            },
            "prompt_injection": {"detected": False, "findings": []},
            "pricing_verification": {
                "pricing_freshness_verified": False,
                "freshness_basis": "retrieval_age_only",
                "timestamp_meaning": "Retrieval date only.",
                "checks": [],
                "stale_retrieval_sources": [],
            },
            "contradictions": [],
            "product_version_verification": {"versions_found": [], "conflict_detected": False},
            "provisional_confidence": 0.7,
            "limitations": ["Role scores are heuristic."],
        },
        "claim_evidence_map": [{
            "claim": "Official CRM pricing details are available.",
            "source_url": "https://example.com/pricing",
            "quote": "Official CRM pricing details from the vendor website.",
            "qualification": "The source does not specify individual prices.",
            "evidence_status": "DIRECT",
        }],
    }
    record["pipeline_contract"] = build_pipeline_contract(
        "Best CRM Software", "Research official CRM pricing.", word_target=word_target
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
    assert fake_client.models.config.thinking_config.thinking_level.value == "MEDIUM"
    assert "Official CRM pricing details from the vendor website." in fake_client.models.contents
    assert fake_client.closed is True



def test_article_writer_fails_closed_on_unapproved_source_quote_without_rewriting(monkeypatch):
    fake_client = setup_fake_client(monkeypatch)
    record = valid_research_record()
    record["source_content"] += " Another statement."
    record["source_content_length"] = len(record["source_content"])
    filler = "Businesses should compare pricing terms, billing rules, and product limits carefully. " * 45
    invalid_article = (
        "# Best CRM Software\n\n"
        + filler + "\n\n"
        + "## Pricing Considerations\n\n"
        + "“Another statement.” [Source 1](https://example.com/pricing)"
        + "\n\n## Implementation Considerations\n\n"
        + filler
    )
    prompts = []

    def fake_generate(client, prompt, primary_model, fallback_model, config=None, **kwargs):
        prompts.append(prompt)
        return type("Response", (), {"text": invalid_article})(), primary_model

    monkeypatch.setattr(article_writer, "generate_content_with_fallback", fake_generate)

    with pytest.raises(RuntimeError, match="direct quotation wording"):
        article_writer.write_article(
            title="Best CRM Software",
            research_record=record,
            primary_keyword="best CRM software",
        )

    assert len(prompts) == 1
    assert fake_client.closed is True


def test_article_writer_does_not_make_a_second_full_generation_for_bad_quotes(monkeypatch):
    fake_client = setup_fake_client(monkeypatch)
    invalid = FakeResponse()
    invalid.text = invalid.text + '\\n\\nThe vendor says, “A fabricated quotation that is not in the source.” [Source](https://example.com/pricing)'
    prompts = []

    def fake_generate(client, prompt, primary_model, fallback_model, config=None, **kwargs):
        prompts.append(prompt)
        return invalid, primary_model

    monkeypatch.setattr(article_writer, "generate_content_with_fallback", fake_generate)

    with pytest.raises(RuntimeError, match="direct quotation wording"):
        article_writer.write_article(
            title="Best CRM Software",
            research_record=valid_research_record(),
            primary_keyword="best CRM software",
        )

    assert len(prompts) == 1
    assert fake_client.closed is True



def test_article_writer_includes_validated_claim_ledger_in_prompt(monkeypatch):
    fake_client = setup_fake_client(monkeypatch)
    result = article_writer.write_article(
        title="Best CRM Software",
        research_record=valid_research_record(),
        primary_keyword="best CRM software",
    )
    prompt = fake_client.models.contents
    assert "SHARED QUOTATION-INTEGRITY CONTRACT" in prompt
    assert "main drafting writer must not invent, introduce, or reproduce direct quotations" in prompt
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


def test_article_writer_accepts_articles_above_1200_words(monkeypatch):
    long_text = (
        "# Best CRM Software\n\n## Overview\n\n## Features\n\n## Buyer Considerations\n\n"
        + ("Useful article content. " * 2500)
    )

    fake_client = setup_fake_client(
        monkeypatch,
        response=type("Response", (), {"text": long_text})(),
    )

    result = article_writer.write_article(
        title="Best CRM Software",
        research_record=valid_research_record(),
        primary_keyword="best CRM software",
    )

    assert result["word_count"] > 1200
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


@pytest.mark.parametrize("word_target", [800, 1000, 1100, 1200])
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
    assert "There is no maximum article word count" in normalized_prompt
    assert "at least 300 words" in normalized_prompt
    assert "one section heading for 300–499 words" in normalized_prompt
    assert "two for 500–1,199 words" in normalized_prompt
    assert "three for 1,200 words or more" in normalized_prompt
    assert "rather than compressing away material qualifications" in normalized_prompt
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

def test_article_writer_accepts_html_entities_and_typographic_rendering_equivalents():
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



def test_writer_rejects_source_verbatim_quote_missing_from_direct_ledger(monkeypatch):
    fake_client = setup_fake_client(monkeypatch)
    record = valid_research_record()
    record["source_content"] += " Another statement."
    record["source_content_length"] = len(record["source_content"])
    filler = "Businesses should compare pricing terms, billing rules, and product limits carefully. " * 45
    source_verbatim_article = (
        "# Best CRM Software\n\n"
        + filler + "\n\n"
        + "## Pricing Considerations\n\n"
        + "“Another statement.” [Source 1](https://example.com/pricing)"
        + "\n\n## Implementation Considerations\n\n"
        + filler
    )
    prompts = []

    def fake_generate(client, prompt, primary_model, fallback_model, config=None, **kwargs):
        prompts.append(prompt)
        return type("Response", (), {"text": source_verbatim_article})(), primary_model

    monkeypatch.setattr(article_writer, "generate_content_with_fallback", fake_generate)
    with pytest.raises(RuntimeError, match="direct quotation wording"):
        article_writer.write_article(
            title="Best CRM Software",
            research_record=record,
            primary_keyword="best CRM software",
        )

    assert len(prompts) == 1
    assert "Another statement." in record["source_content"]
    assert fake_client.closed is True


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


def test_writer_prompt_deduplicates_claim_map_and_omits_raw_source_pages(monkeypatch):
    fake_client = setup_fake_client(monkeypatch)
    record = valid_research_record()
    raw_marker = "RAW_SOURCE_BODY_MUST_NOT_BE_SENT_TO_WRITER"
    record["source_content"] = (
        raw_marker + " Official CRM pricing details from the vendor website."
    )
    record["source_content_length"] = len(record["source_content"])
    record["research"] = (
        "## Claim-Level Evidence Map\n"
        "Claim: Official CRM pricing details are available.\n"
        "Source URL: https://example.com/pricing\n"
        "Exact quotation: Official CRM pricing details from the vendor website.\n"
        "Qualification: The source does not specify individual prices.\n"
        "Evidence status: DIRECT\n\n"
        "## Source-Based Findings\n"
        "The official source describes the vendor's pricing information."
    )

    article_writer.write_article(
        title="Best CRM Software",
        research_record=record,
        primary_keyword="best CRM software",
    )

    prompt = fake_client.models.contents
    assert "## Claim-Level Evidence Map" not in prompt
    assert raw_marker not in prompt
    assert "source_id" in prompt
    assert "[Source 1] https://example.com/pricing" in prompt
    assert "exact_quote" in prompt
    assert "Source-Based Findings" in prompt
    assert fake_client.closed is True


def test_writer_stops_before_gemini_when_research_notes_exceed_prompt_budget(monkeypatch):
    client_calls = []
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(
        article_writer.genai,
        "Client",
        lambda **kwargs: client_calls.append(kwargs),
    )
    record = valid_research_record()
    record["research"] = "Research notes. " * 3000

    with pytest.raises(ValueError, match="concise writer prompt budget"):
        article_writer.write_article(
            title="Best CRM Software",
            research_record=record,
            primary_keyword="best CRM software",
        )

    assert client_calls == []



def test_repair_cannot_remove_an_original_quote_verified_by_source_and_ledger():
    source_url = "https://example.com/pricing"
    quote = "The Basic plan costs $10 monthly."
    original = f'# Pricing Guide\\n\\nThe vendor states, "{quote}"'
    repaired = "# Pricing Guide\\n\\nThe vendor pricing is described above."
    sources = [{"source_url": source_url, "content": quote}]
    ledger = [{
        "claim": quote,
        "source_url": source_url,
        "quote": quote,
        "qualification": "As stated on the official pricing page.",
        "evidence_status": "DIRECT",
    }]

    with pytest.raises(ValueError, match="removed an original quotation that was already verified"):
        article_writer.validate_repair_quotation_continuity(
            original, repaired, sources, ledger
        )


def test_repair_can_remove_an_original_quote_that_cannot_be_verified():
    source_url = "https://example.com/pricing"
    original_quote = "The Basic plan costs $999 monthly."
    original = f'# Pricing Guide\\n\\nThe vendor states, "{original_quote}"'
    repaired = "# Pricing Guide\\n\\nThe fetched pricing source does not state this amount."
    sources = [{"source_url": source_url, "content": "The Basic plan costs $10 monthly."}]
    ledger = [{
        "claim": "The Basic plan costs $10 monthly.",
        "source_url": source_url,
        "quote": "The Basic plan costs $10 monthly.",
        "qualification": "As stated on the official pricing page.",
        "evidence_status": "DIRECT",
    }]

    article_writer.validate_repair_quotation_continuity(
        original, repaired, sources, ledger
    )


def test_quote_issue_collector_routes_unverified_quotes_to_repair():
    source_url = "https://example.com/pricing"
    quote = "The Basic plan costs $999 monthly."
    article = f'# Pricing Guide\\n\\nThe vendor states, "{quote}"'
    sources = [{"source_url": source_url, "content": "The Basic plan costs $10 monthly."}]
    ledger = [{
        "claim": "The Basic plan costs $10 monthly.",
        "source_url": source_url,
        "quote": "The Basic plan costs $10 monthly.",
        "qualification": "As stated on the official pricing page.",
        "evidence_status": "DIRECT",
    }]

    issues = article_writer.collect_published_quotation_issues(article, sources, ledger)

    assert len(issues) == 1
    assert issues[0]["quotation"] == quote
    assert issues[0]["verdict"] == "unsupported"
    assert issues[0]["issue_type"] == "quotation_integrity"
    assert quote in issues[0]["sentence"]


def test_quote_issue_collector_accepts_exact_direct_quote_with_source_link():
    source_url = "https://example.com/pricing"
    quote = "The Basic plan costs $10 monthly."
    article = f'# Pricing Guide\\n\\nThe vendor states, "{quote}" [Source]({source_url})'
    sources = [{"source_url": source_url, "content": quote}]
    ledger = [{
        "claim": quote,
        "source_url": source_url,
        "quote": quote,
        "qualification": "As stated on the official pricing page.",
        "evidence_status": "DIRECT",
    }]

    assert article_writer.collect_published_quotation_issues(article, sources, ledger) == []



def test_published_quotation_inside_markdown_link_is_still_verified():
    source_url = "https://example.com/pricing"
    quote = "The Basic plan costs $10 monthly."
    article = f'# Pricing Guide\n\n["{quote}"]({source_url})'
    sources = [{"source_url": source_url, "content": quote}]
    ledger = [{
        "claim": quote,
        "source_url": source_url,
        "quote": quote,
        "qualification": "As stated on the official pricing page.",
        "evidence_status": "DIRECT",
    }]

    article_writer.validate_published_quotations(article, sources, ledger)



def test_published_quote_scanner_ignores_code_block_strings():
    source_url = "https://example.com/pricing"
    quote = "The Basic plan costs $10 monthly."
    article = (
        "# Pricing Guide\n\n"
        "\x60\x60\x60python\n"
        'example = "This fabricated quote is only code."\n'
        "\x60\x60\x60\n\n"
        f'The vendor states, "{quote}" [Source]({source_url})'
    )
    sources = [{"source_url": source_url, "content": quote}]
    ledger = [{
        "claim": quote,
        "source_url": source_url,
        "quote": quote,
        "qualification": "As stated on the official pricing page.",
        "evidence_status": "DIRECT",
    }]

    article_writer.validate_published_quotations(article, sources, ledger)


def test_published_quote_scanner_decodes_html_entities():
    source_url = "https://example.com/pricing"
    quote = "The Basic plan costs $10 monthly."
    article = f'# Pricing Guide\n\nThe vendor states: &quot;{quote}&quot; [Source]({source_url})'
    sources = [{"source_url": source_url, "content": quote}]
    ledger = [{
        "claim": quote,
        "source_url": source_url,
        "quote": quote,
        "qualification": "As stated on the official pricing page.",
        "evidence_status": "DIRECT",
    }]

    article_writer.validate_published_quotations(article, sources, ledger)



def test_missing_quote_link_repair_does_not_modify_code_blocks():
    source_url = "https://example.com/pricing"
    quote = "The Pro plan costs $20 per month."
    article = (
        "# Pricing Guide\n\n"
        "\x60\x60\x60python\n"
        f'example = "{quote}"\n'
        "\x60\x60\x60\n\n"
        "No direct quotation appears in the prose."
    )
    sources = [{"source_url": source_url, "content": quote}]
    ledger = [{
        "claim": quote,
        "source_url": source_url,
        "quote": quote,
        "qualification": "As stated on the official pricing page.",
        "evidence_status": "DIRECT",
    }]

    assert article_writer.add_missing_direct_quote_links(article, sources, ledger) == article


def test_missing_quote_link_repair_inserts_after_existing_markdown_link():
    source_url = "https://example.com/pricing"
    wrong_url = "https://example.org/overview"
    quote = "The Pro plan costs $20 per month."
    article = f'# Pricing Guide\n\n["{quote}"]({wrong_url})'
    sources = [{"source_url": source_url, "content": quote}]
    ledger = [{
        "claim": quote,
        "source_url": source_url,
        "quote": quote,
        "qualification": "As stated on the official pricing page.",
        "evidence_status": "DIRECT",
    }]

    repaired = article_writer.add_missing_direct_quote_links(article, sources, ledger)

    assert repaired == article + f" [Source]({source_url})"
    article_writer.validate_published_quotations(repaired, sources, ledger)


def test_quote_in_markdown_link_title_is_not_treated_as_article_quote():
    source_url = "https://example.com/pricing"
    title = "The Pro plan costs $20 per month."
    article = f'[pricing]({source_url} "{title}")'
    sources = [{"source_url": source_url, "content": title}]
    ledger = [{
        "claim": title,
        "source_url": source_url,
        "quote": title,
        "qualification": "As stated on the official pricing page.",
        "evidence_status": "DIRECT",
    }]

    assert article_writer.collect_published_quotation_issues(article, sources, ledger) == []



def test_quote_link_inside_code_block_does_not_satisfy_published_citation():
    source_url = "https://example.com/pricing"
    quote = "The Pro plan costs $20 per month."
    article = (
        "# Pricing Guide\n\n"
        f'The vendor states, "{quote}".\n\n'
        "\x60\x60\x60markdown\n"
        f'[Source]({source_url})\n'
        "\x60\x60\x60"
    )
    sources = [{"source_url": source_url, "content": quote}]
    ledger = [{
        "claim": quote,
        "source_url": source_url,
        "quote": quote,
        "qualification": "As stated on the official pricing page.",
        "evidence_status": "DIRECT",
    }]

    issues = article_writer.collect_published_quotation_issues(article, sources, ledger)
    assert len(issues) == 1
    assert "clickable link" in issues[0]["reason"]



def test_html_encoded_quote_issue_preserves_original_paragraph_span():
    source_url = "https://example.com/pricing"
    quote = "The Basic plan costs $10 monthly."
    paragraph = f'The vendor states: &quot;{quote}&quot;.'
    issues = article_writer.collect_published_quotation_issues(
        paragraph,
        [{"source_url": source_url, "content": quote}],
        [{
            "claim": quote,
            "source_url": source_url,
            "quote": quote,
            "qualification": "As stated on the official pricing page.",
            "evidence_status": "DIRECT",
        }],
    )

    assert len(issues) == 1
    assert issues[0]["sentence"] == paragraph



def test_quote_link_must_match_the_direct_ledger_source_url():
    quote = "The Basic plan costs $10 monthly."
    source_a = "https://vendor.example/pricing"
    source_b = "https://publisher.example/vendor-pricing"
    sources = [
        {"source_url": source_a, "content": quote},
        {"source_url": source_b, "content": quote},
    ]
    ledger = [{
        "claim": quote,
        "source_url": source_a,
        "quote": quote,
        "qualification": "As stated on the vendor pricing page.",
        "evidence_status": "DIRECT",
    }]
    article = f'# Pricing Guide\n\nThe vendor states, "{quote}" [Source]({source_b})'

    issues = article_writer.collect_published_quotation_issues(article, sources, ledger)
    assert len(issues) == 1
    assert "matching fetched source" in issues[0]["reason"]
    with pytest.raises(ValueError, match="clickable reference"):
        article_writer.validate_published_quotations(article, sources, ledger)

    repaired = article_writer.add_missing_direct_quote_links(article, sources, ledger)
    article_writer.validate_published_quotations(repaired, sources, ledger)
    assert source_a in repaired


def test_quote_link_in_sources_section_does_not_satisfy_inline_paragraph():
    source_url = "https://example.com/pricing"
    quote = "The Basic plan costs $10 monthly."
    article = (
        "# Pricing Guide\n\n"
        f'The vendor states, "{quote}"\n\n'
        "## Sources\n"
        f"[Source 1]({source_url})"
    )
    sources = [{"source_url": source_url, "content": quote}]
    ledger = [{
        "claim": quote,
        "source_url": source_url,
        "quote": quote,
        "qualification": "As stated on the official pricing page.",
        "evidence_status": "DIRECT",
    }]

    issues = article_writer.collect_published_quotation_issues(article, sources, ledger)
    assert len(issues) == 1
    assert "same paragraph" in issues[0]["reason"]
    with pytest.raises(ValueError, match="same paragraph"):
        article_writer.validate_published_quotations(article, sources, ledger)

    repaired = article_writer.add_missing_direct_quote_links(article, sources, ledger)
    article_writer.validate_published_quotations(repaired, sources, ledger)
    assert repaired.count(source_url) == 2


def test_repeated_quote_requires_a_source_link_in_each_paragraph():
    source_url = "https://example.com/pricing"
    quote = "The Basic plan costs $10 monthly."
    article = (
        "# Pricing Guide\n\n"
        f'First paragraph: "{quote}" [Source 1]({source_url}).\n\n'
        f'Second paragraph repeats "{quote}".'
    )
    sources = [{"source_url": source_url, "content": quote}]
    ledger = [{
        "claim": quote,
        "source_url": source_url,
        "quote": quote,
        "qualification": "As stated on the official pricing page.",
        "evidence_status": "DIRECT",
    }]

    issues = article_writer.collect_published_quotation_issues(article, sources, ledger)
    assert len(issues) == 1
    assert issues[0]["sentence"].startswith("Second paragraph")

    repaired = article_writer.add_missing_direct_quote_links(article, sources, ledger)
    article_writer.validate_published_quotations(repaired, sources, ledger)
    assert repaired.count(source_url) == 2
