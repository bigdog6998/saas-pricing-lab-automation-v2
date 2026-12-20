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

SOURCE_TEXT = "Official CRM pricing details from the vendor website. Annual subscriptions receive a 20% discount."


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
        self.counted_model = None
        self.counted_contents = None

    def count_tokens(self, model, contents):
        self.counted_model = model
        self.counted_contents = contents
        return type("TokenCount", (), {"total_tokens": 1000})()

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


def valid_research_record(word_target=1100):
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
    assert result["model"] == "gemini-3.8-flash"
    assert fake_client.models.config.max_output_tokens == 12288
    assert fake_client.models.config.thinking_config.thinking_level.value == "MEDIUM"
    assert "Official CRM pricing details from the vendor website." not in fake_client.models.contents
    assert fake_client.models.counted_contents == fake_client.models.contents
    assert fake_client.closed is True



def test_article_writer_does_not_strip_or_rewrite_quotes(monkeypatch):
    fake_client = setup_fake_client(monkeypatch)
    record = valid_research_record()
    invalid_article = (
        "# Best CRM Software\n\n"
        "A useful comparison article.\n\n"
        "## Pricing Considerations\n\n"
        "The vendor says, “This quotation is not in the source.” "
        "[Source](https://example.com/pricing)"
    )
    prompts = []

    def fake_generate(client, prompt, primary_model, fallback_model, config=None, **kwargs):
        prompts.append(prompt)
        return type("Response", (), {"text": invalid_article})(), primary_model

    monkeypatch.setattr(article_writer, "generate_content_with_fallback", fake_generate)
    result = article_writer.write_article(
        title="Best CRM Software",
        research_record=record,
        primary_keyword="best CRM software",
    )

    assert result["article"] == invalid_article
    assert len(prompts) == 1
    assert "Do not introduce direct quotations" in prompts[0]
    assert "This quotation is not in the source." in result["article"]
    assert fake_client.closed is True


def test_article_writer_includes_compact_verified_ledger_and_safety_rules(monkeypatch):
    fake_client = setup_fake_client(monkeypatch)
    result = article_writer.write_article(
        title="Best CRM Software",
        research_record=valid_research_record(),
        primary_keyword="best CRM software",
    )
    prompt = fake_client.models.contents
    assert "MANDATORY PIPELINE CONTRACT" in prompt
    assert "HANDOFF REQUIREMENT" in prompt
    assert "Contract ID:" in prompt
    assert "VALIDATED CLAIM-LEVEL LEDGER" in prompt
    assert "Use only DIRECT ledger entries" in prompt
    assert "AMBIGUOUS, CONFLICTING, and ABSENT" in prompt
    assert "Do not copy" in prompt
    assert "long source sentences verbatim" in prompt
    assert "AdSense-only" in prompt
    assert "affiliate" in prompt
    assert "Official CRM pricing details are available." in prompt
    assert "Official CRM pricing details from the vendor website." not in prompt
    assert result["article"] == FakeResponse.text





def test_verbatim_source_quote_not_in_direct_ledger_is_blocked():
    source_text = (
        "Official CRM pricing details from the vendor website. "
        "Retention is 88% on annual plans and 76% on monthly ones."
    )
    article = (
        'The source describes “Retention is 88% on annual plans and 76% on monthly ones.” '
        '[Source](https://example.com/pricing).'
    )
    sources = [{"source_url": "https://example.com/pricing", "content": source_text}]
    ledger = [{
        "source_url": "https://example.com/pricing",
        "quote": "Official CRM pricing details from the vendor website.",
        "evidence_status": "DIRECT",
    }]
    errors = article_writer.find_unverified_published_quotations(article, sources, ledger)
    assert errors[0]["reason"] == "not_a_DIRECT_quote_for_matching_source"
    with pytest.raises(article_writer.PublishedQuotationLedgerMismatchError):
        article_writer.validate_published_quotations(article, sources, ledger)


def test_exact_direct_quote_with_same_sentence_source_link_passes():
    quote = "Official CRM pricing details from the vendor website."
    article = f'The vendor states “{quote}” [Source](https://example.com/pricing).'
    sources = [{"source_url": "https://example.com/pricing", "content": quote}]
    ledger = [{
        "source_url": "https://example.com/pricing",
        "quote": quote,
        "evidence_status": "DIRECT",
    }]
    assert article_writer.find_unverified_published_quotations(article, sources, ledger) == []
    article_writer.validate_published_quotations(article, sources, ledger)


