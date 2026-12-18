import inspect

import pytest

from src import article_repair_agent, article_writer, evidence_assistant, gemini_research
from src.quotation_policy import QUOTATION_INTEGRITY_POLICY
from src.article_pipeline import _validate_article_quote_integrity


def test_shared_quotation_contract_covers_all_pipeline_roles():
    policy = QUOTATION_INTEGRITY_POLICY
    for phrase in (
        "Research may mark a claim DIRECT only",
        "The claim ledger is the only permitted source of quotations",
        "Reviewers must independently compare every article quotation",
        "The publisher is a final fail-closed handoff",
        "must not relax, reinterpret, or bypass any evidence rule",
    ):
        assert phrase in policy


def test_pipeline_rechecks_quotes_against_original_source_and_direct_ledger():
    record = {
        "source_url": "https://example.com/pricing",
        "source_content": "The Starter plan costs $20 per month.",
        "claim_evidence_map": [{
            "claim": "Starter costs $20 monthly.",
            "source_url": "https://example.com/pricing",
            "quote": "The Starter plan costs $20 per month.",
            "qualification": "Monthly billing.",
            "evidence_status": "DIRECT",
        }],
    }
    _validate_article_quote_integrity(
        'The vendor states, "The Starter plan costs $20 per month." [Source](https://example.com/pricing)',
        record,
    )
    with pytest.raises(ValueError, match="not_found_in_fetched_source"):
        _validate_article_quote_integrity(
            'The vendor states, "The Starter plan costs $21 per month." [Source](https://example.com/pricing)',
            record,
        )



def test_shared_contract_explicitly_binds_verbatim_quote_behavior_to_every_stage():
    policy = QUOTATION_INTEGRITY_POLICY
    for phrase in (
        "EVERY AI stage that researches, drafts, repairs, reviews, or approves",
        "Copy a selected quotation directly from the exact_quote field",
        "do not explain it",
        "Quotation marks may contain only the exact source passage",
        "A quotation correction must first use an exact matching DIRECT ledger passage",
        "must never instruct the model to paraphrase as a substitute quotation",
    ):
        assert phrase in policy



def test_every_ai_stage_injects_the_shared_quotation_contract():
    for module in (
        gemini_research,
        article_writer,
        article_repair_agent,
        evidence_assistant,
    ):
        source = inspect.getsource(module)
        assert "from .quotation_policy import QUOTATION_INTEGRITY_POLICY" in source
        assert "{QUOTATION_INTEGRITY_POLICY}" in source
