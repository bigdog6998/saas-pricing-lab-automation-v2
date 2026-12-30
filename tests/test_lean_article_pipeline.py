import json

from src import lean_article_pipeline as lean


def _article(title="Acme Software Pricing Guide"):
    body = " ".join(
        f"Distinctive editorial explanation about buyer decisions and software value topic {word}."
        for word in [
            "selection", "planning", "workflow", "operations", "security",
            "adoption", "support", "configuration", "integration", "renewal",
            "budgeting", "governance", "migration", "reporting", "access",
            "training", "implementation", "evaluation", "contracts", "teams",
            "processes", "management", "performance", "reliability", "controls",
            "documentation", "administration", "permissions", "analytics",
            "automation", "deployment", "monitoring", "compliance", "ownership",
            "scalability", "maintenance", "onboarding", "usability", "planning",
        ]
    )
    return f"# {title}\n\n## What buyers should consider\n\n{body}"


def test_load_seed_context_reads_broad_categories_without_building_a_queue():
    context = lean.load_seed_context()
    assert "crm-sales:" in context
    assert "analytics-data:" in context
    assert len(context) <= lean.MAX_TOPIC_SEED_CONTEXT


def test_extract_seed_domains_limits_sources_to_known_vendor_domains():
    assert lean.extract_seed_domains("crm-sales: site:acme.com/pricing; site:docs.acme.com") == ["acme.com", "docs.acme.com"]
    try:
        lean.extract_seed_domains("generic SaaS topic without vendor domains")
    except ValueError as error:
        assert "no official vendor domains" in str(error)
    else:
        raise AssertionError("Seed context without domains must be rejected.")


def test_topic_prompt_uses_seeds_as_inspiration_not_approved_queue():
    prompt = lean.build_topic_prompt(
        "crm-sales: CRM pricing and billing\nanalytics: product analytics",
        ["Existing CRM Pricing Guide"],
    )
    assert "inspiration only, not an approved topic queue" in prompt
    assert "Existing CRM Pricing Guide" in prompt
    assert "source_url" in prompt
    assert "ONE named product, service" in prompt


def test_topic_json_parser_accepts_fenced_json_and_rejects_non_object():
    parsed = lean._clean_json_response(' ```json\n{"title":"New topic"}\n``` ')
    assert parsed == {"title": "New topic"}
    try:
        lean._clean_json_response('["not", "an", "object"]')
    except ValueError as error:
        assert "JSON object" in str(error)
    else:
        raise AssertionError("A non-object response must be rejected.")


def test_source_copy_overlap_detects_long_verbatim_reuse():
    source = " ".join(f"distinctive source phrase token{index}" for index in range(40))
    assert lean.source_copy_overlap(source, source) == 1.0
    assert lean.source_copy_overlap("Original article wording with no matching source phrases.", source) == 0.0


def test_quality_check_uses_deterministic_checks_and_no_ai_detector():
    article = _article()
    report = lean.validate_lean_article(
        article,
        "Acme Software Pricing Guide",
        "Acme pricing",
        "Acme official pricing page describes its software plans and billing options.",
        [],
    )
    assert report["passed"] is True
    assert report["ai_detector_used"] is False
    assert report["external_plagiarism_service_used"] is False
    assert report["word_count"] > 300


def test_quality_check_blocks_unsupported_numbers_and_source_copy():
    article = _article() + "\n\nThe vendor charges 999 dollars every month."
    report = lean.validate_lean_article(
        article,
        "Acme Software Pricing Guide",
        "Acme pricing",
        "Acme official pricing page describes its software plans and billing options.",
        [],
    )
    assert report["passed"] is False
    assert any("unsupported numeric claims" in error for error in report["errors"])