def test_fabricated_quotation_is_not_silently_unquoted():
    fabricated = "A fabricated quotation that is not in the source."
    article = f'The vendor says “{fabricated}” [Source](https://example.com/pricing).'
    sources = [{
        "source_url": "https://example.com/pricing",
        "content": "Official CRM pricing details from the vendor website.",
    }]
    ledger = [{
        "source_url": "https://example.com/pricing",
        "quote": "Official CRM pricing details from the vendor website.",
        "evidence_status": "DIRECT",
    }]
    errors = article_writer.find_unverified_published_quotations(article, sources, ledger)
    assert errors[0]["reason"] == "not_found_in_fetched_source"
    assert "“" in article and "”" in article


def test_source_link_elsewhere_in_article_does_not_validate_an_unlinked_quote():
    quote = "Official CRM pricing details from the vendor website."
    article = (
        f'The vendor states “{quote}”.\n\n'
        "Another sentence links to [the pricing page](https://example.com/pricing)."
    )
    sources = [{"source_url": "https://example.com/pricing", "content": quote}]
    ledger = [{
        "source_url": "https://example.com/pricing",
        "quote": quote,
        "evidence_status": "DIRECT",
    }]
    errors = article_writer.find_unverified_published_quotations(article, sources, ledger)
    assert errors[0]["reason"] == "missing_clickable_source_link"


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



def test_writer_leaves_source_verbatim_unapproved_quote_for_pipeline_gate(monkeypatch):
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

    def fake_generate(client, prompt, primary_model, fallback_model, config=None, **kwargs):
        return type("Response", (), {"text": source_verbatim_article})(), primary_model

    monkeypatch.setattr(article_writer, "generate_content_with_fallback", fake_generate)
    result = article_writer.write_article(
        title="Best CRM Software",
        research_record=record,
        primary_keyword="best CRM software",
    )

    assert result["article"] == source_verbatim_article
    assert "“Another statement.”" in result["article"]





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



def test_repair_quote_delimiters_are_not_stripped_to_hide_invalid_wording():
    original = '# Pricing Guide\n\nThe vendor states, "The Basic plan costs $10 monthly."'
    repaired = '# Pricing Guide\n\nThe vendor states, “The Basic plan costs $12 monthly.”'
    assert not hasattr(article_writer, "remove_repair_changed_quote_marks")
    assert "“The Basic plan costs $12 monthly.”" in repaired
    with pytest.raises(ValueError, match="introduced a new or rewritten direct quotation"):
        article_writer.validate_repair_quotation_continuity(original, repaired)


def test_repair_cannot_introduce_a_new_quote_and_strip_its_delimiters():
    original = "# Pricing Guide\n\nExisting article text."
    repaired = '# Pricing Guide\n\nThe vendor says, “A newly introduced statement from repair.”'
    assert not hasattr(article_writer, "remove_repair_changed_quote_marks")
    with pytest.raises(ValueError, match="introduced a new or rewritten direct quotation"):
        article_writer.validate_repair_quotation_continuity(original, repaired)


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
    record["research"] = "Verified research detail. " * 1400
    assert len(record["research"]) > 30000
    assert len(record["research"]) <= article_writer.MAX_RESEARCH_LENGTH

    result = article_writer.write_article(
        title="Best CRM Software",
        research_record=record,
        primary_keyword="best CRM software",
    )

    assert result["article"] == FakeResponse.text
    assert fake_client.closed is True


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


