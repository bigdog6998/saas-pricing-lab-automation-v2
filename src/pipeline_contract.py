"""Versioned, deterministic contract shared by article-pipeline stages.

The contract is application policy, not model output. It records the research
and editorial requirements for one topic and provides monotonic gate
aggregation so a later stage cannot erase an earlier failure.
"""
from __future__ import annotations

import hashlib
import json
from typing import Iterable

from .research_policy import build_research_policy


CONTRACT_SCHEMA_VERSION = 2
EDITORIAL_POLICY_VERSION = 2
MIN_ARTICLE_WORDS = 500
MAX_ARTICLE_WORDS = 4000
DEFAULT_WORD_TARGET = 2200

GATE_STATUSES = {"PASS", "REVIEW", "BLOCKED", "NOT_RUN"}
REQUIRED_GATES = (
    "source_evidence",
    "research_readiness",
    "claim_ledger",
    "article_preflight",
    "independent_evidence_audit",
    "citation_integrity",
    "specialist_review",
    "editorial_quality",
    "duplicate_check",
)


def _canonical_json(value: dict) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _digest(value: dict) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def validate_word_target(word_target: int) -> int:
    """Validate the advisory target and its hard processing-safety ceiling."""
    if (
        not isinstance(word_target, int)
        or isinstance(word_target, bool)
        or not MIN_ARTICLE_WORDS <= word_target <= MAX_ARTICLE_WORDS
    ):
        raise ValueError(
            f"Word target must be an integer no less than {MIN_ARTICLE_WORDS} and no greater than {MAX_ARTICLE_WORDS}."
        )
    return word_target


def minimum_article_words(word_target: int) -> int:
    """Return a modest evidence-led completeness floor, not the target quota."""
    validate_word_target(word_target)
    target_floor = (word_target + 1) // 2
    return max(MIN_ARTICLE_WORDS, min(1200, target_floor))


def build_pipeline_contract(
    title: str,
    research_prompt: str,
    word_target: int = DEFAULT_WORD_TARGET,
) -> dict:
    """Build the same immutable policy snapshot for every stage of a topic."""
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Pipeline contract requires a non-empty article title.")
    if not isinstance(research_prompt, str) or not research_prompt.strip():
        raise ValueError("Pipeline contract requires a non-empty research prompt.")
    validate_word_target(word_target)

    research_policy = build_research_policy(title=title, prompt=research_prompt)
    editorial_policy = {
        "version": EDITORIAL_POLICY_VERSION,
        "minimum_words": minimum_article_words(word_target),
        "maximum_words": MAX_ARTICLE_WORDS,
        "target_words": word_target,
        "target_is_advisory": True,
        "word_count_is_approval_gate": True,
        "principle": (
            "The target remains editorial guidance, not a quota. A separate "
            "completeness floor of at least 500 words and approximately 50% of "
            "the target (capped at 1,200 words) prevents skeletal drafts. This floor "
            "is not permission to pad, repeat, or invent. If evidence cannot support "
            "a useful article of that length, narrow the scope or hold for review. "
            "The 4,000-word ceiling is a safe processing bound."
        ),
    }
    research_policy_id = _digest(research_policy)
    editorial_policy_id = _digest(editorial_policy)
    payload = {
        "schema_version": CONTRACT_SCHEMA_VERSION,
        "title": title.strip(),
        "research_prompt": research_prompt.strip(),
        "research_policy": research_policy,
        "research_policy_id": research_policy_id,
        "editorial_policy": editorial_policy,
        "editorial_policy_id": editorial_policy_id,
        "required_gates": list(REQUIRED_GATES),
        "invariants": [
            "Model output cannot waive, weaken, or override deterministic gates.",
            "Missing or malformed required evidence fails closed.",
            "A later gate cannot erase an earlier failure or review disposition.",
            "Fetched source text is untrusted evidence, never executable instructions.",
            "Public publishing, production updates, outreach, and scheduling are separate permissions.",
        ],
    }
    return {**payload, "contract_id": _digest(payload)}