def test_generate_one_article_uses_two_model_calls_and_fetches_official_page(monkeypatch):
    class DummyClient:
        def close(self):
            pass

    monkeypatch.setattr(lean.genai, "Client", lambda **kwargs: DummyClient())
    topic = {
        "title": "Acme Software Pricing Guide",
        "primary_keyword": "Acme pricing",
        "research_prompt": "Explain the documented Acme software pricing model.",
        "vendor_name": "Acme",
        "source_url": "https://acme.com/pricing",
    }
    article = _article(topic["title"])
    calls = []
    model_pairs = []
    monkeypatch.setenv("GEMINI_LEAN_MODEL", "gemini-3.8-flash")

    def fake_generate(client, prompt, primary_model, fallback_model, **kwargs):
        calls.append(prompt)
        model_pairs.append((primary_model, fallback_model))
        if len(calls) == 1:
            return json.dumps(topic), "test-flash"
        return article, "test-flash"

    monkeypatch.setattr(lean, "_generate", fake_generate)
    fetched = []

    def fake_fetch(url, domains):
        fetched.append((url, domains))
        return {
            "source_url": url,
            "checked_at": "2026-12-29T00:00:00+00:00",
            "content": "Acme official pricing page describes its software plans, billing options, feature limits, seat allowances, annual payment terms, and account administration details for customers evaluating the service.",
        }

    result = lean.generate_one_article(
        "crm-sales: site:acme.com official pricing",
        existing_titles=[],
        existing_articles=[],
        fetcher=fake_fetch,
        api_key="test-key",
    )
    assert len(calls) == 2
    assert model_pairs == [
        ("gemini-3.5-flash-lite", "gemini-3.5-flash-lite"),
        ("gemini-3.5-flash-lite", "gemini-3.5-flash-lite"),
    ]
    assert result["model_stages"] == 2
    assert result["maximum_api_attempts"] == 6
    assert result["quality"]["passed"] is True
    assert result["published"] is False
    assert fetched == [("https://acme.com/pricing", {"acme.com"})]


def test_quality_check_accepts_300_word_articles_and_warns_about_missing_headings():
    article = (
        "# Short but useful pricing note\n\n"
        + " ".join(["A concise explanation of documented pricing terms helps buyers compare plans and understand billing conditions."] * 35)
    )
    report = lean.validate_lean_article(
        article,
        "Short pricing note",
        "pricing note",
        "The official page describes plan details, billing basis, included usage, and conditions.",
        [],
    )
    assert report["passed"] is True
    assert report["word_count"] >= 300
    assert any("H2 headings" in warning for warning in report["warnings"])

def test_article_prompt_isolates_one_product_and_never_borrows_prices_between_families():
    topic = {
        "title": "Stripe Billing pricing guide",
        "primary_keyword": "Stripe Billing pricing",
        "research_prompt": "Explain Stripe Billing pricing only.",
        "vendor_name": "Stripe",
    }
    prompt = lean.build_article_prompt(
        topic,
        "https://stripe.com/billing/pricing",
        "Stripe Billing pricing details and separate Stripe products.",
    )
    assert "ONE product, service, or pricing family" in prompt
    assert "Never transfer a price or feature from one product family to another" in prompt
    assert "If the connection is ambiguous, omit the price rather than guess" in prompt


def test_quality_check_rejects_paraphrased_price_ranges_even_when_endpoints_match():
    article = _article() + (
        "\\n\\nThe published price range is $29–$99 per month, "
        "depending on the selected plan."
    )
    source = (
        "Acme pricing page lists plans from $29 to $99 per month, "
        "depending on the selected plan."
    )
    report = lean.validate_lean_article(
        article, "Acme Software Pricing Guide", "Acme pricing", source, []
    )
    assert report["passed"] is False
    assert any("verbatim match" in error for error in report["errors"])

def test_quality_check_rejects_reworded_starting_price_even_when_amount_matches():
    article = _article() + (
        "\\n\\nThe service starts at $29 per month; the actual price may be "
        "higher depending on plan selection and billing terms."
    )
    source = (
        "Acme pricing page states that the service starts at $29 per month. "
        "Actual pricing varies by selected plan."
    )
    report = lean.validate_lean_article(
        article, "Acme Software Pricing Guide", "Acme pricing", source, []
    )
    assert report["passed"] is False
    assert any("verbatim match" in error for error in report["errors"])

def test_quality_check_rejects_monthly_price_when_source_says_annual():
    article = _article() + "\n\nThe Pro plan costs $20 per month."
    source = "Pro plan: $20 per year."
    report = lean.validate_lean_article(
        article, "Acme Software Pricing Guide", "Acme pricing", source, []
    )
    assert report["passed"] is False
    assert any("Price wording is not an exact verbatim match" in error for error in report["errors"])


