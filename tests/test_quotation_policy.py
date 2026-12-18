import pytest

from src.quotation_policy import QUOTATION_INTEGRITY_POLICY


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
