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
    assert first["editorial_policy"]["maximum_words"] is None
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


@pytest.mark.parametrize("value", [True, False, 0, 499, 4001, "800", None])
def test_word_target_rejects_invalid_or_unsafe_guidance_targets(value):
    with pytest.raises(ValueError):
        validate_word_target(value)


@pytest.mark.parametrize("value", [500, 800, 1800, 2200, 4000])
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


def test_fact_check_integrity_is_a_required_publication_gate():
    reports = [make_gate_result(name, "PASS") for name in REQUIRED_GATES]
    reports[REQUIRED_GATES.index("fact_check_integrity")] = make_gate_result(
        "fact_check_integrity", "BLOCKED", errors=["Sentence coverage mismatch."]
    )
    result = aggregate_gate_results(reports)
    assert result["passed"] is False
    assert "fact_check_integrity" in result["blocking_gates"]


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
    [(500, 300), (800, 300), (1500, 300), (1800, 300), (2200, 300), (4000, 300)],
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
    repair_prompt = render_stage_instructions(contract, "targeted_repair")
    assert "minimal exact patch" in repair_prompt
    assert "Do not rewrite, rephrase, polish, regenerate" in repair_prompt


def test_contract_distinguishes_writer_quote_ban_from_repair_paraphrase_replacement():
    contract = build_pipeline_contract("SaaS Pricing Models", "Market-wide pricing models.")
    instructions = " ".join(contract["mandatory_instructions"]).casefold()
    assert "drafting writer must not introduce direct quotations" in instructions
    assert "finished article prose must not retain direct quotations" in instructions
    assert "original, unquoted paraphrase" in instructions
    assert "matching direct claim-ledger entry" in instructions
    assert "re-read the complete original article" in instructions
    repair_instructions = render_stage_instructions(contract, "targeted_repair").casefold()
    assert "otherwise remove the failed sentence" in repair_instructions
    assert "neutral connective prose" not in repair_instructions
    assert "never present paraphrase as source wording" in instructions


def test_contract_rejects_changed_stage_specific_instructions():
    contract = build_pipeline_contract("SaaS Pricing Models", "Market-wide pricing models.")
    changed = copy.deepcopy(contract)
    changed["stage_specific_instructions"]["targeted_repair"] = "Rewrite the article."
    with pytest.raises(ValueError, match="stage-specific instructions"):
        validate_pipeline_contract(changed)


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


def test_quotation_policy_is_carried_into_every_relevant_stage():
    contract = build_pipeline_contract(
        "SaaS Pricing Models",
        "Explain market-wide pricing models using verified evidence.",
    )
    for stage in (
        "article_drafting",
        "independent_fact_check",
        "targeted_repair",
        "post_repair_evidence_audit",
        "specialist_review",
        "final_quality_gate",
    ):
        rendered = render_stage_instructions(contract, stage).casefold()
        assert "quotation" in rendered
        assert "direct" in rendered and "claim-ledger" in rendered
    repair = render_stage_instructions(contract, "targeted_repair").casefold()
    assert "complete original article" in repair
    assert "introduce a quotation" in repair
    assert "remove it" in repair or "remove the sentence" in repair


def test_contract_schema_version_is_bumped_for_shared_quote_policy_change():
    contract = build_pipeline_contract("SaaS Pricing Models", "Market-wide pricing models.")
    assert contract["schema_version"] == 7
    assert validate_pipeline_contract(contract) == contract
