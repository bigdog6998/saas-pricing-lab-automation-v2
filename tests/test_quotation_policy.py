import inspect

from src import article_repair_agent, article_writer, evidence_assistant, gemini_research
from src.quotation_policy import QUOTATION_INTEGRITY_POLICY


def test_shared_no_direct_quotation_contract_covers_all_pipeline_roles():
    policy = QUOTATION_INTEGRITY_POLICY
    for phrase in (
        "main drafting writer must not invent, introduce, or reproduce direct",
        "It should explain supported information in original wording",
        "replace the quotation and",
        "original, unquoted paraphrase",
        "clickable citation to the matching source",
        "Ledger excerpts are internal evidence only.",
        "carefully paraphrase a claim",
        "matching validated official source",
        "DIRECT ledger",
        "repair stage MUST re-read the complete ORIGINAL ARTICLE",
        "The deterministic quotation validator is authoritative",
        "Research, independent fact-checking, citation verification, specialist",
        "final approval remain mandatory",
        "Repair cannot approve its own work or bypass any gate",
        "Finished article prose must not retain direct quotations",
        "Every factual paraphrase still requires independent claim-level evidence",
    ):
        assert phrase in policy


def test_every_ai_stage_injects_the_shared_no_quotation_contract():
    for module in (
        gemini_research,
        article_writer,
        article_repair_agent,
        evidence_assistant,
    ):
        source = inspect.getsource(module)
        assert "from .quotation_policy import QUOTATION_INTEGRITY_POLICY" in source
        assert "{QUOTATION_INTEGRITY_POLICY}" in source


def test_writer_and_repair_prompts_prohibit_published_quotes():
    writer_source = inspect.getsource(article_writer)
    repair_source = inspect.getsource(article_repair_agent)

    assert "NO-DIRECT-QUOTATION RULE" in writer_source
    assert "ORIGINAL-QUOTATION REPAIR RULE" in repair_source
    assert "matching DIRECT ledger entry" in repair_source
    assert "original, unquoted paraphrase" in repair_source
    assert "internal evidence only" in repair_source


def test_internal_evidence_excerpt_verification_remains_mandatory():
    evidence_source = inspect.getsource(evidence_assistant)

    assert "A direct claim-ledger quotation does not match its fetched source." in evidence_source
    assert "An internal evidence excerpt" in evidence_source
    assert "complete fetched source" in evidence_source
