import copy

import pytest

from src.pipeline_contract import (
    DEFAULT_WORD_TARGET,
    REQUIRED_GATES,
    aggregate_gate_results,
    build_pipeline_contract,
    make_gate_result,
    validate_pipeline_contract,
    validate_word_target,
    minimum_article_words,
    count_article_words,
    MAX_ARTICLE_WORDS,
    required_section_headings,
    render_stage_instructions,
    STAGE_SEQUENCE,
    MANDATORY_STAGE_INSTRUCTIONS,
)


def test_pipeline_contract_is_deterministic_and_versioned():
    first = build_pipeline_contract(
        "SaaS Pricing Models",
        "Explain market-wide SaaS pricing models and buyer trade-offs.",
    )
    second = build_pipeline_contract(
        "SaaS Pricing Models",
        "Explain market-wide SaaS pricing models and buyer trade-offs.",
    )
    assert first == second
    assert first["contract_id"]
    assert first["research_policy"]["topic_class"] == "market_research"
    assert first["editorial_policy"]["target_words"] == DEFAULT_WORD_TARGET
    assert first["editorial_policy"]["target_is_advisory"] is True
    assert first["editorial_policy"]["word_count_is_approval_gate"] is True
    assert first["editorial_policy"]["minimum_words"] == 300
    assert first["editorial_policy"]["maximum_words"] == MAX_ARTICLE_WORDS == 1200
    assert first["required_gates"] == list(REQUIRED_GATES)
    assert validate_pipeline_contract(first) == first


def test_contract_uses_one_page_minimum_for_narrow_vendor_pricing_policy():
    contract = build_pipeline_contract(
        "Acme CRM Pricing",
        "Verify current Acme CRM plans and published prices.",
    )
    assert contract["research_policy"]["topic_class"] == "first_party_product_facts"
    assert contract["research_policy"]["minimum_sources"] == 1


def test_contract_fingerprints_reject_tampering():
    contract = build_pipeline_contract("SaaS Pricing Models", "Market-wide pricing models.")
    changed = copy.deepcopy(contract)
    changed["research_policy"]["minimum_sources"] = 3
    with pytest.raises(ValueError, match="research policy is inconsistent"):
        validate_pipeline_contract(changed)


@pytest.mark.parametrize("value", [True, False, 0, 499, 1201, "800", None])
def test_word_target_rejects_invalid_or_unsafe_guidance_targets(value):
    with pytest.raises(ValueError):
        validate_word_target(value)


@pytest.mark.parametrize("value", [500, 800, 1100, 1200])
def test_word_target_accepts_advisory_guidance_targets(value):
    assert validate_word_target(value) == value


def test_all_required_gates_must_pass():
    reports = [
        make_gate_result(name, "PASS")
        for name in REQUIRED_GATES
    ]
    result = aggregate_gate_results(reports)
    assert result["passed"] is True
    assert result["disposition"] == "PASS"


def test_missing_required_gate_fails_closed_as_not_run():
    reports = [
        make_gate_result(name, "PASS")
        for name in REQUIRED_GATES[:-1]
    ]
    result = aggregate_gate_results(reports)
    assert result["passed"] is False
    assert result["disposition"] == "BLOCKED"
    assert result["not_run_gates"] == [REQUIRED_GATES[-1]]


def test_later_pass_cannot_override_earlier_block():
    reports = [
        make_gate_result(name, "PASS")
        for name in REQUIRED_GATES
    ]
    reports[0] = make_gate_result(REQUIRED_GATES[0], "BLOCKED", errors=["Unsafe evidence"])
    result = aggregate_gate_results(reports)
    assert result["disposition"] == "BLOCKED"
    assert result["blocking_gates"] == [REQUIRED_GATES[0]]


def test_review_is_not_approval():
    reports = [
        make_gate_result(name, "PASS")
        for name in REQUIRED_GATES
    ]
    reports[3] = make_gate_result(REQUIRED_GATES[3], "REVIEW", warnings=["Needs review"])
    result = aggregate_gate_results(reports)
    assert result["passed"] is False
    assert result["disposition"] == "REVIEW"
    assert result["review_gates"] == [REQUIRED_GATES[3]]


def test_duplicate_gate_reports_are_rejected():
    report = make_gate_result(REQUIRED_GATES[0], "PASS")
    with pytest.raises(ValueError, match="Duplicate gate"):
        aggregate_gate_results([report, report])


def test_gate_diagnostics_are_bounded():
    report = make_gate_result("source_evidence", "BLOCKED", errors=["x" * 600])
    assert len(report["errors"][0]) == 500



@pytest.mark.parametrize(
    ("target", "minimum"),
    [(500, 300), (800, 300), (1100, 300), (1200, 300)],
)
def test_minimum_article_length_is_fixed_at_300_words(target, minimum):
    assert minimum_article_words(target) == minimum


def test_contract_contains_one_strict_rule_set_for_every_stage():
    contract = build_pipeline_contract(
        "SaaS Pricing Models",
        "Explain market-wide SaaS pricing models and buyer trade-offs.",
    )
    assert contract["stage_sequence"] == list(STAGE_SEQUENCE)
    assert contract["mandatory_instructions"] == list(MANDATORY_STAGE_INSTRUCTIONS)
    assert contract["mandatory_instructions_id"]
    rendered = [render_stage_instructions(contract, stage) for stage in STAGE_SEQUENCE]
    assert all(contract["contract_id"] in prompt for prompt in rendered)
    assert all("mandatory" in prompt.casefold() for prompt in rendered)
    assert all("HANDOFF REQUIREMENT" in prompt for prompt in rendered)
    assert all("Never invent" in prompt for prompt in rendered)


def test_contract_rejects_missing_or_changed_mandatory_rules():
    contract = build_pipeline_contract("SaaS Pricing Models", "Market-wide pricing models.")
    changed = copy.deepcopy(contract)
    changed["mandatory_instructions"] = changed["mandatory_instructions"][:-1]
    with pytest.raises(ValueError, match="mandatory instructions"):
        validate_pipeline_contract(changed)


def test_unknown_stage_cannot_receive_a_partial_contract_prompt():
    contract = build_pipeline_contract("SaaS Pricing Models", "Market-wide pricing models.")
    with pytest.raises(ValueError, match="Unknown pipeline stage"):
        render_stage_instructions(contract, "invented_stage")


@pytest.mark.parametrize(
    ("words", "headings"),
    [(300, 1), (499, 1), (500, 2), (1199, 2), (1200, 3)],
)
def test_tiered_heading_requirements_match_hard_length_policy(words, headings):
    assert required_section_headings(words) == headings


def test_canonical_word_count_excludes_urls_source_labels_code_and_reference_section():
    fence = "\x60" * 3
    article = (
        "# Pricing guide\n\n"
        "A useful article has twenty words here for the reader and the buyer. "
        "[Source 1](https://example.com/pricing)\n\n"
        + fence + "python\nignored_code_words = True\n" + fence + "\n\n"
        "## Sources\n\n"
        "Reference material should not count toward the article length."
    )
    assert count_article_words(article) == 15


def test_canonical_word_count_rejects_non_text():
    with pytest.raises(ValueError, match="must be text"):
        count_article_words(None)
