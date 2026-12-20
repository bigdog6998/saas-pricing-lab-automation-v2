"""Precision-only correction agent for exact article sentence patches."""

from __future__ import annotations

import json
import os
import re

from google import genai
from google.genai import types as genai_types

from .article_writer import (
    _quote_spans,
    valid_source_url,
    valid_verification_date,
)
from .gemini_retry import gemini_http_options, generate_content_with_fallback
from .pipeline_contract import (
    DEFAULT_WORD_TARGET,
    MAX_ARTICLE_WORDS,
    MIN_ARTICLE_WORDS,
    count_article_words,
    count_section_headings,
    minimum_article_words,
    required_section_headings,
    render_stage_instructions,
    validate_pipeline_contract,
    validate_word_target,
)
from .quotation_matching import quote_matches_source
from .quotation_policy import QUOTATION_INTEGRITY_POLICY


MAX_REPAIR_ARTICLE_CHARS = 30_000
MAX_REPAIR_SOURCE_RECORD_CHARS = 30_000
MAX_REPAIR_SOURCE_RECORDS = 10
MAX_REPAIR_SOURCE_CHARS = 100_000
MAX_REPAIR_BRIEF_CHARS = 12_000
MAX_REPAIR_PROMPT_CHARS = 24_000
MAX_REPAIR_OUTPUT_TOKENS = 8_192
MAX_REPAIR_PATCHES = 100
MAX_REPAIR_PATCH_TEXT_CHARS = 4_000
MAX_REPAIR_SOURCE_CONTEXT_CHARS = 1_200


def _actionable_repair_findings(report):
    """Return only exact sentence findings from a structurally valid audit."""
    if not isinstance(report, dict) or not isinstance(report.get("passed"), bool):
        raise ValueError("Repair agent received an invalid fact-checker verdict.")
    findings = report.get("findings")
    if not isinstance(findings, list):
        raise ValueError("Repair agent requires a structured finding list.")
    audit_issues = report.get("audit_issues", [])
    audit_errors = report.get("audit_errors", [])
    if not isinstance(audit_issues, list) or not isinstance(audit_errors, list):
        raise ValueError("Fact-check audit-integrity diagnostics are malformed.")

    actionable_by_sentence = {}
    for item in findings:
        if not isinstance(item, dict):
            raise ValueError("Repair agent received a malformed fact-check finding.")
        verdict = item.get("verdict")
        sentence = item.get("sentence")
        if verdict not in {"unsupported", "uncertain"}:
            continue
        if not isinstance(sentence, str) or not sentence.strip():
            raise ValueError("Actionable fact-check finding has no exact original sentence.")
        key = sentence.strip()
        if key not in actionable_by_sentence:
            actionable_by_sentence[key] = {
                "sentence": key,
                "verdict": verdict,
                "reason": str(item.get("reason", ""))[:400],
                "source_url": str(item.get("source_url", ""))[:2048],
                "evidence_quote": str(item.get("evidence_quote", ""))[:1_000],
                "quotation": str(item.get("quotation", ""))[:1_000],
            }

    actionable = list(actionable_by_sentence.values())
    if report["passed"] is True and (actionable or audit_issues or audit_errors):
        raise ValueError("Fact-check report is internally inconsistent: passed with unresolved findings or audit issues.")
    if audit_issues or audit_errors:
        return []
    if report["passed"] is False:
        return actionable
    return []


