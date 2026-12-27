"""Actionable bridge between the writer, evidence checker, and correction-only repair stage.

This module converts the independent sentence-level evidence audit into
bounded correction instructions. It never upgrades a verdict, creates evidence,
rewrites the article, or grants approval.
"""
from collections import Counter
import re

from .evidence_assistant import article_sentences, sentence_identity
from .quotation_matching import quote_matches_source
from .research_pipeline import validate_research_claim_ledger_snapshot


MAX_FINDINGS = 10_000  # bounded well above the 100,000-character article limit
MAX_QUOTE_CHARS = 300
MAX_SOURCE_URL_CHARS = 512
MAX_REASON_CHARS = 200


def _normalise(sentence):
    return " ".join(sentence.split()).casefold()


def attach_deterministic_number_findings(report, article, quality_result):
    """Add deterministic numeric failures as exact, actionable repair targets.

    The AI sentence audit and deterministic source-number check are independent.
    A number can fail the latter even when the former labels its sentence supported.
    Keep coverage accounting untouched while handing those exact sentences to repair.
    """
    if not isinstance(report, dict) or not isinstance(article, str):
        raise ValueError("Numeric repair handoff requires a fact-check report and article.")
    if not isinstance(quality_result, dict):
        raise ValueError("Numeric repair handoff requires structured quality results.")
    numbers = quality_result.get("unsupported_numbers", [])
    if not isinstance(numbers, list):
        raise ValueError("Unsupported-number diagnostics must be a list.")
    numbers = sorted({
        value for value in numbers
        if isinstance(value, str) and value.strip()
    })
    if not numbers:
        report["deterministic_findings"] = []
        return report

    existing = report.get("findings", [])
    if not isinstance(existing, list):
        raise ValueError("Fact-check report findings must be a list.")
    already_actionable = {
        " ".join(item.get("sentence", "").split()).casefold()
        for item in existing
        if isinstance(item, dict)
        and item.get("verdict") in {"unsupported", "uncertain", "non_factual"}
        and isinstance(item.get("sentence"), str)
    }
    supplemental = []
    seen = set()
    for article_position, sentence in enumerate(article_sentences(article), start=1):
        normalized = " ".join(sentence.split()).casefold()
        if not sentence.strip() or normalized in already_actionable or normalized in seen:
            continue
        flagged = [
            number for number in numbers
            if re.search(r"(?<![\w.])" + re.escape(number) + r"(?!\w)", sentence)
        ]
        if not flagged:
            continue
        seen.add(normalized)
        supplemental.append({
            "sentence_number": article_position,
            "sentence_id": sentence_identity(article_position, sentence),
            "sentence": sentence,
            "verdict": "unsupported",
            "source_url": "",
            "evidence_quote": "",
            "reason": (
                "The deterministic source-evidence check could not find these "
                "numeric values in the supplied original source text: "
                + ", ".join(flagged[:12])
            )[:200],
            "issue_type": "unverified_numeric_claim",
            "repair_action": "verify_against_supplied_original_source_or_remove",
            "instruction": (
                "FIX THIS EXACT SENTENCE: verify every flagged number against the "
                "supplied original fetched sources. If the exact numeric claim is not "
                "directly supported there, remove the number and unsupported claim. "
                "Do not estimate, infer, or substitute another number."
            ),
        })

    report["deterministic_findings"] = supplemental
    if supplemental:
        report["passed"] = False
        report["status"] = "corrections_required"
        summary = report.get("summary")
        if isinstance(summary, dict):
            summary["deterministic_numeric_findings"] = len(supplemental)
        instructions = report.get("repair_instructions")
        if isinstance(instructions, list):
            instructions.insert(
                0,
                "Also repair every deterministic numeric finding: verify each exact number in the original fetched sources or remove the unsupported numerical claim.",
            )
    else:
        report["deterministic_findings"] = []
    return report