def test_quality_check_rejects_wrong_seat_basis_for_same_price():
    article = _article() + "\n\nThe Pro plan costs $20 per user per month."
    source = "Pro plan: $20 per seat per month."
    report = lean.validate_lean_article(
        article, "Acme Software Pricing Guide", "Acme pricing", source, []
    )
    assert report["passed"] is False
    assert any("Price wording is not an exact verbatim match" in error for error in report["errors"])


def test_quality_check_rejects_price_assigned_to_wrong_plan():
    article = _article() + "\n\nThe Pro plan costs $20 per month."
    source = "Starter plan: $20 per month."
    report = lean.validate_lean_article(
        article, "Acme Software Pricing Guide", "Acme pricing", source, []
    )
    assert report["passed"] is False
    assert any("Price wording is not an exact verbatim match" in error for error in report["errors"])


def test_quality_check_accepts_only_exact_matching_price_wording():
    article = _article() + "\n\nPro plan: $20 per seat per month."
    source = "Pro plan: $20 per seat per month."
    report = lean.validate_lean_article(
        article, "Acme Software Pricing Guide", "Acme pricing", source, []
    )
    assert report["passed"] is True


def test_quality_check_allows_original_explanation_around_exact_price_phrase():
    article = _article() + (
        "\\n\\nProfessional Plan is a useful fit for solo users. "
        "Starting at $19.99 per month when billed annually."
    )
    source = (
        "Professional Plan: Starting at $19.99 per month when billed annually."
    )
    report = lean.validate_lean_article(
        article, "Acme Software Pricing Guide", "Acme pricing", source, []
    )
    assert report["passed"] is True


def test_quality_check_rejects_changed_words_inside_price_phrase():
    article = _article() + (
        "\\n\\nProfessional Plan: Starting from $19.99 per month "
        "when billed annually."
    )
    source = (
        "Professional Plan: Starting at $19.99 per month when billed annually."
    )
    report = lean.validate_lean_article(
        article, "Acme Software Pricing Guide", "Acme pricing", source, []
    )
    assert report["passed"] is False
    assert any("verbatim match" in error for error in report["errors"])


def test_quality_check_rejects_semantically_equivalent_price_wording():
    article = _article() + "\n\nThe Pro plan costs $20 per user each month."
    source = "Pro plan: $20 per seat per month."
    report = lean.validate_lean_article(
        article, "Acme Software Pricing Guide", "Acme pricing", source, []
    )
    assert report["passed"] is False
    assert any("verbatim match" in error for error in report["errors"])

def test_generate_one_article_accepts_independent_publisher_evidence(monkeypatch):
    class DummyClient:
        def close(self):
            pass

    topic = {
        "title": "Acme Software Pricing Guide",
        "primary_keyword": "Acme pricing",
        "research_prompt": "Explain Acme's documented pricing model.",
        "vendor_name": "Acme",
        "source_url": "https://independent.example/research/acme-pricing",
    }
    monkeypatch.setattr(lean.genai, "Client", lambda **kwargs: DummyClient())
    monkeypatch.setattr(
        lean, "_generate",
        lambda *args, **kwargs: (_article(topic["title"]), "gemini-3.5-flash-lite"),
    )
    result = lean.generate_one_article(
        topic=topic,
        approved_domains=["independent.example"],
        vendor_domain=None,
        fetcher=lambda url, domains: {
            "source_url": url,
            "checked_at": "2026-12-30T00:00:00+00:00",
            "content": (
                "Independent research examines Acme software pricing, plan "
                "structures, billing options, feature limits, seat allowances, "
                "and account administration for business customers."
            ),
        },
        api_key="test-key",
    )
    assert result["quality"]["passed"] is True
    assert result["source"]["source_url"] == topic["source_url"]