def _source_records(research_record):
    records = research_record.get("sources")
    if not isinstance(records, list) or not records:
        fallback = {
            "source_url": research_record.get("source_url"),
            "checked_at": research_record.get("checked_at"),
            "content": research_record.get("source_content"),
        }
        if isinstance(fallback["content"], str) and len(fallback["content"]) <= MAX_REPAIR_SOURCE_RECORD_CHARS:
            records = [fallback]
        else:
            raise ValueError("Repair agent requires the validated per-source inventory.")
    if not 1 <= len(records) <= MAX_REPAIR_SOURCE_RECORDS:
        raise ValueError("Repair agent received an invalid official-source inventory.")

    safe = []
    total_chars = 0
    for item in records:
        if (
            not isinstance(item, dict)
            or not valid_source_url(item.get("source_url"))
            or not valid_verification_date(item.get("checked_at"))
            or not isinstance(item.get("content"), str)
            or not item["content"].strip()
            or len(item["content"]) > MAX_REPAIR_SOURCE_RECORD_CHARS
        ):
            raise ValueError("Repair agent received invalid official-source evidence.")
        source_url = item["source_url"].strip()
        content = item["content"]
        total_chars += len(content)
        requested_url = item.get("requested_source_url")
        safe.append({
            "source_url": source_url,
            "requested_source_url": requested_url.strip() if isinstance(requested_url, str) and valid_source_url(requested_url) else "",
            "checked_at": item["checked_at"].strip(),
            "title": str(item.get("title", ""))[:200],
            "publisher": str(item.get("publisher", ""))[:160],
            "content": content,
        })
    if total_chars > MAX_REPAIR_SOURCE_CHARS:
        raise ValueError("Official-source inventory exceeds the local repair verification limit.")
    return safe


def _tokens(value):
    return set(re.findall(r"[a-z0-9]{3,}", str(value).casefold()))


def _source_excerpt(source_text, exact_quote):
    if not isinstance(source_text, str) or not isinstance(exact_quote, str) or not exact_quote:
        return ""
    start = source_text.find(exact_quote)
    if start < 0:
        return exact_quote[:MAX_REPAIR_SOURCE_CONTEXT_CHARS]
    left = max(0, start - 240)
    right = min(len(source_text), start + len(exact_quote) + 240)
    return source_text[left:right][:MAX_REPAIR_SOURCE_CONTEXT_CHARS]


def _build_compact_repair_brief(actionable_findings, source_records, claim_ledger):
    """Build only flagged original sentences and their directly matched evidence."""
    source_by_url = {item["source_url"]: item for item in source_records}
    source_id_by_url = {}
    url_aliases = {}
    for index, item in enumerate(source_records, start=1):
        source_id = f"S{index}"
        source_id_by_url[item["source_url"]] = source_id
        if item.get("requested_source_url"):
            source_id_by_url[item["requested_source_url"]] = source_id
            url_aliases[item["requested_source_url"]] = item["source_url"]
    direct_entries = []
    for item in claim_ledger:
        if (
            not isinstance(item, dict)
            or item.get("evidence_status") != "DIRECT"
            or not isinstance(item.get("source_url"), str)
            or not isinstance(item.get("quote"), str)
            or not isinstance(item.get("claim"), str)
        ):
            continue
        raw_url = item["source_url"].strip()
        url = url_aliases.get(raw_url, raw_url)
        source = source_by_url.get(url)
        if not source or not quote_matches_source(item["quote"], source["content"]):
            raise ValueError("Repair agent found a DIRECT ledger quotation that fails exact source validation.")
        direct_entries.append({
            "source_url": url,
            "source_id": source_id_by_url[url],
            "claim": item["claim"][:500],
            "quote": item["quote"][:1_000],
            "qualification": str(item.get("qualification", ""))[:400],
            "source_excerpt": _source_excerpt(source["content"], item["quote"]),
        })

    brief_findings = []
    for finding in actionable_findings:
        sentence = finding["sentence"]
        sentence_tokens = _tokens(sentence)
        quote_spans = _quote_spans(sentence)
        preferred_url = finding.get("source_url", "")
        ranked = []
        for entry in direct_entries:
            overlap = len(sentence_tokens & _tokens(entry["claim"]))
            quote_match = any(
                quote_matches_source(quote, entry["quote"])
                for quote in quote_spans
            )
            preferred_match = bool(preferred_url and entry["source_url"] == preferred_url)
            score = overlap + (100 if quote_match else 0) + (20 if preferred_match else 0)
            if score > 0:
                ranked.append((score, entry))
        ranked.sort(key=lambda item: item[0], reverse=True)
        relevant = []
        seen = set()
        for _, entry in ranked:
            identity = (entry["source_id"], entry["claim"], entry["quote"])
            if identity in seen:
                continue
            seen.add(identity)
            relevant.append({
                "source_id": entry["source_id"],
                "claim": entry["claim"],
                "exact_direct_quote": entry["quote"],
                "qualification": entry["qualification"],
                "source_excerpt": entry["source_excerpt"],
            })
            if len(relevant) >= 3:
                break

        brief_findings.append({
            "verdict": finding["verdict"],
            "reason": finding["reason"],
            "original_sentence_exact": sentence,
            "original_quote_spans": quote_spans,
            "direct_evidence": relevant,
            "instruction_if_no_direct_evidence": (
                "Remove the unsupported claim or quotation, including misleading "
                "attribution. Do not replace it with an unsupported guess."
                if not relevant else ""
            ),
        })

    brief = {
        "findings": brief_findings,
        "source_index": [
            {
                "source_id": source_id_by_url[item["source_url"]],
                "publisher": item["publisher"],
                "title": item["title"],
                "verified_at": item["checked_at"],
            }
            for item in source_records
        ],
        "rule": "Only the exact original sentences listed above may be patched.",
    }
    serialized = json.dumps(brief, ensure_ascii=False, separators=(",", ":"))
    if len(serialized) > MAX_REPAIR_BRIEF_CHARS:
        raise ValueError("Compact sentence-and-evidence repair brief exceeds 12,000 characters.")
    return serialized


