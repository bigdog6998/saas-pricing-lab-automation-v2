"""Structured handoff from independent sentence audit to precision repair.

This module preserves exact original sentences and never rewrites, upgrades a
verdict, creates evidence, or grants approval.
"""
from collections import Counter

from .evidence_assistant import article_sentences


MAX_FINDINGS = 300
MAX_SENTENCE_CHARS = 30_000
MAX_QUOTE_CHARS = 1_000
MAX_SOURCE_URL_CHARS = 2_048
MAX_REASON_CHARS = 400


def _normalise(sentence):
    return " ".join(sentence.split()).casefold()


def build_fact_check_report(article, evidence_audit, research_record):
    """Build sentence-level corrections plus explicit audit-integrity issues."""
    if not isinstance(article, str) or not article.strip():
        raise ValueError("Fact checker requires a non-empty writer draft.")
    if not isinstance(evidence_audit, dict) or not isinstance(evidence_audit.get("passed"), bool):
        raise ValueError("Fact checker requires a completed independent evidence audit.")
    if not isinstance(research_record, dict):
        raise ValueError("Fact checker requires the validated research record.")

    article_items = article_sentences(article)
    reviewed = evidence_audit.get("sentences")
    if not isinstance(reviewed, list) or len(reviewed) > MAX_FINDINGS:
        raise ValueError("Fact checker received an invalid sentence audit.")

    findings = []
    for index, item in enumerate(reviewed, start=1):
        if not isinstance(item, dict):
            raise ValueError("Fact checker received a malformed sentence audit.")
        sentence = item.get("text")
        verdict = item.get("verdict")
        if not isinstance(sentence, str) or not sentence.strip():
            raise ValueError("Fact checker received an empty sentence record.")
        if verdict not in {"supported", "unsupported", "uncertain", "non_factual"}:
            raise ValueError("Fact checker received an unknown evidence verdict.")

        finding = {
            "sentence_number": index,
            "sentence": sentence,
            "verdict": verdict,
            "source_url": item.get("source_url", "")[:MAX_SOURCE_URL_CHARS] if isinstance(item.get("source_url"), str) else "",
            "evidence_quote": item.get("quote", "")[:MAX_QUOTE_CHARS]
                if isinstance(item.get("quote"), str) else "",
            "reason": item.get("reason", "")[:MAX_REASON_CHARS]
                if isinstance(item.get("reason"), str) else "",
        }
        finding["issue_type"] = {
            "supported": "verified_fact",
            "unsupported": "unsupported_fact",
            "uncertain": "insufficient_or_ambiguous_evidence",
            "non_factual": "editorial_advice",
        }[verdict]
        finding["repair_action"] = {
            "supported": "preserve",
            "unsupported": "correct_exact_sentence_or_remove",
            "uncertain": "verify_exact_sentence_or_remove",
            "non_factual": "retain_only_without_vendor_assertion",
        }[verdict]

        if verdict == "supported":
            finding["instruction"] = "KEEP: preserve the supported meaning and its qualifications; do not broaden the claim."
        elif verdict == "non_factual":
            finding["instruction"] = "KEEP AS GENERAL ADVICE only if it does not imply a vendor or product fact."
        else:
            finding["instruction"] = (
                "FIX: use only the supplied official evidence to correct this exact claim. "
                "If the evidence does not establish it, remove the claim or clearly say the "
                "supplied source does not state it. Do not guess or substitute another fact."
            )
        findings.append(finding)

    expected = Counter(_normalise(item) for item in article_items)
    actual = Counter(
        _normalise(item["text"]) for item in reviewed
        if isinstance(item, dict) and isinstance(item.get("text"), str)
    )
    missing = sum((expected - actual).values())
    unexpected = sum((actual - expected).values())
    article_duplicates = sum(max(0, count - 1) for count in expected.values())
    audit_duplicates = sum(max(0, count - 1) for count in actual.values())

    audit_errors = evidence_audit.get("errors", [])
    if not isinstance(audit_errors, list):
        audit_errors = ["Evidence audit returned malformed error diagnostics."]
    audit_errors = [str(error)[:300] for error in audit_errors[:30]]

    audit_issues = []
    if missing or unexpected:
        audit_issues.append({
            "type": "sentence_coverage_mismatch",
            "missing_article_sentences": missing,
            "unexpected_audit_sentences": unexpected,
            "instruction": (
                "HOLD: sentence coverage is incomplete. Do not rewrite the article to "
                "hide or reshape claims. Repair the audit handoff, then rerun the "
                "independent evidence audit before any approval."
            ),
        })
    if audit_duplicates:
        audit_issues.append({
            "type": "duplicate_audit_records",
            "duplicate_records": audit_duplicates,
            "instruction": (
                "HOLD: the evidence auditor repeated sentence records. Do not rewrite "
                "the article to compensate. Correct the audit record and rerun it."
            ),
        })
    if article_duplicates:
        audit_issues.append({
            "type": "duplicate_article_sentences",
            "duplicate_sentences": article_duplicates,
            "instruction": (
                "HOLD: duplicate article sentences require a separate editorial decision. "
                "Do not delete or rewrite factual claims automatically; preserve the draft "
                "and require a fresh independent audit after any approved edit."
            ),
        })
    if audit_errors:
        audit_issues.append({
            "type": "evidence_audit_errors",
            "errors": audit_errors,
            "instruction": (
                "HOLD: the independent evidence audit reported errors. Do not repair the "
                "article or treat the report as approval; correct the audit process and rerun it."
            ),
        })

    sources = research_record.get("sources")
    if not isinstance(sources, list) or not sources:
        source_urls = [research_record.get("source_url")] if research_record.get("source_url") else []
    else:
        source_urls = [
            item.get("source_url") for item in sources
            if isinstance(item, dict) and isinstance(item.get("source_url"), str)
        ]

    passed = bool(evidence_audit["passed"] and not audit_issues and not audit_errors)
    status = (
        "pass" if passed
        else "review_required" if audit_issues or audit_errors
        else "corrections_required"
    )
    return {
        "agent": "fact_check_feedback_bridge",
        "status": status,
        "passed": passed,
        "summary": {
            "article_sentences": len(article_items),
            "reviewed_sentences": len(findings),
            "supported": sum(item["verdict"] == "supported" for item in findings),
            "unsupported": sum(item["verdict"] == "unsupported" for item in findings),
            "uncertain": sum(item["verdict"] == "uncertain" for item in findings),
            "general_advice": sum(item["verdict"] == "non_factual" for item in findings),
            "unsupported_facts": sum(item["issue_type"] == "unsupported_fact" for item in findings),
            "insufficient_evidence": sum(item["issue_type"] == "insufficient_or_ambiguous_evidence" for item in findings),
            "coverage_missing": missing,
            "coverage_unexpected": unexpected,
            "article_duplicate_sentences": article_duplicates,
            "audit_duplicate_records": audit_duplicates,
        },
        "approved_source_urls": source_urls,
        "findings": findings,
        "audit_issues": audit_issues,
        "audit_errors": audit_errors,
        "rewriter_instructions": [
            "Address every unsupported or uncertain finding with an exact sentence-level patch only.",
            "If audit_issues or audit_errors exist, do not repair the article; hold approval and correct the audit-integrity problem.",
            "Do not alter or expand a KEEP finding beyond what its cited evidence supports.",
            "Do not treat general advice as proof of a vendor feature, price, policy, or guarantee.",
            "If the approved sources cannot verify a claim, remove it or label the information as not stated.",
            "Never invent a quotation, source URL, price, feature, plan limit, date, statistic, or entitlement.",
            "The corrected article will be independently fact-checked again; this report is not approval.",
        ],
    }