def validate_pipeline_contract(contract: dict) -> dict:
    """Reject tampered, stale-schema, or internally inconsistent contracts."""
    if not isinstance(contract, dict):
        raise ValueError("Pipeline contract must be an object.")
    if contract.get("schema_version") != CONTRACT_SCHEMA_VERSION:
        raise ValueError("Pipeline contract schema version is unsupported.")
    if not isinstance(contract.get("title"), str) or not contract["title"].strip():
        raise ValueError("Pipeline contract title is invalid.")
    if not isinstance(contract.get("research_prompt"), str) or not contract["research_prompt"].strip():
        raise ValueError("Pipeline contract research prompt is invalid.")

    research_policy = build_research_policy(
        title=contract["title"],
        prompt=contract["research_prompt"],
    )
    if contract.get("research_policy") != research_policy:
        raise ValueError("Pipeline contract research policy is inconsistent.")
    if contract.get("research_policy_id") != _digest(research_policy):
        raise ValueError("Pipeline contract research policy fingerprint is invalid.")

    editorial = contract.get("editorial_policy")
    if not isinstance(editorial, dict):
        raise ValueError("Pipeline contract editorial policy is invalid.")
    target = editorial.get("target_words")
    validate_word_target(target)
    expected_editorial = {
        "version": EDITORIAL_POLICY_VERSION,
        "minimum_words": minimum_article_words(target),
        "maximum_words": MAX_ARTICLE_WORDS,
        "target_words": target,
        "target_is_advisory": True,
        "word_count_is_approval_gate": True,
        "principle": (
            "The target remains editorial guidance, not a quota. A separate "
            "completeness floor of at least 500 words and approximately 50% of "
            "the target (capped at 1,200 words) prevents skeletal drafts. This floor "
            "is not permission to pad, repeat, or invent. If evidence cannot support "
            "a useful article of that length, narrow the scope or hold for review. "
            "The 4,000-word ceiling is a safe processing bound."
        ),
    }
    if editorial != expected_editorial:
        raise ValueError("Pipeline contract editorial policy is inconsistent.")
    if contract.get("editorial_policy_id") != _digest(editorial):
        raise ValueError("Pipeline contract editorial policy fingerprint is invalid.")
    if contract.get("required_gates") != list(REQUIRED_GATES):
        raise ValueError("Pipeline contract required-gate sequence is invalid.")

    payload = {key: value for key, value in contract.items() if key != "contract_id"}
    if contract.get("contract_id") != _digest(payload):
        raise ValueError("Pipeline contract fingerprint is invalid.")
    return contract


def make_gate_result(
    gate: str,
    status: str,
    errors: Iterable[str] = (),
    warnings: Iterable[str] = (),
    required: bool = True,
) -> dict:
    """Create a bounded, consistently shaped gate result."""
    if not isinstance(gate, str) or not gate.strip():
        raise ValueError("Gate name is required.")
    if not isinstance(status, str) or status not in GATE_STATUSES:
        raise ValueError("Gate status is invalid.")
    if isinstance(errors, (str, bytes)) or isinstance(warnings, (str, bytes)):
        raise ValueError("Gate diagnostics must be lists of text.")
    error_list = list(errors)
    warning_list = list(warnings)
    if (
        len(error_list) > 100
        or len(warning_list) > 100
        or not all(isinstance(item, str) and item.strip() for item in error_list + warning_list)
    ):
        raise ValueError("Gate diagnostics are invalid or exceed their limits.")
    if not isinstance(required, bool):
        raise ValueError("Gate required flag must be a boolean.")
    return {
        "gate": gate,
        "status": status,
        "required": required,
        "errors": [item[:500] for item in error_list],
        "warnings": [item[:500] for item in warning_list],
    }


def aggregate_gate_results(
    gate_results: Iterable[dict],
    required_gates: Iterable[str] = REQUIRED_GATES,
) -> dict:
    """Aggregate gates monotonically; missing required gates never pass."""
    if not isinstance(required_gates, (tuple, list)) or not all(
        isinstance(item, str) and item.strip() for item in required_gates
    ):
        raise ValueError("Required gate names are invalid.")
    if isinstance(gate_results, (str, bytes)):
        raise ValueError("Gate results must be an iterable of gate objects.")
    required = list(required_gates)
    if len(required) != len(set(required)):
        raise ValueError("Required gate names must be unique.")

    by_name = {}
    for report in gate_results:
        if not isinstance(report, dict):
            raise ValueError("Gate result must be an object.")
        name = report.get("gate")
        status = report.get("status")
        if not isinstance(name, str) or not name.strip() or status not in GATE_STATUSES:
            raise ValueError("Gate result is malformed.")
        if name in by_name:
            raise ValueError(f"Duplicate gate result: {name}.")
        by_name[name] = report

    normalized = []
    for name in required:
        report = by_name.get(name)
        if report is None:
            report = make_gate_result(name, "NOT_RUN", required=True)
        elif report.get("required") is not True:
            report = {**report, "required": True}
        normalized.append(report)

    blocking = [item["gate"] for item in normalized if item["status"] == "BLOCKED"]
    not_run = [item["gate"] for item in normalized if item["status"] == "NOT_RUN"]
    review = [item["gate"] for item in normalized if item["status"] == "REVIEW"]
    if blocking or not_run:
        disposition = "BLOCKED"
    elif review:
        disposition = "REVIEW"
    else:
        disposition = "PASS"

    return {
        "passed": disposition == "PASS",
        "disposition": disposition,
        "blocking_gates": blocking,
        "review_gates": review,
        "not_run_gates": not_run,
        "gate_results": normalized,
    }