def _repair_response_diagnostics(response, prompt_chars, brief_chars):
    """Log completion and token metadata without logging article or source text."""
    candidates = getattr(response, "candidates", None) or []
    first = candidates[0] if candidates else None
    finish_reason = getattr(first, "finish_reason", None)
    finish_reason = getattr(finish_reason, "name", finish_reason) or "UNKNOWN"
    prompt_feedback = getattr(response, "prompt_feedback", None)
    block_reason = getattr(prompt_feedback, "block_reason", None)
    block_reason = getattr(block_reason, "name", block_reason) or "NONE"
    usage = getattr(response, "usage_metadata", None)
    prompt_tokens = getattr(usage, "prompt_token_count", None)
    output_tokens = getattr(usage, "candidates_token_count", None)
    thoughts_tokens = getattr(usage, "thoughts_token_count", None)
    total_tokens = getattr(usage, "total_token_count", None)
    print(
        "[REPAIR RESPONSE] "
        f"finish_reason={str(finish_reason)[:80]} "
        f"prompt_block_reason={str(block_reason)[:80]} "
        f"candidate_count={len(candidates)} "
        f"prompt_chars={prompt_chars} brief_chars={brief_chars} "
        f"estimated_prompt_tokens={round(prompt_chars / 4)} "
        f"prompt_tokens={prompt_tokens} output_tokens={output_tokens} "
        f"thoughts_tokens={thoughts_tokens} total_tokens={total_tokens}"
    )


