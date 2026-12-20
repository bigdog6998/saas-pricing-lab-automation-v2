import inspect

from src import article_repair_agent, article_writer, evidence_assistant, gemini_research
from src.quotation_policy import QUOTATION_INTEGRITY_POLICY


def test_shared_no_direct_quotation_contract_covers_all_pipeline_roles():
    policy = QUOTATION_INTEGRITY_POLICY
    for phrase in (
        "main drafting writer must not invent, introduce, or reproduce direct",
        "Explain supported information in original wording",
        "Cite each vendor-specific factual claim",
        "exact source excerpts internally",
        "never be pasted into an article",
        "verify every DIRECT claim against a contiguous",
        "repair stage MUST re-read the complete ORIGINAL ARTICLE",
        "Independent reviewers must verify each factual sentence",
        "research, independent fact-checking, citation verification, specialist",
        "publisher remains a fail-closed handoff",
        "approval gates remain mandatory",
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
    assert "ORIGINAL-QUOTATION CORRECTION RULE" in repair_source
    assert "matching DIRECT ledger entry" in repair_source\n    assert "correct it to the exact" in repair_source
    assert "Exact source passages in the ledger are internal evidence only" in repair_source


def test_internal_evidence_excerpt_verification_remains_mandatory():
    evidence_source = inspect.getsource(evidence_assistant)

    assert "A direct claim-ledger quotation does not match its fetched source." in evidence_source
    assert "An internal evidence excerpt" in evidence_source
    assert "complete fetched source" in evidence_source