@pytest.mark.parametrize("word_target", [500, 800, 1100, 1200])
def test_writer_uses_shared_target_and_hard_maximum(monkeypatch, word_target):
    fake_client = setup_fake_client(monkeypatch)
    prompts = []

    def fake_generate(client, prompt, primary_model, fallback_model, config=None, **kwargs):
        prompts.append(prompt)
        return FakeResponse(), primary_model

    monkeypatch.setattr(article_writer, "generate_content_with_fallback", fake_generate)
    result = article_writer.write_article(
        title="Best CRM Software",
        research_record=valid_research_record(word_target=word_target),
        primary_keyword="best CRM software",
        word_target=word_target,
    )
    assert len(prompts) == 1
    assert f"Write approximately {word_target} words" in prompts[0]
    assert "must never exceed 1,200 words" in prompts[0]
    assert "300–499 words requires one section heading" in prompts[0]
    assert "500–1,199 requires two" in prompts[0]
    assert "exactly 1,200 requires three" in prompts[0]
    assert result["word_count"] < 300
    assert fake_client.closed is True


def test_writer_rejects_target_above_hard_maximum_before_api_call(monkeypatch):
    record = valid_research_record(word_target=1100)
    with pytest.raises(ValueError, match="between 500 and 1200"):
        article_writer.write_article(
            title="Best CRM Software",
            research_record=record,
            primary_keyword="best CRM software",
            word_target=1201,
        )


def test_writer_count_tokens_preflight_blocks_oversized_prompt(monkeypatch):
    fake_client = setup_fake_client(monkeypatch)
    fake_client.models.total_tokens = article_writer.MAX_WRITER_PROMPT_TOKENS + 1
    calls = []

    def fake_generate(client, prompt, primary_model, fallback_model, config=None, **kwargs):
        calls.append(prompt)
        return FakeResponse(), primary_model

    monkeypatch.setattr(article_writer, "generate_content_with_fallback", fake_generate)
    with pytest.raises(ValueError, match="24,000-token input budget"):
        article_writer.write_article(
            title="Best CRM Software",
            research_record=valid_research_record(),
            primary_keyword="best CRM software",
        )
    assert calls == []
    assert fake_client.closed is True


def test_writer_rejects_source_quality_review_instead_of_drafting(monkeypatch):
    record = valid_research_record()
    record["source_quality_audit"]["status"] = "review"
    with pytest.raises(ValueError, match="passed source-quality audit"):
        article_writer.write_article(
            title="Best CRM Software",
            research_record=record,
            primary_keyword="best CRM software",
        )


def test_writer_accepts_ten_valid_sources_without_passing_raw_source_pages_to_model(monkeypatch):
    fake_client = setup_fake_client(monkeypatch)
    record = valid_research_record()
    source_records = []
    for index in range(10):
        url = "https://example.com/pricing" if index == 0 else f"https://example.com/source-{index}"
        body = SOURCE_TEXT if index == 0 else f"Supplemental source body {index}."
        source_records.append({
            "source_url": url,
            "checked_at": f"2026-12-20T12:{index:02d}:00+00:00",
            "content": body,
        })
    record["sources"] = source_records
    result = article_writer.write_article(
        title="Best CRM Software",
        research_record=record,
        primary_keyword="best CRM software",
    )
    assert len(result["source_urls"]) == 10
    assert SOURCE_TEXT not in fake_client.models.contents
    assert "https://example.com/source-9" in fake_client.models.contents
    assert fake_client.closed is True


def test_writer_rejects_research_over_40k_characters(monkeypatch):
    record = valid_research_record()
    record["research"] = "x" * (article_writer.MAX_RESEARCH_LENGTH + 1)
    with pytest.raises(ValueError, match="Research content exceeds"):
        article_writer.write_article(
            title="Best CRM Software",
            research_record=record,
            primary_keyword="best CRM software",
        )


def test_quote_link_is_required_for_each_occurrence_of_a_repeated_quote():
    quote = "Official CRM pricing details from the vendor website."
    article = (
        f'The vendor states “{quote}” [Source](https://example.com/pricing). '
        f'The same wording appears again: “{quote}”.'
    )
    sources = [{"source_url": "https://example.com/pricing", "content": quote}]
    ledger = [{
        "source_url": "https://example.com/pricing",
        "quote": quote,
        "evidence_status": "DIRECT",
    }]
    errors = article_writer.find_unverified_published_quotations(article, sources, ledger)
    assert len(errors) == 1
    assert errors[0]["reason"] == "missing_clickable_source_link"