def _apply_repair_patches(article, payload, actionable_sentences=None):
    """Apply exact, non-overlapping, one-line patches only inside flagged sentences."""
    if not isinstance(payload, dict) or set(payload) != {"patches"}:
        raise ValueError("Repair agent returned an invalid patch document.")
    patches = payload["patches"]
    if not isinstance(patches, list) or len(patches) > MAX_REPAIR_PATCHES:
        raise ValueError("Repair agent patch list is invalid or exceeds the allowed count.")
    if not isinstance(actionable_sentences, list) or not actionable_sentences:
        raise ValueError("Repair agent has no validated actionable sentence list.")

    validated = []
    occupied = []
    patched_sentences = set()
    for patch in patches:
        if not isinstance(patch, dict) or set(patch) != {
            "original_text", "replacement_text", "reason"
        }:
            raise ValueError("Repair agent returned an invalid patch entry.")
        original = patch["original_text"]
        replacement = patch["replacement_text"]
        reason = patch["reason"]
        if (
            not isinstance(original, str) or not original.strip()
            or not isinstance(replacement, str)
            or not isinstance(reason, str) or not reason.strip()
            or len(original) > MAX_REPAIR_PATCH_TEXT_CHARS
            or len(replacement) > MAX_REPAIR_PATCH_TEXT_CHARS
            or len(reason) > 240
        ):
            raise ValueError("Repair agent returned an incomplete or oversized patch.")
        if original == replacement:
            raise ValueError("Repair agent returned a no-op patch.")
        if "\n" in replacement or "\r" in replacement:
            raise ValueError("Repair patch may not change article paragraph structure.")
        if re.search(r"https?://|www\.|\]\(", replacement, re.IGNORECASE):
            raise ValueError("Repair patch may not add URLs, links, or citations.")
        if re.match(r"^\s{0,3}#{1,6}\s+", replacement):
            raise ValueError("Repair patch may not add or alter article headings.")
        matching_sentences = [
            sentence for sentence in actionable_sentences
            if original in sentence
        ]
        if len(matching_sentences) != 1:
            raise ValueError(
                "Repair patch is not contained in exactly one actionable fact-check sentence."
            )
        first = article.find(original)
        if first < 0 or article.find(original, first + 1) >= 0:
            raise ValueError(
                "Repair patch does not identify one unique exact span in the original article."
            )
        end = first + len(original)
        if any(first < prior_end and prior_start < end for prior_start, prior_end in occupied):
            raise ValueError("Repair agent returned overlapping article patches.")
        occupied.append((first, end))
        patched_sentences.add(matching_sentences[0])
        validated.append((first, original, replacement))

    if not patches:
        raise ValueError("Repair agent returned no correction for actionable findings.")
    missing = set(actionable_sentences) - patched_sentences
    if missing:
        raise ValueError(
            f"Repair agent left {len(missing)} explicitly flagged sentence(s) without a patch."
        )

    revised = article
    for _, original, replacement in sorted(validated, reverse=True):
        revised = revised.replace(original, replacement, 1)
    return revised, len(validated)