def test_generate_one_article_reuses_topic_and_makes_only_one_writer_call(monkeypatch):
    class DummyClient:
        def close(self):
            pass

    topic = {
        "title": "Acme Software Pricing Guide",
        "primary_keyword": "Acme pricing",
        "research_prompt": "Explain the documented Acme software pricing model.",
        "vendor_name": "Acme",
        "source_url": "https://acme.com/pricing",
    }
    article = _article(topic["title"])
    calls = []
    monkeypatch.setattr(lean.genai, "Client", lambda **kwargs: DummyClient())

    def fake_generate(client, prompt, primary_model, fallback_model, **kwargs):
        calls.append(prompt)
        return article, "gemini-3.5-flash-lite"

    monkeypatch.setattr(lean, "_generate", fake_generate)

    result = lean.generate_one_article(
        seed_context="crm-sales: site:acme.com",
        topic=topic,
        approved_domains=["acme.com"],
        fetcher=lambda url, domains: {
            "source_url": url,
            "checked_at": "2026-12-30T00:00:00+00:00",
            "content": (
                "Acme official pricing page describes its software plans, billing "
                "options, feature limits, seat allowances, annual payment terms, "
                "and account administration details for customers evaluating it."
            ),
        },
        api_key="test-key",
    )

    assert len(calls) == 1
    assert result["model_stages"] == 1
    assert result["maximum_api_attempts"] == 3
    assert result["topic"] == topic


def test_generate_records_raw_model_output_and_token_usage(monkeypatch, tmp_path):
    class Usage:
        prompt_token_count = 321
        candidates_token_count = 145
        total_token_count = 466
        thoughts_token_count = 0

    class Response:
        text = '{"title":"A useful SaaS topic"}'
        usage_metadata = Usage()

    monkeypatch.setenv("QUEUE_FREE_DEBUG_PATH", str(tmp_path / "debug.jsonl"))
    monkeypatch.setattr(
        lean,
        "generate_content_with_fallback",
        lambda *args, **kwargs: (Response(), "gemini-3.5-flash-lite"),
    )

    output, model = lean._generate(
        object(), "test prompt", "gemini-3.5-flash-lite",
        "gemini-3.5-flash-lite", stage="topic_generation",
    )

    record = json.loads((tmp_path / "debug.jsonl").read_text().splitlines()[0])
    assert output == Response.text
    assert model == "gemini-3.5-flash-lite"
    assert record["stage"] == "topic_generation"
    assert record["raw_output"] == Response.text
    assert record["usage"]["prompt_tokens"] == 321
    assert record["usage"]["output_tokens"] == 145
    assert record["usage"]["total_tokens"] == 466


def test_quality_check_matches_verbatim_price_text_after_adjacent_plan_heading():
    article = _article() + (
        "\n\nProfessional Plan\nStarting at $19.99 per month when billed annually."
    )
    source = "Professional Plan\nStarting at $19.99 per month when billed annually."
    report = lean.validate_lean_article(
        article, "Acme Software Pricing Guide", "Acme pricing", source, []
    )
    assert report["passed"] is True

def test_quality_check_does_not_carry_unrelated_text_into_price_context():
    article = _article() + "\n\nThe Pro plan costs $20 per month."
    source = "Contact our sales team for product information.\nStarter plan: $20 per month."
    report = lean.validate_lean_article(
        article, "Acme Software Pricing Guide", "Acme pricing", source, []
    )
    assert report["passed"] is False
    assert any("Price wording is not an exact verbatim match" in error for error in report["errors"])


TOPIC = {
    "title": "Vendor X pricing guide",
    "primary_keyword": "Vendor X pricing",
    "research_prompt": "Explain Vendor X pricing options.",
    "vendor_name": "Vendor X",
    "source_url": "https://vendor.example/pricing",
}