def test_markdown_blockquote_without_quote_marks_is_checked_as_a_quote():
    quote = "Both plans include customer support."
    article = f"> {quote}"
    sources = [{"source_url": "https://example.com/pricing", "content": quote}]
    ledger = [{
        "source_url": "https://example.com/pricing",
        "quote": "Official CRM pricing details from the vendor website.",
        "evidence_status": "DIRECT",
    }]
    errors = article_writer.find_unverified_published_quotations(article, sources, ledger)
    assert errors[0]["reason"] == "not_a_DIRECT_quote_for_matching_source"


def test_exact_direct_blockquote_gets_a_source_link_restored():
    quote = "Official CRM pricing details from the vendor website."
    article = f"> {quote}"
    sources = [{"source_url": "https://example.com/pricing", "content": quote}]
    ledger = [{
        "source_url": "https://example.com/pricing",
        "quote": quote,
        "evidence_status": "DIRECT",
    }]
    repaired = article_writer.add_missing_direct_quote_links(article, sources, ledger)
    assert "[Source](https://example.com/pricing)" in repaired
    assert article_writer.find_unverified_published_quotations(repaired, sources, ledger) == []


def test_quotation_inside_markdown_link_is_still_checked_against_direct_ledger():
    quote = "Official CRM pricing details from the vendor website."
    article = f'“{quote}” [Source](https://example.com/pricing)'
    sources = [{"source_url": "https://example.com/pricing", "content": quote}]
    ledger = [{
        "source_url": "https://example.com/pricing",
        "quote": quote,
        "evidence_status": "DIRECT",
    }]
    assert article_writer.find_unverified_published_quotations(article, sources, ledger) == []


def test_repair_cannot_introduce_markdown_blockquote_without_quote_marks():
    original = "# Pricing Guide\n\nExisting article text."
    repaired = original + "\n\n> A newly introduced quotation from the source."
    with pytest.raises(ValueError, match="introduced quotations"):
        article_writer.validate_repair_quotation_continuity(original, repaired)


def test_multiline_direct_quote_is_detected_and_checked():
    quote = "Official CRM pricing details from the vendor website.\nAnnual subscriptions receive a 20% discount."
    article = f'“{quote}” [Source](https://example.com/pricing)'
    sources = [{"source_url": "https://example.com/pricing", "content": quote}]
    ledger = [{
        "source_url": "https://example.com/pricing",
        "quote": quote,
        "evidence_status": "DIRECT",
    }]
    assert article_writer.find_unverified_published_quotations(article, sources, ledger) == []


def test_source_link_in_previous_paragraph_does_not_validate_quote():
    quote = "Official CRM pricing details from the vendor website."
    article = (
        "[Source](https://example.com/pricing)\n\n"
        f'The vendor states “{quote}”.'
    )
    sources = [{"source_url": "https://example.com/pricing", "content": quote}]
    ledger = [{
        "source_url": "https://example.com/pricing",
        "quote": quote,
        "evidence_status": "DIRECT",
    }]
    errors = article_writer.find_unverified_published_quotations(article, sources, ledger)
    assert errors[0]["reason"] == "missing_clickable_source_link"


def test_long_verbatim_source_sentence_without_quote_marks_is_blocked():
    copied = (
        "Businesses can compare the published plan features, billing terms, "
        "support options, usage limits, and contract conditions before making "
        "a purchasing decision."
    )
    article = "# Pricing Guide\n\n" + copied + " [Source](https://example.com/pricing)"
    sources = [{"source_url": "https://example.com/pricing", "content": copied}]
    ledger = [{
        "source_url": "https://example.com/pricing",
        "quote": "Official CRM pricing details from the vendor website.",
        "evidence_status": "DIRECT",
    }]
    errors = article_writer.find_unverified_published_quotations(article, sources, ledger)
    assert errors[0]["reason"] == "unquoted_verbatim_source_text"
    assert copied in errors[0]["quotation"]


def test_short_exact_price_sentence_is_not_mistaken_for_long_verbatim_copying():
    sentence = "The Basic plan costs $10 per month."
    article = f"# Pricing Guide\n\n{sentence}"
    sources = [{"source_url": "https://example.com/pricing", "content": sentence}]
    ledger = [{
        "source_url": "https://example.com/pricing",
        "quote": sentence,
        "evidence_status": "DIRECT",
    }]
    assert article_writer.find_unverified_published_quotations(article, sources, ledger) == []