def repair_article(
    article,
    research_record,
    diagnostics,
    title,
    primary_keyword,
    word_target=DEFAULT_WORD_TARGET,
):
    """Run one low-thinking, compact, precision-only patch attempt."""
    if (
        not isinstance(article, str)
        or not article.strip()
        or len(article) > MAX_REPAIR_ARTICLE_CHARS
    ):
        raise ValueError("Repair agent received invalid original article text.")
    if not isinstance(diagnostics, dict):
        raise ValueError("Repair agent requires structured review diagnostics.")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Repair agent requires an article title.")
    if not isinstance(primary_keyword, str) or not primary_keyword.strip():
        raise ValueError("Repair agent requires a primary keyword.")
    if not isinstance(research_record, dict):
        raise ValueError("Repair agent requires the original validated research record.")

    fact_check_report = diagnostics.get("fact_check_report")
    if not isinstance(fact_check_report, dict):
        raise ValueError("Repair agent requires the dedicated fact-checker correction report.")
    actionable_findings = _actionable_repair_findings(fact_check_report)
    if not actionable_findings:
        return {
            "article": article,
            "model": "not-run",
            "word_count": count_article_words(article),
            "patch_count": 0,
            "attempts": 0,
            "repair_required": False,
            "skip_reason": (
                "Fact-check audit-integrity issues prevent safe repair."
                if fact_check_report.get("audit_issues") or fact_check_report.get("audit_errors")
                else "No sentence-level unsupported or uncertain finding requires correction."
            ),
            "approval_granted": False,
        }

    validate_word_target(word_target)
    minimum_words = minimum_article_words(word_target)
    pipeline_contract = research_record.get("pipeline_contract")
    if not isinstance(pipeline_contract, dict):
        raise ValueError("Repair agent requires the mandatory pipeline contract handoff.")
    validate_pipeline_contract(pipeline_contract)
    contract_instructions = render_stage_instructions(pipeline_contract, "targeted_repair")
    if pipeline_contract["editorial_policy"]["target_words"] != word_target:
        raise ValueError("Repair target does not match the pipeline contract.")
    if pipeline_contract["editorial_policy"]["minimum_words"] != minimum_words:
        raise ValueError("Repair completeness floor does not match the pipeline contract.")
    if pipeline_contract["editorial_policy"]["maximum_words"] != MAX_ARTICLE_WORDS:
        raise ValueError("Repair hard maximum does not match the pipeline contract.")

    original_word_count = count_article_words(article)
    original_heading_count = count_section_headings(article)
    if not MIN_ARTICLE_WORDS <= original_word_count <= MAX_ARTICLE_WORDS:
        raise ValueError("Original article is outside the hard 300–1,200-word body limit.")
    if original_heading_count < required_section_headings(original_word_count):
        raise ValueError("Original article does not meet the required substantive-heading count.")

    for finding in actionable_findings:
        sentence = finding["sentence"]
        if article.count(sentence) != 1:
            raise ValueError("An actionable fact-check sentence is not unique in the original article.")

    sources = _source_records(research_record)
    source_id_by_url = {
        item["source_url"]: f"S{index}"
        for index, item in enumerate(sources, start=1)
    }
    claim_ledger = research_record.get("claim_evidence_map")
    if not isinstance(claim_ledger, list) or not claim_ledger or len(claim_ledger) > 300:
        raise ValueError("Repair agent requires the validated, bounded claim-level evidence map.")

    brief_text = _build_compact_repair_brief(
        actionable_findings,
        sources,
        claim_ledger,
    )
    source_index_text = "\n".join(
        f"[{source_id_by_url[item['source_url']]}] {item['publisher']} — "
        f"{item['title']} — verified {item['checked_at']}"
        for item in sources
    )

    prompt = f"""
You are a precision-only correction agent, not a writer or rewriter.
The application retains the complete original article locally as the authority.
You receive only the exact original sentences flagged by a structurally valid
independent fact-check and the directly matched evidence needed to correct them.

{contract_instructions}

{QUOTATION_INTEGRITY_POLICY}

STRICT PATCH RULES:
1. Correct every listed actionable sentence and no other sentence.
2. Each patch must change the smallest exact contiguous span necessary.
3. Use only DIRECT claim-ledger evidence and the matching fetched-source excerpt.
   If no DIRECT evidence establishes the claim, remove the unsupported claim or
   sentence; never replace it with a guess or model memory.
4. Preserve every supported qualification, number, unit, date, condition, and
   limitation. Do not broaden a claim.
5. For an original quotation, restore only exact source wording that is present
   in the same source's DIRECT ledger excerpt. Preserve punctuation, quote
   glyphs, capitalization, numbers, and units exactly. If it cannot be verified,
   remove the quotation and misleading attribution. Never invent a quotation.
6. Do not add links, URLs, citations, headings, paragraphs, examples, facts,
   quotations, prices, features, or source references. The application attaches
   verified quotation links deterministically when required.
7. Do not rewrite, polish, summarize, expand, shorten, or restructure the
   article. Supported sentences are not editable.
8. Return one JSON object with a "patches" array. Each patch must contain exactly
   "original_text", "replacement_text", and "reason". original_text must be
   copied character-for-character from one supplied original sentence and must
   occur exactly once in the original article. replacement_text must be one line.
9. Address every supplied finding. If a claim has no direct evidence, remove it.
   The application independently validates every patch and reruns all required
   checks. You cannot grant approval.

TITLE: {title}
PRIMARY KEYWORD: {primary_keyword}
ARTICLE BODY: {original_word_count} words; hard maximum {MAX_ARTICLE_WORDS}.

VERIFIED SOURCE INDEX:
{source_index_text}

COMPACT ORIGINAL-SENTENCE AND DIRECT-EVIDENCE BRIEF:
{brief_text}

Return only the JSON patch object. Do not return the article or commentary.
"""
    if len(prompt) > MAX_REPAIR_PROMPT_CHARS:
        raise ValueError("Compact repair prompt exceeds the 24,000-character safety budget.")

    api_key = os.getenv("GEMINI_API_KEY")
    if not isinstance(api_key, str) or not api_key.strip():
        raise RuntimeError("GEMINI_API_KEY is not configured for article repair.")
    model = os.getenv("GEMINI_REPAIR_MODEL", "gemini-3.8-flash").strip()
    fallback_model = os.getenv(
        "GEMINI_REPAIR_FALLBACK_MODEL",
        os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite"),
    ).strip()
    if not model or not fallback_model:
        raise RuntimeError("Gemini repair model configuration is invalid.")

    repair_patch_schema = {
        "type": "OBJECT",
        "properties": {
            "patches": {
                "type": "ARRAY",
                "maxItems": MAX_REPAIR_PATCHES,
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "original_text": {"type": "STRING", "maxLength": MAX_REPAIR_PATCH_TEXT_CHARS},
                        "replacement_text": {"type": "STRING", "maxLength": MAX_REPAIR_PATCH_TEXT_CHARS},
                        "reason": {"type": "STRING", "maxLength": 240},
                    },
                    "required": ["original_text", "replacement_text", "reason"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["patches"],
        "additionalProperties": False,
    }
    generation_config = genai_types.GenerateContentConfig(
        max_output_tokens=MAX_REPAIR_OUTPUT_TOKENS,
        response_mime_type="application/json",
        response_schema=repair_patch_schema,
        thinking_config=genai_types.ThinkingConfig(thinking_level="low"),
    )

    client = genai.Client(
        api_key=api_key.strip(),
        http_options=gemini_http_options(),
    )
    try:
        response, used_model = generate_content_with_fallback(
            client,
            prompt,
            model,
            fallback_model,
            config=generation_config,
            max_attempts=2,
            fallback_max_attempts=1,
            allow_fallback=False,
        )
        _repair_response_diagnostics(response, len(prompt), len(brief_text))
        raw_response = getattr(response, "text", None)
        if not isinstance(raw_response, str) or not raw_response.strip():
            raise RuntimeError("Repair agent returned an empty patch response.")
        try:
            patch_payload = json.loads(raw_response.strip())
        except json.JSONDecodeError as error:
            raise RuntimeError("Repair agent did not return valid JSON patches.") from error

        actionable_sentences = [item["sentence"] for item in actionable_findings]
        revised, patch_count = _apply_repair_patches(
            article,
            patch_payload,
            actionable_sentences=actionable_sentences,
        )
        if not revised.strip() or len(revised) > MAX_REPAIR_ARTICLE_CHARS:
            raise RuntimeError("Patched article is empty or exceeds the supported size.")
        revised_word_count = count_article_words(revised)
        revised_heading_count = count_section_headings(revised)
        if not MIN_ARTICLE_WORDS <= revised_word_count <= MAX_ARTICLE_WORDS:
            raise RuntimeError("Patched article is outside the hard 300–1,200-word body limit.")
        if revised_heading_count < required_section_headings(revised_word_count):
            raise RuntimeError("Patched article no longer meets the substantive-heading requirement.")
    finally:
        client.close()

    return {
        "article": revised,
        "model": str(used_model)[:100],
        "word_count": revised_word_count,
        "heading_count": revised_heading_count,
        "prompt_chars": len(prompt),
        "brief_chars": len(brief_text),
        "patch_count": patch_count,
        "attempts": 1,
        "repair_required": True,
        "approval_granted": False,
    }
