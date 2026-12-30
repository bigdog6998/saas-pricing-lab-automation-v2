"""Coordinated, mostly deterministic review assistants for SaaS Pricing Lab.

These checks are intentionally local and bounded. They do not fetch URLs, call
third-party analytics, publish content, or claim to guarantee factual truth.
The existing independent Gemini evidence auditor remains the factual claim
reviewer; this module coordinates its result with specialist checks.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from urllib.parse import urlparse

from .research_guardrails import citation_integrity_assistant, confidence_score
from .pipeline_contract import validate_pipeline_contract
from .research_pipeline import validate_research_claim_ledger_snapshot


MAX_ARTICLE_CHARS = 100_000
MAX_SOURCE_RECORDS = 10
SECRET_PATTERNS = (
    re.compile(r"AIza[0-9A-Za-z_-]{30,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9_]{20,}"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
)
RISKY_COMPLIANCE_TERMS = re.compile(
    r"\b(?:guaranteed?\s+(?:secure|compliant|uptime|results?)|"
    r"(?:SOC\s*2|ISO\s*27001|HIPAA|GDPR)\s+certified|"
    r"100%\s+(?:secure|compliant)|risk[- ]free)\b",
    re.IGNORECASE,
)


def _source_quality_comparison_snapshot(value):
    """Remove only clock-relative age counters before comparing saved audits.

    The underlying timestamps, source hashes, policy, classifications, freshness
    decisions, and all other audit fields remain part of the comparison. This
    prevents harmless seconds/minutes of elapsed time from invalidating an
    otherwise identical audit without weakening evidence or policy checks.
    """
    if isinstance(value, dict):
        return {
            key: _source_quality_comparison_snapshot(item)
            for key, item in value.items()
            if key not in {"retrieval_age_days", "age_days"}
        }
    if isinstance(value, list):
        return [_source_quality_comparison_snapshot(item) for item in value]
    return value


def _text(value):
    return value if isinstance(value, str) else ""


def _source_records(research_record):
    records = research_record.get("sources")
    if not isinstance(records, list) or not records:
        records = [{
            "source_url": research_record.get("source_url"),
            "checked_at": research_record.get("checked_at"),
            "content": research_record.get("source_content"),
        }]
    if not 1 <= len(records) <= MAX_SOURCE_RECORDS:
        raise ValueError("Assistant suite received an invalid source inventory.")
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("Assistant suite received a malformed source record.")
        url = _text(record.get("source_url"))
        parsed = urlparse(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Assistant suite requires validated HTTPS source URLs.")
        if not _text(record.get("content")).strip():
            raise ValueError("Assistant suite requires original fetched source content.")
    return records


def _sentences(article):
    # A lightweight deterministic approximation, not a linguistic parser.
    return [
        part.strip()
        for part in re.split(r"(?<=[.!?])\s+", re.sub(r"https?://\S+", "", article))
        if part.strip() and re.search(r"[A-Za-z0-9]", part)
    ]


def editorial_assistant(article):
    words = re.findall(r"\b[\w'-]+\b", article)
    sentences = _sentences(article)
    paragraphs = [p for p in re.split(r"\n\s*\n", article) if p.strip()]
    avg_sentence_words = round(len(words) / max(len(sentences), 1), 1)
    long_sentences = sum(
        1 for sentence in sentences
        if len(re.findall(r"\b[\w'-]+\b", sentence)) > 40
    )
    warnings = []
    if len(words) < 350:
        warnings.append("Article is short; confirm it fully answers the reader's question.")
    if avg_sentence_words > 28:
        warnings.append("Average sentence length is high; consider simplifying.")
    if long_sentences:
        warnings.append(f"{long_sentences} sentence(s) exceed 40 words.")
    if len(paragraphs) > 0 and max((len(p) for p in paragraphs), default=0) > 1800:
        warnings.append("At least one paragraph is unusually long.")
    return {
        "status": "review" if warnings else "pass",
        "word_count": len(words),
        "sentence_count": len(sentences),
        "average_sentence_words": avg_sentence_words,
        "long_sentence_count": long_sentences,
        "warnings": warnings,
    }


def seo_assistant(article, title, primary_keyword):
    text = f"{_text(title)}\n{article}".casefold()
    keyword = _text(primary_keyword).strip().casefold()
    words = re.findall(r"\b[\w'-]+\b", article.casefold())
    density = (words.count(keyword) / max(len(words), 1)) if keyword and " " not in keyword else (
        len(re.findall(re.escape(keyword), article.casefold())) / max(len(words), 1)
        if keyword else 0
    )
    headings = re.findall(r"^\s{0,3}#{1,6}\s+(.+)$", article, re.MULTILINE)
    warnings = []
    if not keyword:
        warnings.append("Primary keyword was not supplied; search-intent review is limited.")
    elif keyword not in text:
        warnings.append("Primary keyword is absent from the title and article.")
    if keyword and density > 0.04:
        warnings.append("Primary keyword repetition may be excessive.")
    if not headings:
        warnings.append("Article has no section headings.")
    # Search volume, ranking difficulty and actual intent require Search Console
    # or a dedicated keyword provider; never fabricate those metrics here.
    return {
        "status": "review" if warnings else "pass",
        "primary_keyword": keyword,
        "approximate_keyword_density": round(density, 4),
        "heading_count": len(headings),
        "search_volume": None,
        "keyword_difficulty": None,
        "warnings": warnings,
        "limitations": ["No Search Console or keyword-provider data is connected."],
    }


def source_monitor_assistant(research_record, previous_research=None, stale_after_days=90):
    records = _source_records(research_record)
    now = datetime.now(timezone.utc)
    warnings, errors, snapshots = [], [], []
    previous = {}
    has_previous = isinstance(previous_research, dict)
    if has_previous:
        old_records = previous_research.get("sources")
        if not isinstance(old_records, list):
            old_records = [{
                "source_url": previous_research.get("source_url"),
                "content": previous_research.get("source_content"),
            }]
        previous = {
            item.get("source_url"): hashlib.sha256(_text(item.get("content")).encode()).hexdigest()
            for item in old_records
            if isinstance(item, dict)
            and isinstance(item.get("source_url"), str)
            and item.get("source_url")
        }

    current_urls = {record["source_url"] for record in records}
    previous_urls = set(previous)
    added_source_urls = sorted(current_urls - previous_urls) if has_previous else []
    removed_source_urls = sorted(previous_urls - current_urls) if has_previous else []
    if added_source_urls:
        warnings.append(
            "The current research includes new source pages; verify their claims and coverage."
        )
    if removed_source_urls:
        warnings.append(
            "Previously used source pages are missing from current research; re-check claims that relied on them."
        )

    for record in records:
        checked = _text(record.get("checked_at"))
        try:
            timestamp = datetime.fromisoformat(checked.replace("Z", "+00:00"))
            if timestamp.tzinfo is None:
                raise ValueError
            age_days = max(0, (now - timestamp.astimezone(timezone.utc)).days)
        except (ValueError, TypeError):
            errors.append("A source verification timestamp is missing or invalid.")
            age_days = None
        if age_days is not None and age_days > stale_after_days:
            warnings.append("A source record is older than the freshness review window.")
        url = record["source_url"]
        digest = hashlib.sha256(record["content"].encode()).hexdigest()
        changed = url in previous and previous[url] != digest
        if changed:
            warnings.append("Source content changed since the saved research checkpoint; re-check affected claims.")
        snapshots.append({
            "source_url": url,
            "content_sha256": digest,
            "changed_since_checkpoint": changed,
            "added_since_checkpoint": has_previous and url not in previous,
            "age_days": age_days,
        })
    return {
        "status": "blocked" if errors else ("review" if warnings else "pass"),
        "source_count": len(records),
        "snapshots": snapshots,
        "added_source_urls": added_source_urls,
        "removed_source_urls": removed_source_urls,
        "warnings": warnings,
        "errors": errors,
        "automatic_update_allowed": False,
    }


def pricing_change_assistant(source_report):
    if not isinstance(source_report, dict):
        raise ValueError("Pricing change assistant requires a source monitor report.")
    snapshots = source_report.get("snapshots", [])
    if not isinstance(snapshots, list):
        raise ValueError("Pricing change assistant received invalid source snapshots.")
    changed = [
        item["source_url"] for item in snapshots
        if isinstance(item, dict) and item.get("changed_since_checkpoint") is True
        and isinstance(item.get("source_url"), str)
    ]
    added = source_report.get("added_source_urls", [])
    removed = source_report.get("removed_source_urls", [])
    if not isinstance(added, list) or not all(isinstance(url, str) for url in added):
        raise ValueError("Pricing change assistant received invalid added-source URLs.")
    if not isinstance(removed, list) or not all(isinstance(url, str) for url in removed):
        raise ValueError("Pricing change assistant received invalid removed-source URLs.")
    affected = sorted(set(changed + added + removed))
    return {
        "status": "review" if affected else "pass",
        "changed_source_urls": sorted(set(changed)),
        "added_source_urls": sorted(set(added)),
        "removed_source_urls": sorted(set(removed)),
        "affected_source_urls": affected,
        "automatic_update_allowed": False,
        "message": (
            "Source content or source coverage changed. Re-check affected pricing, plan, and feature claims before any article update."
            if affected else "No change was detected against the saved source snapshot."
        ),
    }


def compliance_assistant(article, evidence_audit):
    risky = RISKY_COMPLIANCE_TERMS.findall(article)
    # High-risk assertions are not automatically declared false. They are
    # held for explicit claim-level evidence and human review.
    supported_sentences = {
        re.sub(r"\s+", " ", _text(item.get("text"))).strip().casefold()
        for item in evidence_audit.get("sentences", [])
        if isinstance(item, dict) and item.get("verdict") == "supported"
    }
    unsupported = []
    for sentence in _sentences(article):
        if not RISKY_COMPLIANCE_TERMS.search(sentence):
            continue
        if re.sub(r"\s+", " ", sentence).strip().casefold() not in supported_sentences:
            unsupported.extend(RISKY_COMPLIANCE_TERMS.findall(sentence))
    return {
        "status": "review" if unsupported else "pass",
        "high_risk_phrases": sorted(set(risky), key=str.casefold),
        "unsupported_high_risk_phrases": sorted(set(unsupported), key=str.casefold),
        "warnings": (
            ["High-risk compliance or guarantee language requires direct evidence and owner review."]
            if unsupported else []
        ),
    }


def security_assistant(article, research_record):
    errors, warnings = [], []
    for pattern in SECRET_PATTERNS:
        if pattern.search(article):
            errors.append("Article appears to contain a credential or private-key pattern.")
            break
    records = _source_records(research_record)
    if any(urlparse(item["source_url"]).scheme != "https" for item in records):
        errors.append("Non-HTTPS source detected.")
    if re.search(r"(?i)\b(?:password|api[_ -]?key|access[_ -]?token)\s*[:=]\s*\S+", article):
        errors.append("Article appears to expose a credential-like value.")
    return {
        "status": "blocked" if errors else "pass",
        "errors": errors,
        "warnings": warnings,
    }


def performance_assistant(performance_snapshot=None):
    if performance_snapshot is None:
        return {
            "status": "not_configured",
            "impressions": None,
            "clicks": None,
            "ctr": None,
            "position": None,
            "message": "Search performance data is not connected; no metrics are invented.",
        }
    if not isinstance(performance_snapshot, dict):
        return {"status": "blocked", "errors": ["Performance snapshot is malformed."]}
    result = {}
    for field in ("impressions", "clicks"):
        value = performance_snapshot.get(field)
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            return {"status": "blocked", "errors": [f"Invalid performance field: {field}."]}
        result[field] = value
    result["ctr"] = (
        round(result["clicks"] / result["impressions"], 4)
        if result["impressions"] else None
    )
    position = performance_snapshot.get("position")
    if position is not None and (
        not isinstance(position, (int, float)) or isinstance(position, bool) or position < 0
    ):
        return {"status": "blocked", "errors": ["Invalid performance field: position."]}
    result["position"] = position
    result["status"] = "pass"
    return result


def run_assistant_suite(
    article,
    title,
    primary_keyword,
    research_record,
    evidence_audit,
    previous_research=None,
    performance_snapshot=None,
):
    """Run all deterministic specialist checks and aggregate their dispositions."""
    if not isinstance(article, str) or not article.strip() or len(article) > MAX_ARTICLE_CHARS:
        raise ValueError("Assistant suite requires bounded article text.")
    if not isinstance(evidence_audit, dict) or not isinstance(evidence_audit.get("passed"), bool):
        raise ValueError("Assistant suite requires a completed independent evidence audit.")
    # The coordinator can be called independently of the evidence auditor.
    # Rebuild the original claim ledger here as a separate fail-closed boundary.
    validate_research_claim_ledger_snapshot(research_record)
    pipeline_contract = research_record.get("pipeline_contract")
    if pipeline_contract is not None:
        validate_pipeline_contract(pipeline_contract)
        if research_record.get("research_policy") != pipeline_contract["research_policy"]:
            raise ValueError("Assistant suite research policy does not match the pipeline contract.")
    sources = source_monitor_assistant(research_record, previous_research)
    citation_report = citation_integrity_assistant(evidence_audit, research_record)
    from .research_guardrails import evaluate_research_sources
    source_report = evaluate_research_sources(research_record)
    saved_source_report = research_record.get("source_quality_audit")
    if (
        saved_source_report is not None
        and _source_quality_comparison_snapshot(saved_source_report)
        != _source_quality_comparison_snapshot(source_report)
    ):
        raise ValueError(
            "Assistant suite source-quality audit does not match the current fetched evidence and policy snapshot."
        )
    confidence = confidence_score(source_report, citation_report, evidence_audit)
    # Keep the weighted score visible for triage, but never let a heuristic
    # composite override direct evidence, citation, pricing, or safety gates.
    confidence["role"] = "diagnostic_only"
    reports = {
        "fact_checker": {
            "status": "pass" if evidence_audit["passed"] else "blocked",
            "supported_count": evidence_audit.get("supported_count", 0),
            "sentence_count": evidence_audit.get("sentence_count", 0),
            "non_factual_count": evidence_audit.get("non_factual_count", 0),
            "failure_issue_counts": {
                code: count
                for code, count in (
                    evidence_audit.get("failure_issue_counts", {}).items()
                    if isinstance(evidence_audit.get("failure_issue_counts"), dict)
                    else []
                )
                if code in {
                    "unknown_verdict",
                    "supported_missing_source_or_quote",
                    "quote_not_found_in_source",
                    "factual_claim_mislabeled_non_factual",
                    "unsupported_claim",
                    "uncertain_claim",
                }
                and isinstance(count, int) and not isinstance(count, bool) and 0 <= count <= 300
            },
            "errors": evidence_audit.get("errors", []),
        },
        "source_monitor": sources,
        "pricing_monitor": pricing_change_assistant(sources),
        "editorial": editorial_assistant(article),
        "seo": seo_assistant(article, title, primary_keyword),
        "compliance": compliance_assistant(article, evidence_audit),
        "security": security_assistant(article, research_record),
        "performance": performance_assistant(performance_snapshot),
    }
    blocking = [
        name for name, report in reports.items()
        if report.get("status") == "blocked"
    ]
    if citation_report.get("status") == "blocked":
        blocking.append("citation_integrity")
    review = [
        name for name, report in reports.items()
        if report.get("status") == "review"
    ]
    # The suite does not turn warnings into factual failures, but source changes
    # and high-risk assertions require review before an article can be approved.
    # Editorial observations are advisory: they guide a later human/editorial
    # pass but do not independently invalidate factual approval. SEO, source
    # freshness/change, compliance and other specialist review states remain
    # blocking until the underlying issue is resolved.
    advisory = [name for name in review if name == "editorial"]
    required_review = [name for name in review if name not in advisory]
    review_required = bool(required_review)
    return {
        "passed": not blocking and not review_required,
        "disposition": "blocked" if blocking else ("review" if review_required else "pass"),
        "blocking_assistants": blocking,
        "review_assistants": required_review,
        "advisory_assistants": advisory,
        "assistants": reports,
        "performance_data_connected": reports["performance"]["status"] == "pass",
        "confidence": confidence,
        "citation_integrity": citation_report,
        "source_quality_audit": source_report,
    }
