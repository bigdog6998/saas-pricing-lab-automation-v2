"""Actionable bridge between the first writer, evidence checker, and repair editor.

This module turns the independent sentence-level evidence audit into explicit,
bounded instructions for the second-pass rewriter. It never upgrades a verdict,
creates evidence, or grants approval.
"""

MAX_FINDINGS = 100
MAX_SENTENCE_CHARS = 600
MAX_QUOTE_CHARS = 500


def build_fact_check_report(article, evidence_audit, research_record):
    """Build a sentence-indexed correction brief from the independent audit."""
    if not isinstance(article, str) or not article.strip():
        raise ValueError("Fact checker requires a non-empty writer draft.")
    if not isinstance(evidence_audit, dict) or not isinstance(evidence_audit.get("passed"), bool):
        raise ValueError("Fact checker requires a completed independent evidence audit.")
    if not isinstance(research_record, dict):
        raise ValueError("Fact checker requires the validated research record.")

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
            "sentence": sentence[:MAX_SENTENCE_CHARS],
            "verdict": verdict,
            "source_url": item.get("source_url", "") if isinstance(item.get("source_url"), str) else "",
            "evidence_quote": item.get("quote", "")[:MAX_QUOTE_CHARS]
                if isinstance(item.get("quote"), str) else "",
            "reason": item.get("reason", "")[:300]
                if isinstance(item.get("reason"), str) else "",
        }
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

    sources = research_record.get("sources")
    if not isinstance(sources, list) or not sources:
        source_urls = [research_record.get("source_url")] if research_record.get("source_url") else []
    else:
        source_urls = [
            item.get("source_url") for item in sources
            if isinstance(item, dict) and isinstance(item.get("source_url"), str)
        ]

    return {
        "agent": "fact_check_feedback_bridge",
        "status": "pass" if evidence_audit["passed"] else "corrections_required",
        "passed": evidence_audit["passed"],
        "summary": {
            "reviewed_sentences": len(findings),
            "supported": sum(item["verdict"] == "supported" for item in findings),
            "unsupported": sum(item["verdict"] == "unsupported" for item in findings),
            "uncertain": sum(item["verdict"] == "uncertain" for item in findings),
            "general_advice": sum(item["verdict"] == "non_factual" for item in findings),
            "coverage_missing": evidence_audit.get("coverage_missing_count", 0),
            "coverage_unexpected": evidence_audit.get("coverage_unexpected_count", 0),
        },
        "approved_source_urls": source_urls,
        "findings": findings,
        "rewriter_instructions": [
            "Address every FIX finding before returning the revised article.",
            "Do not alter or expand a KEEP finding beyond what its cited evidence supports.",
            "Do not treat general advice as proof of a vendor feature, price, policy, or guarantee.",
            "If the approved sources cannot verify a claim, remove it or label the information as not stated.",
            "Never invent a quotation, source URL, price, feature, plan limit, date, statistic, or entitlement.",
            "The revised article will be independently fact-checked again; this report is not approval.",
        ],
    }