def build_fact_check_report(article, evidence_audit, research_record):
    """Build sentence-level correction findings and audit-integrity diagnostics."""
    if not isinstance(article, str) or not article.strip():
        raise ValueError("Fact checker requires a non-empty writer draft.")
    if not isinstance(evidence_audit, dict) or not isinstance(evidence_audit.get("passed"), bool):
        raise ValueError("Fact checker requires a completed independent evidence audit.")
    if not isinstance(research_record, dict):
        raise ValueError("Fact checker requires the validated research record.")

    article_items = article_sentences(article)
    # Rebuild the ledger from the saved original brief and fetched pages at this
    # independent handoff too; do not trust a caller-supplied structured snapshot.
    validate_research_claim_ledger_snapshot(research_record)
    reviewed = evidence_audit.get("sentences")
    if not isinstance(reviewed, list) or len(reviewed) > MAX_FINDINGS:
        raise ValueError("Fact checker received an invalid sentence audit.")

    sources = research_record.get("sources")
    if not isinstance(sources, list) or not sources:
        sources = [{
            "source_url": research_record.get("source_url"),
            "content": research_record.get("source_content"),
        }]
    source_text_by_url = {}
    for source in sources:
        if not isinstance(source, dict):
            raise ValueError("Fact checker received an invalid research source.")
        url = source.get("source_url")
        content = source.get("content")
        if isinstance(url, str) and isinstance(content, str):
            source_text_by_url[url] = content

    findings = []
    finding_integrity_errors = []
    diagnostics_by_record = {}
    article_positions_by_text = {}
    for article_position, article_sentence in enumerate(article_items, start=1):
        article_positions_by_text.setdefault(_normalise(article_sentence), []).append(article_position)
    matched_article_occurrences = {}
    failure_diagnostics = evidence_audit.get("failure_diagnostics", [])
    if isinstance(failure_diagnostics, list):
        for diagnostic in failure_diagnostics:
            if not isinstance(diagnostic, dict):
                continue
            record_index = diagnostic.get("audit_record_index")
            issue_code = diagnostic.get("issue_code")
            if (
                isinstance(record_index, int)
                and not isinstance(record_index, bool)
                and record_index > 0
                and isinstance(issue_code, str)
                and issue_code.strip()
            ):
                diagnostics_by_record.setdefault(record_index, []).append(issue_code)
    for index, item in enumerate(reviewed, start=1):
        if not isinstance(item, dict):
            raise ValueError("Fact checker received a malformed sentence audit.")
        sentence = item.get("text")
        verdict = item.get("verdict")
        if not isinstance(sentence, str) or not sentence.strip():
            raise ValueError("Fact checker received an empty sentence record.")
        if verdict not in {"supported", "unsupported", "uncertain", "non_factual"}:
            raise ValueError("Fact checker received an unknown evidence verdict.")

        normalized_sentence = _normalise(sentence)
        positions = article_positions_by_text.get(normalized_sentence, [])
        occurrence = matched_article_occurrences.get(normalized_sentence, 0)
        article_sentence_number = (
            positions[occurrence] if occurrence < len(positions) else index
        )
        matched_article_occurrences[normalized_sentence] = occurrence + 1
        canonical_sentence_id = sentence_identity(article_sentence_number, sentence)
        supplied_sentence_id = item.get("sentence_id")
        if supplied_sentence_id and supplied_sentence_id != canonical_sentence_id:
            finding_integrity_errors.append(
                f"Audit sentence ID {index} does not match its canonical article sentence."
            )
        raw_source_url = item.get("source_url", "")
        raw_quote = item.get("quote", "")
        finding = {
            "sentence_number": article_sentence_number,
            "audit_record_number": index,
            "sentence_id": canonical_sentence_id,
            "sentence": sentence,
            "verdict": verdict,
            "source_url": raw_source_url[:MAX_SOURCE_URL_CHARS]
                if isinstance(raw_source_url, str) else "",
            "evidence_quote": raw_quote[:MAX_QUOTE_CHARS]
                if isinstance(raw_quote, str) else "",
            "reason": item.get("reason", "")[:MAX_REASON_CHARS]
                if isinstance(item.get("reason"), str) else "",
        }
        if verdict == "supported":
            # Validate the complete original fields before shortening display
            # values; truncation must never turn valid evidence into a mismatch.
            source_url = raw_source_url if isinstance(raw_source_url, str) else ""
            quote = raw_quote if isinstance(raw_quote, str) else ""
            source_text = source_text_by_url.get(source_url)
            if (
                not source_url
                or source_text is None
                or not quote.strip()
                or not quote_matches_source(quote, source_text)
            ):
                finding_integrity_errors.append(
                    f"Supported finding {index} lacks a valid source-linked exact evidence excerpt."
                )
        elif verdict in {"unsupported", "uncertain"}:
            finding_integrity_errors.append(
                f"Finding {index} remains {verdict} and cannot pass fact-check."
            )

        issue_codes = diagnostics_by_record.get(index, [])
        finding["failure_issue_codes"] = issue_codes
        quote_failure = any(
            code in issue_codes
            for code in (
                "quote_integrity_failure",
                "quote_not_found_in_source",
                "supported_missing_source_or_quote",
            )
        )
        misclassified_fact = "factual_claim_mislabeled_non_factual" in issue_codes
        if quote_failure:
            finding["issue_type"] = "quote_integrity_failure"
        elif misclassified_fact:
            finding["issue_type"] = "misclassified_factual_claim"
        else:
            finding["issue_type"] = {
                "supported": "verified_fact",
                "unsupported": "unsupported_fact",
                "uncertain": "insufficient_or_ambiguous_evidence",
                "non_factual": "editorial_advice",
            }[verdict]
        actionable_failure = (
            quote_failure
            or misclassified_fact
            or verdict in {"unsupported", "uncertain", "non_factual"}
        )
        finding["repair_action"] = (
            "replace_with_verified_relevant_fact_or_remove"
            if actionable_failure
            else "preserve"
            if verdict == "supported"
            else "retain_only_without_vendor_assertion"
        )

        if quote_failure:
            finding["instruction"] = (
                "FIX THIS EXACT SENTENCE OR QUOTATION: remove direct quotation marks from published prose. "
                "If the underlying meaning is directly supported, verify it against the matching DIRECT ledger entry "
                "and fetched source, then replace it with an original, unquoted paraphrase and matching citation. "
                "Otherwise use another relevant verified DIRECT fact or remove it only when no suitable "
                "factual replacement exists. Never guess or present paraphrase as source wording."
            )
        elif misclassified_fact:
            finding["instruction"] = (
                "FIX THIS EXACT SENTENCE: it was labelled non_factual but the auditor detected a factual assertion. "
                "Verify it against a matching DIRECT ledger entry and fetched source. Replace it with that supported "
                "relevant supported fact, or remove it only when no suitable factual replacement exists."
            )
        elif verdict == "supported":
            finding["instruction"] = "KEEP: preserve the supported meaning and its qualifications; do not broaden the claim."
        elif verdict == "non_factual":
            finding["instruction"] = (
                "REPLACE THIS EXACT NON-FACTUAL GUIDANCE SENTENCE: find a concise, useful "
                "factual statement relevant to the same reader question, supported by a "
                "matching DIRECT claim-ledger entry and exact fetched source. Preserve the "
                "fact's scope and qualifications and attach its source citation. Do not "
                "replace guidance with generic advice, filler, invented facts, or unsupported "
                "paraphrases. If no relevant verified fact exists in the approved evidence, "
                "remove this exact sentence."
            )
        else:
            finding["instruction"] = (
                "FIX THIS EXACT SENTENCE: do not leave the failed wording unchanged. First seek a concise, relevant replacement "
                "fact supported by a matching DIRECT ledger entry and the exact fetched source. Preserve the fact's scope, "
                "conditions, qualifications, and matching citation. If no suitable DIRECT fact exists after checking the supplied "
                "evidence, remove only this exact sentence. Do not use generic advice, neutral connective prose, filler, or "
                "unsupported paraphrases as replacements. For quote failures, never retain direct quotation marks in published "
                "prose. If the underlying meaning is supported, use an original, unquoted paraphrase with the DIRECT evidence scope "
                "and citation; otherwise find another relevant DIRECT fact or remove the sentence. Never present a paraphrase as "
                "source wording. A replacement candidate in the auditor reason is only a hint and must be verified. "
                "Never invent, infer, or reconstruct a fact or quotation."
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

    # Do not trust a green boolean or a complete-looking sentence list when
    # the auditor's own coverage counters report omissions, extras, or
    # duplicates. Validate counter types as well: bool is an int subclass.
    coverage_counter_names = (
        "coverage_missing_count",
        "coverage_unexpected_count",
        "coverage_duplicate_count",
    )
    reported_coverage = {}
    malformed_coverage_counters = []
    for name in coverage_counter_names:
        value = evidence_audit.get(name, 0)
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            malformed_coverage_counters.append(name)
            reported_coverage[name] = None
        else:
            reported_coverage[name] = value

    reported_coverage_failures = {
        name: value
        for name, value in reported_coverage.items()
        if value is not None and value > 0
    }

    audit_issues = []
    if finding_integrity_errors:
        audit_issues.append({
            "type": "finding_integrity_failure",
            "errors": finding_integrity_errors[:30],
            "instruction": (
                "AUDIT INTEGRITY FAILURE: a supported finding lacks verifiable "
                "source-linked evidence, or a finding remains unsupported/uncertain. "
                "Do not treat this report as approval; require correction and a fresh audit."
            ),
        })
    if malformed_coverage_counters or reported_coverage_failures:
        audit_issues.append({
            "type": "reported_coverage_integrity_failure",
            "reported_coverage": reported_coverage,
            "malformed_counters": malformed_coverage_counters,
            "instruction": (
                "AUDIT INTEGRITY FAILURE: the evidence auditor reported incomplete "
                "or malformed coverage counters. Do not rewrite article prose to "
                "manipulate these counters. Require a fresh valid independent audit; "
                "the article remains blocked until resolved."
            ),
        })
    if missing or unexpected:
        audit_issues.append({
            "type": "sentence_coverage_mismatch",
            "missing_article_sentences": missing,
            "unexpected_audit_sentences": unexpected,
            "instruction": (
                "AUDIT INTEGRITY FAILURE: the reviewer did not map its results "
                "one-to-one to the article. Do not rewrite or restructure the article "
                "to manipulate coverage. Preserve unaffected text and require a valid "
                "independent audit; unresolved coverage keeps the article blocked."
            ),
        })
    if audit_duplicates:
        audit_issues.append({
            "type": "duplicate_audit_records",
            "duplicate_records": audit_duplicates,
            "instruction": (
                "AUDIT INTEGRITY FAILURE: the reviewer duplicated sentence records. "
                "Do not edit article prose to repair reviewer output. Require a valid "
                "independent audit; unresolved audit duplication keeps the article blocked."
            ),
        })
    if article_duplicates:
        audit_issues.append({
            "type": "duplicate_article_sentences",
            "duplicate_sentences": article_duplicates,
            "instruction": (
                "EDITORIAL DIAGNOSTIC: repeated article sentences were detected. "
                "Do not alter supported or otherwise unaffected text in this correction "
                "pass. Any unresolved duplication remains subject to the normal quality gate."
            ),
        })
    if audit_errors:
        audit_issues.append({
            "type": "evidence_audit_errors",
            "errors": audit_errors,
            "instruction": (
                "AUDIT FAILURE: preserve the diagnostic exactly. Correct article wording "
                "only when a specific unsupported or uncertain sentence finding authorizes "
                "a minimal patch. Never invent evidence. Unresolved audit errors remain blocking."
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

    integrity_passed = not (
        missing
        or unexpected
        or audit_duplicates
        or audit_errors
        or malformed_coverage_counters
        or reported_coverage_failures
        or finding_integrity_errors
    )
    # General advice is not an acceptable final article sentence under the
    # factual-replacement policy; route it through targeted repair.
    requires_factual_replacement = any(
        item.get("verdict") == "non_factual" for item in findings
    )
    report_passed = (
        evidence_audit["passed"] is True
        and integrity_passed
        and not requires_factual_replacement
    )

    return {
        "agent": "fact_check_feedback_bridge",
        "status": "pass" if report_passed else "corrections_required",
        "passed": report_passed,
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
            "reported_coverage_failures": reported_coverage_failures,
            "malformed_coverage_counters": malformed_coverage_counters,
            "finding_integrity_errors": finding_integrity_errors[:30],
        },
        "approved_source_urls": source_urls,
        "findings": findings,
        "audit_issues": audit_issues,
        "audit_errors": audit_errors,
        "repair_instructions": [
            "Process every unsupported, uncertain, misclassified, quotation-failed, and non-factual/general-guidance sentence with a targeted repair patch; do not return a rewritten article.",
            "Replace every failed or non-factual guidance sentence with a relevant, useful fact directly supported by a matching DIRECT ledger entry and exact fetched source. Remove the exact sentence only when no suitable factual replacement exists. Never use neutral connective prose or generic advice as a replacement.",
            "Published prose must not retain direct quotations: convert a supported underlying claim into an original, cited paraphrase, or use another relevant DIRECT-supported fact/remove it when unsupported.",
            "Patch only the smallest exact span inside the exact actionable sentence. Preserve every other character and all supported content.",
            "Do not try to fix reviewer coverage, duplicate-record, or audit-integrity errors by rewriting article prose; unresolved audit failures remain blocking.",
            "Do not alter or expand a KEEP finding beyond what its cited evidence supports.",
            "General advice is a repair target, not acceptable final article content under this policy; replace it with relevant DIRECT-supported reader-useful facts.",
            "If the original claim cannot be verified, replace it only with a relevant alternative fact already established by a DIRECT ledger entry and exact source excerpt; remove the sentence only if no suitable fact exists.",
            "Never invent a quotation, source URL, price, feature, plan limit, date, statistic, or entitlement.",
            "The patched article must be independently fact-checked again and independently audited; this report is not approval.",
        ],
    }