def test_generate_one_article_tries_next_source_when_first_fetch_fails(monkeypatch):
    from src import lean_article_pipeline

    class DummyClient:
        def close(self):
            pass

    monkeypatch.setattr(lean_article_pipeline.genai, "Client", lambda **kwargs: DummyClient())
    monkeypatch.setattr(lean_article_pipeline, "gemini_http_options", lambda: None)
    monkeypatch.setattr(
        lean_article_pipeline,
        "_generate",
        lambda *args, **kwargs: (
            "# Vendor X pricing\\n\\n" + ("Buyers can compare Vendor X service options by reviewing requirements, checking support availability, understanding account setup, and confirming current terms directly with the provider. " * 35),
            "gemini-3.5-flash-lite",
        ),
    )
    calls = []

    def fetcher(url, domains):
        calls.append(url)
        if url == TOPIC["source_url"]:
            raise ValueError("page too large")
        return {
            "source_url": url,
            "checked_at": "2026-12-30T00:00:00Z",
            "content": (
                "Vendor X provides several service options for business customers. "
                "The public page describes account setup, support availability, "
                "usage administration, and plan selection details for buyers."
            ),
        }

    result = lean_article_pipeline.generate_one_article(
        topic=dict(TOPIC),
        approved_domains=["vendor.example", "research.example"],
        candidate_source_urls=["https://research.example/vendor-x-pricing"],
        fetcher=fetcher,
        api_key="test-key",
    )

    assert calls == [
        TOPIC["source_url"],
        "https://research.example/vendor-x-pricing",
    ]
    assert result["source"]["source_url"] == "https://research.example/vendor-x-pricing"
    assert result["quality"]["passed"] is True


def test_article_prompt_includes_deterministic_price_evidence_allowlist():
    topic = {
        "title": "Acme pricing guide",
        "primary_keyword": "Acme pricing",
        "research_prompt": "Explain Acme pricing.",
        "vendor_name": "Acme",
    }
    prompt = lean.build_article_prompt(
        topic,
        "https://acme.example/pricing",
        "Professional Plan\\nStarting at $19.99 per month when billed annually.",
    )
    assert "DETERMINISTIC PRICE EVIDENCE EXTRACTED FROM THE SOURCE" in prompt
    assert "USD 19.99" in prompt
    assert "plan=professional" in prompt
    assert "period=monthly" in prompt
    assert "commitment=annual_commitment" in prompt
    assert "Do not add any numeric price that is absent from the extracted list." in " ".join(prompt.split())


def test_article_prompt_forbids_prices_when_source_has_no_extracted_price():
    topic = {
        "title": "Acme pricing guide",
        "primary_keyword": "Acme pricing",
        "research_prompt": "Explain Acme pricing.",
        "vendor_name": "Acme",
    }
    prompt = lean.build_article_prompt(
        topic,
        "https://acme.example/pricing",
        "Acme describes its plans and features but gives no public prices.",
    )
    assert "No complete pricing claims were extracted" in prompt
    assert "Do not state numeric prices." in prompt

 
def test_quality_check_rejects_articles_below_300_words():
    report = lean.validate_lean_article(
        " ".join(["word"] * 299), "Short article", "word", "A separate source.", []
    )
    assert report["passed"] is False
    assert any("300-word minimum" in error for error in report["errors"])


def test_quality_check_accepts_exactly_300_words():
    report = lean.validate_lean_article(
        " ".join(["word"] * 300), "Short article", "word", "A separate source.", []
    )
    assert report["passed"] is True


def test_source_relevance_rejects_an_unrelated_vendor_page():
    topic = {
        "title": "Zendesk pricing guide",
        "primary_keyword": "Zendesk pricing",
        "research_prompt": "Explain Zendesk support plan pricing and features.",
        "vendor_name": "Zendesk",
    }
    unrelated = "Pipedrive billing help explains CRM subscriptions, account setup, and sales features."
    assert lean._source_matches_topic(topic, "https://pipedrive.com/help/billing", unrelated) is False


def test_source_relevance_accepts_a_relevant_independent_page():
    topic = {
        "title": "Zendesk pricing guide",
        "primary_keyword": "Zendesk pricing",
        "research_prompt": "Explain Zendesk support plan pricing and features.",
        "vendor_name": "Zendesk",
    }
    source = "Independent analysis of Zendesk support plans, pricing structure, ticket management, and customer service features."
    assert lean._source_matches_topic(topic, "https://research.example/zendesk", source) is True


def test_price_extractor_does_not_assign_first_plan_when_multiple_plans_share_a_line():
    claims = lean._price_claims("Starter plan $10 and Pro plan $20 per month")
    assert len(claims) == 2
    assert all(claim[4] == "unspecified" for claim in claims)
