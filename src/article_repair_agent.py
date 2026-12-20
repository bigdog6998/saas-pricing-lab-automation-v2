"""Evidence-led correction agent for exact, minimal article patches.

This is a correction stage, not a second writer. The first writer draft stays
in application memory as an immutable quotation reference. Gemini receives
only flagged current-article context, original quote references, and directly
matched evidence, never the full source corpus, full ledger, or full reports.
"""
import json
import os
import re

from google import genai

from .gemini_retry import gemini_http_options, generate_content_with_fallback
from .quotation_policy import QUOTATION_INTEGRITY_POLICY
from .quotation_matching import normalize_quote_text, quote_matches_source
from .pipeline_contract import (
    MAX_ARTICLE_WORDS,
    MAX_CLAIM_EVIDENCE_ENTRIES,
    MAX_CLAIM_TEXT_CHARS,
    MAX_CLAIM_QUOTE_CHARS,
    MAX_CLAIM_QUALIFICATION_CHARS,
    count_article_words,
    minimum_article_words,
    render_stage_instructions,
    validate_pipeline_contract,
    validate_word_target,
)

MAX_REPAIR_ARTICLE_CHARS = 100000
MAX_REPAIR_SOURCE_RECORD_CHARS = 30000
MAX_REPAIR_SOURCE_RECORDS = 10
MAX_REPAIR_BRIEF_CHARS = 24000
MAX_REPAIR_FINDINGS = 6
MAX_REPAIR_CONTEXT_CHARS = 900
MAX_REPAIR_EVIDENCE_ITEMS = 2
MAX_REPAIR_EVIDENCE_CHARS = MAX_CLAIM_QUOTE_CHARS
MAX_REPAIR_PROMPT_CHARS = 30000
MAX_REPAIR_OUTPUT_TOKENS = 16384
MAX_REPAIR_PATCHES = 6
MAX_REPAIR_PATCH_REPLACEMENT_CHARS = 5000
MAX_REPAIR_PATCH_REASON_CHARS = 300


def _normalise_quote(value):
    """Use the same narrow, punctuation-preserving quote normalization everywhere."""
    return normalize_quote_text(value)


def _actionable_repair_findings(report):
    """Return only exact sentence strings marked unsupported or uncertain."""
    if not isinstance(report, dict) or not isinstance(report.get("passed"), bool):
        raise ValueError("Repair agent received an invalid fact-checker verdict.")
    findings = report.get("findings")
    if not isinstance(findings, list):
        raise ValueError("Repair agent requires a structured finding list.")
    actionable = []
    for item in findings:
        if not isinstance(item, dict):
            raise ValueError("Repair agent received a malformed fact-check finding.")
        verdict = item.get("verdict")
        sentence = item.get("sentence")
        if verdict in {"unsupported", "uncertain"}:
            if not isinstance(sentence, str) or not sentence.strip():
                raise ValueError("Actionable fact-check finding has no exact article sentence.")
            actionable.append(sentence)
    if report["passed"] is True and actionable:
        raise ValueError(
            "Fact-check report is inconsistent: passed=true includes unsupported or uncertain findings."
        )
    return actionable if report["passed"] is False else []


def _source_records(research_record):
    """Validate original fetched source records without copying them into the prompt."""
    records = research_record.get("sources")
    if not isinstance(records, list) or not records:
        records = [{
            "source_url": research_record.get("source_url"),
            "checked_at": research_record.get("checked_at"),
            "content": research_record.get("source_content"),
        }]
    if not isinstance(records, list) or not 1 <= len(records) <= MAX_REPAIR_SOURCE_RECORDS:
        raise ValueError("Repair agent received an invalid official-source inventory.")
    safe = []
    for item in records:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("source_url"), str)
            or not item["source_url"].startswith("https://")
            or not isinstance(item.get("checked_at"), str)
            or not isinstance(item.get("content"), str)
            or not item["content"].strip()
            or len(item["content"]) > MAX_REPAIR_SOURCE_RECORD_CHARS
        ):
            raise ValueError("Repair agent received invalid official-source evidence.")
        safe_item = {
            "source_url": item["source_url"][:2048],
            "checked_at": item["checked_at"][:80],
            "content": item["content"],
        }
        requested_url = item.get("requested_source_url")
        if isinstance(requested_url, str) and requested_url.startswith("https://"):
            safe_item["requested_source_url"] = requested_url[:2048]
        safe.append(safe_item)
    if not safe:
        raise ValueError("Repair agent requires validated official-source evidence.")
    return safe


def _repair_response_diagnostics(response, response_text, prompt_chars):
    """Log safe completion and token metadata without article or source content."""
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
    cached_input_tokens = getattr(usage, "cached_content_token_count", None)
    tool_use_prompt_tokens = getattr(usage, "tool_use_prompt_token_count", None)
    thought_tokens = getattr(usage, "thoughts_token_count", None)
    total_tokens = getattr(usage, "total_token_count", None)
    print(
        "[REPAIR RESPONSE] "
        f"finish_reason={str(finish_reason)[:80]} "
        f"prompt_block_reason={str(block_reason)[:80]} "
        f"candidate_count={len(candidates)} "
        f"prompt_chars={prompt_chars} response_chars={len(response_text)} "
        f"prompt_tokens={prompt_tokens} cached_input_tokens={cached_input_tokens} "
        f"output_tokens={output_tokens} tool_use_prompt_tokens={tool_use_prompt_tokens} "
        f"thought_tokens={thought_tokens} total_tokens={total_tokens}"
    )
    return str(finish_reason).upper()


def _context_for_finding(article, sentence):
    """Return a bounded original paragraph containing the exact reported sentence."""
    first = article.find(sentence)
    if first < 0 or article.find(sentence, first + 1) >= 0:
        raise ValueError(
            "Fact-check finding does not identify one unique exact span in the original article."
        )
    paragraph_start = article.rfind("\n\n", 0, first) + 2
    paragraph_end = article.find("\n\n", first)
    if paragraph_end < 0:
        paragraph_end = len(article)
    paragraph = article[paragraph_start:paragraph_end]
    if len(paragraph) <= MAX_REPAIR_CONTEXT_CHARS:
        return paragraph
    left = max(paragraph_start, first - MAX_REPAIR_CONTEXT_CHARS // 2)
    right = min(paragraph_end, left + MAX_REPAIR_CONTEXT_CHARS)
    return article[left:right]


def _term_set(value):
    return set(re.findall(r"[a-z0-9]{3,}", value.casefold()))


def _build_compact_repair_brief(article, report, source_records, claim_ledger):
    """Match each flagged sentence to a small amount of directly relevant evidence."""
    actionable = _actionable_repair_findings(report)
    if len(actionable) > MAX_REPAIR_FINDINGS:
        return None

    if not isinstance(claim_ledger, list) or len(claim_ledger) > MAX_CLAIM_EVIDENCE_ENTRIES:
        raise ValueError("Repair claim evidence map exceeds the shared entry limit.")
    sources_by_url = {}
    for source in source_records:
        sources_by_url[source["source_url"]] = source["content"]
        requested_url = source.get("requested_source_url")
        if isinstance(requested_url, str) and requested_url.strip():
            sources_by_url[requested_url] = source["content"]
    direct_by_url = {}
    for item in claim_ledger:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("claim"), str) or not item["claim"].strip() or len(item["claim"]) > MAX_CLAIM_TEXT_CHARS
            or item.get("evidence_status") not in {"DIRECT", "AMBIGUOUS", "CONFLICTING", "ABSENT"}
            or not isinstance(item.get("source_url"), str)
            or not isinstance(item.get("quote"), str) or len(item["quote"]) > MAX_CLAIM_QUOTE_CHARS
            or not isinstance(item.get("qualification"), str) or len(item["qualification"]) > MAX_CLAIM_QUALIFICATION_CHARS
        ):
            raise ValueError("Repair agent received an invalid claim-level evidence entry.")
        if item["evidence_status"] == "DIRECT":
            source_text = sources_by_url.get(item["source_url"])
            if (
                not isinstance(source_text, str)
                or len(item["quote"].strip()) < 8
                or not quote_matches_source(item["quote"], source_text)
            ):
                raise ValueError("Repair agent received a direct claim without matching source evidence.")
            direct_by_url.setdefault(item["source_url"], []).append(item)

    if not any(direct_by_url.values()):
        raise ValueError("Repair agent requires at least one directly supported claim.")

    brief = []
    for finding in report["findings"]:
        if finding.get("verdict") not in {"unsupported", "uncertain"}:
            continue
        sentence = finding["sentence"]
        context = _context_for_finding(article, sentence)
        source_url = finding.get("source_url", "")
        if not isinstance(source_url, str):
            source_url = ""
        source_url = source_url[:512]
        source_quote = finding.get("evidence_quote", "")
        if not isinstance(source_quote, str):
            source_quote = ""

        quote_issues = finding.get("quotation_integrity_issues", [])
        if not isinstance(quote_issues, list):
            quote_issues = []
        safe_quote_issues = [
            {
                "quotation": issue.get("quotation", "")[:500],
                "source_url": issue.get("source_url", "")[:2048],
                "evidence_quote": issue.get("evidence_quote", "")[:500],
                "reason": issue.get("reason", "")[:300],
            }
            for issue in quote_issues
            if isinstance(issue, dict)
        ][:20]

        sentence_terms = _term_set(sentence)
        relevant_source_urls = list(dict.fromkeys(
            [source_url]
            + [
                issue["source_url"][:512]
                for issue in safe_quote_issues
                if issue["source_url"]
            ]
        ))
        ranked = []
        for relevant_url in relevant_source_urls:
            for item in direct_by_url.get(relevant_url, []):
                evidence_terms = _term_set(
                    item["claim"] + " " + item["quote"] + " " + item["qualification"]
                )
                exact_match = bool(source_quote) and (
                    _normalise_quote(source_quote) == _normalise_quote(item["quote"])
                )
                quote_match = any(
                    issue["source_url"] == relevant_url
                    and _normalise_quote(issue["quotation"])
                    == _normalise_quote(item["quote"])
                    for issue in safe_quote_issues
                )
                ranked.append((
                    1 if exact_match or quote_match else 0,
                    len(sentence_terms & evidence_terms),
                    item,
                ))
        ranked.sort(key=lambda value: (value[0], value[1]), reverse=True)

        evidence = []
        for exact_match, overlap, item in ranked:
            if len(evidence) >= MAX_REPAIR_EVIDENCE_ITEMS:
                break
            if not exact_match and overlap == 0:
                continue
            evidence.append({
                "source_url": item["source_url"][:512],
                "claim": item["claim"][:400],
                "exact_direct_excerpt": item["quote"][:MAX_REPAIR_EVIDENCE_CHARS],
                "qualification": item["qualification"][:400],
            })

        brief.append({
            "original_sentence": sentence,
            "original_context": context,
            "verdict": finding["verdict"],
            "source_url": source_url,
            "finding_reason": (
                finding.get("reason", "")[:200]
                if isinstance(finding.get("reason"), str) else ""
            ),
            "quotation_integrity_issues": safe_quote_issues,
            "evidence": evidence,
        })
    if len(brief) != len(actionable):
        raise ValueError("Compact repair brief does not contain every actionable finding.")
    return brief


def _apply_repair_patches(article, payload, actionable_sentences=None):
    """Apply exact, non-overlapping patches only inside fact-check FIX sentences."""
    if not isinstance(payload, dict) or set(payload) != {"patches"}:
        raise ValueError("Repair agent returned an invalid patch document.")
    patches = payload["patches"]
    if not isinstance(patches, list) or len(patches) > MAX_REPAIR_PATCHES:
        raise ValueError("Repair agent patch list is invalid or exceeds its safe patch limit.")
    validated = []
    occupied = []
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
            or len(replacement) > MAX_REPAIR_PATCH_REPLACEMENT_CHARS
            or "\n" in replacement or "\r" in replacement
            or not isinstance(reason, str) or not reason.strip()
            or len(reason) > MAX_REPAIR_PATCH_REASON_CHARS
        ):
            raise ValueError("Repair agent returned an incomplete or oversized patch.")
        if re.search(r"(?m)^#{1,6}\s+", replacement):
            raise ValueError("Repair patch cannot introduce or restructure Markdown headings.")
        original_urls = set(re.findall(r"https?://[^\s)]+", original))
        replacement_urls = set(re.findall(r"https?://[^\s)]+", replacement))
        if not replacement_urls.issubset(original_urls):
            raise ValueError("Repair patch cannot introduce new source URLs or citations.")
        if original == replacement:
            raise ValueError("Repair agent returned a no-op patch.")
        if not isinstance(actionable_sentences, list) or not any(
            original in sentence for sentence in actionable_sentences
        ):
            raise ValueError(
                "Repair patch is not contained in an explicitly actionable fact-check sentence."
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
        validated.append((first, original, replacement))
    revised = article
    for _, original, replacement in sorted(validated, reverse=True):
        revised = revised.replace(original, replacement, 1)
    return revised, len(validated)


def _original_quote_reference(original_article, sources, claim_ledger, relevant_quotations=None):
    """Describe first-draft quotations and whether each is exact DIRECT evidence."""
    from .article_writer import _extract_published_quotations

    source_text_by_url = {
        item["source_url"]: item["content"]
        for item in sources
        if isinstance(item, dict)
        and isinstance(item.get("source_url"), str)
        and isinstance(item.get("content"), str)
    }
    entries = []
    seen = set()
    relevant = None
    if relevant_quotations is not None:
        relevant = {
            normalize_quote_text(item)
            for item in relevant_quotations
            if isinstance(item, str) and normalize_quote_text(item)
        }
    for quotation in _extract_published_quotations(original_article):
        normalized = normalize_quote_text(quotation)
        if not normalized or normalized in seen or (relevant is not None and normalized not in relevant):
            continue
        seen.add(normalized)
        verified_urls = []
        for item in claim_ledger:
            if (
                not isinstance(item, dict)
                or item.get("evidence_status") != "DIRECT"
                or not isinstance(item.get("source_url"), str)
                or not isinstance(item.get("quote"), str)
                or normalize_quote_text(item["quote"]) != normalized
            ):
                continue
            source_text = source_text_by_url.get(item["source_url"])
            if source_text and quote_matches_source(quotation, source_text):
                verified_urls.append(item["source_url"])
        entries.append({
            "original_quote": quotation,
            "verified_direct_source_urls": sorted(set(verified_urls)),
        })
    return json.dumps(entries, ensure_ascii=False, separators=(",", ":"))


def repair_article(article, research_record, diagnostics, title,
                   primary_keyword, word_target=1800):
    """Apply every evidence-backed correction in small, independently validated batches."""
    if not isinstance(article, str) or not article.strip() or len(article) > MAX_REPAIR_ARTICLE_CHARS:
        raise ValueError("Repair agent received invalid article text.")
    if not isinstance(diagnostics, dict):
        raise ValueError("Repair agent requires structured review diagnostics.")
    original_article = diagnostics.get("original_article", article)
    if (
        not isinstance(original_article, str)
        or not original_article.strip()
        or len(original_article) > MAX_REPAIR_ARTICLE_CHARS
    ):
        raise ValueError("Repair agent received an invalid original-draft quotation reference.")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Repair agent requires an article title.")
    if not isinstance(primary_keyword, str) or not primary_keyword.strip():
        raise ValueError("Repair agent requires a primary keyword.")

    fact_check_report = diagnostics.get("fact_check_report")
    if not isinstance(fact_check_report, dict):
        raise ValueError("Repair agent requires the dedicated fact-checker correction report.")
    actionable_sentences = _actionable_repair_findings(fact_check_report)
    current_word_count = count_article_words(article)
    if not actionable_sentences:
        return {
            "article": article,
            "model": "not-run",
            "word_count": current_word_count,
            "patch_count": 0,
            "attempts": 0,
            "repair_required": False,
            "skip_reason": "No sentence-level unsupported or uncertain finding requires correction.",
            "approval_granted": False,
        }

    validate_word_target(word_target)
    minimum_words = minimum_article_words(word_target)
    pipeline_contract = research_record.get("pipeline_contract")
    if not isinstance(pipeline_contract, dict):
        raise ValueError("Repair agent requires the mandatory pipeline contract handoff.")
    validate_pipeline_contract(pipeline_contract)
    if pipeline_contract["editorial_policy"]["target_words"] != word_target:
        raise ValueError("Repair target does not match the pipeline contract.")
    if pipeline_contract["editorial_policy"]["minimum_words"] != minimum_words:
        raise ValueError("Repair completeness floor does not match the pipeline contract.")
    if pipeline_contract["editorial_policy"]["maximum_words"] != MAX_ARTICLE_WORDS:
        raise ValueError("Repair maximum length does not match the pipeline contract.")
    contract_instructions = render_stage_instructions(pipeline_contract, "targeted_repair")

    sources = _source_records(research_record)
    claim_ledger = research_record.get("claim_evidence_map")
    if not isinstance(claim_ledger, list) or not claim_ledger:
        raise ValueError("Repair agent requires the validated claim-level evidence map.")
    findings = [
        item for item in fact_check_report["findings"]
        if isinstance(item, dict) and item.get("verdict") in {"unsupported", "uncertain"}
    ]
    if len(findings) != len(actionable_sentences):
        raise ValueError("Repair findings do not match the actionable sentence inventory.")

    api_key = os.getenv("GEMINI_API_KEY")
    if not isinstance(api_key, str) or not api_key.strip():
        raise RuntimeError("GEMINI_API_KEY is not configured for article repair.")
    model = os.getenv("GEMINI_REPAIR_MODEL", "gemini-3.8-flash").strip()
    if not model:
        raise RuntimeError("Gemini repair model configuration is invalid.")

    from google.genai import types as genai_types

    repair_patch_schema = {
        "type": "OBJECT",
        "properties": {
            "patches": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "original_text": {"type": "STRING"},
                        "replacement_text": {"type": "STRING"},
                        "reason": {"type": "STRING"},
                    },
                    "required": ["original_text", "replacement_text", "reason"],
                },
            },
        },
        "required": ["patches"],
    }
    generation_config = genai_types.GenerateContentConfig(
        max_output_tokens=MAX_REPAIR_OUTPUT_TOKENS,
        response_mime_type="application/json",
        response_schema=repair_patch_schema,
        thinking_config=genai_types.ThinkingConfig(thinking_level="low"),
    )

    # The first writer draft remains the quotation baseline across resumed runs.
    # Only flagged current-article context, original quote references, and matched
    # evidence are sent to Gemini; the full article and source corpus stay local.
    revised = article
    total_patches = 0
    batch_count = 0
    client = genai.Client(
        api_key=api_key.strip(),
        http_options=gemini_http_options(),
    )
    try:
        pending_batches = [
            findings[start_index:start_index + MAX_REPAIR_FINDINGS]
            for start_index in range(0, len(findings), MAX_REPAIR_FINDINGS)
        ]
        while pending_batches:
            batch_findings = pending_batches.pop(0)
            batch_sentences = [
                item["sentence"] for item in batch_findings
            ]
            from .article_writer import _extract_published_quotations
            batch_quotations = [
                quotation
                for sentence in batch_sentences
                for quotation in _extract_published_quotations(sentence)
            ]
            original_quote_reference = _original_quote_reference(
                original_article,
                sources,
                claim_ledger,
                relevant_quotations=batch_quotations,
            )
            batch_report = {
                **fact_check_report,
                "passed": False,
                "findings": batch_findings,
            }
            compact_brief = _build_compact_repair_brief(
                revised, batch_report, sources, claim_ledger
            )
            if compact_brief is None:
                if len(batch_findings) > 1:
                    midpoint = len(batch_findings) // 2
                    pending_batches[0:0] = [
                        batch_findings[:midpoint],
                        batch_findings[midpoint:],
                    ]
                    continue
                raise ValueError(
                    "A single repair finding exceeds the safe evidence brief size; no corrections were committed."
                )
            fact_check_text = json.dumps(
                compact_brief, ensure_ascii=False, separators=(",", ":")
            )
            if len(fact_check_text) > MAX_REPAIR_BRIEF_CHARS:
                if len(batch_findings) > 1:
                    midpoint = len(batch_findings) // 2
                    pending_batches[0:0] = [
                        batch_findings[:midpoint],
                        batch_findings[midpoint:],
                    ]
                    continue
                raise ValueError(
                    "A single repair finding exceeds the safe evidence brief size; no corrections were committed."
                )

            prompt = f"""
You are a precision correction agent, not a writer.
The first writer draft is retained separately as the immutable quotation reference.
The current candidate article is the patch target; you receive exact flagged text
and its local paragraph context. The application validates every patch against
that current article and validates quotation continuity against the first draft.

{contract_instructions}

STRICT CORRECTION RULES:
- Correct only the exact unsupported or uncertain sentence findings below.
- Use only a directly matched DIRECT evidence excerpt supplied for that finding.
- If the supplied DIRECT evidence establishes a narrower correction, change only
  the smallest exact contiguous span needed and preserve every qualification.
- If no supplied DIRECT evidence establishes the claim, remove only the exact
  unsupported claim or sentence. Never replace it with model memory, assumptions,
  industry convention, or an invented alternative.
- Preserve all unaffected wording, paragraphs, headings, sections, citations,
  order, and article depth. Do not rewrite, polish, summarize, expand, shorten,
  restructure, or regenerate any other part of the article.
- Do not add facts, claims, prices, features, dates, statistics, sources, citations,
  examples, quotations, or plan entitlements.
- ORIGINAL-QUOTATION CORRECTION RULE:
{QUOTATION_INTEGRITY_POLICY}
- The first writer draft is the quotation reference across all repair runs.
  The exact original quotations and their DIRECT-source verification status are
  listed below. Preserve verified original wording exactly; remove unverified
  quotations. A correction may use only exact source wording from the DIRECT ledger.
- Do not alter quotations or supported material outside flagged sentences.
- Every original_text must be copied character-for-character from the current
  candidate article, occur exactly once, and be wholly contained in one flagged
  sentence or quotation-containing paragraph.
- If quotation_integrity_issues are listed, resolve every listed quotation in
  that paragraph. Retain only exact DIRECT source wording or remove the
  unverified quotation and misleading attribution.
- If an unsupported quote appears multiple times in one paragraph, use that
  unique full paragraph as the patch span and correct every such occurrence in
  one minimal patch.
- Patches must be minimal, unique, non-overlapping, and evidence-backed.
- Return an empty patches array if no safe correction can be made. Unresolved
  findings remain failures for downstream independent checks.
- Return only the required JSON object. Never return a revised article.

ARTICLE TITLE: {title}
PRIMARY KEYWORD: {primary_keyword}
ARTICLE LENGTH: minimum 300 words. Require one section heading for 300–499
words, two for 500–1,199 words, and three for 1,200 words or more.
1,200+ words is preferred, not mandatory. There is no maximum article word count.
Configured target: {word_target} words; it is advisory, never a reason to cut content.

ORIGINAL WRITER-DRAFT QUOTATIONS (verbatim; empty source list means unverified):
{original_quote_reference}

COMPACT FACT-CHECK FINDINGS AND MATCHED EVIDENCE:
{fact_check_text}

JSON OUTPUT SHAPE:
{{"patches":[{{"original_text":"exact original span","replacement_text":"minimal verified correction or empty string","reason":"brief evidence-based reason"}}]}}
"""
            if len(prompt) > MAX_REPAIR_PROMPT_CHARS:
                if len(batch_findings) > 1:
                    midpoint = len(batch_findings) // 2
                    pending_batches[0:0] = [
                        batch_findings[:midpoint],
                        batch_findings[midpoint:],
                    ]
                    continue
                raise ValueError(
                    "A single repair finding exceeds the safe prompt budget; no corrections were committed."
                )

            response, used_model = generate_content_with_fallback(
                client,
                prompt,
                model,
                model,
                config=generation_config,
                max_attempts=2,
                fallback_max_attempts=1,
                allow_fallback=False,
            )
            raw_response = getattr(response, "text", None)
            raw_response = raw_response.strip() if isinstance(raw_response, str) else ""
            finish_reason = _repair_response_diagnostics(
                response, raw_response, len(prompt)
            )
            if finish_reason in {"MAX_TOKENS", "MAX_OUTPUT_TOKENS", "CONTINUATION"}:
                if len(batch_findings) > 1:
                    midpoint = len(batch_findings) // 2
                    pending_batches[0:0] = [
                        batch_findings[:midpoint],
                        batch_findings[midpoint:],
                    ]
                    print(
                        "Repair response reached the Gemini output-token limit. "
                        f"Splitting {len(batch_findings)} findings into "
                        f"{midpoint} and {len(batch_findings) - midpoint}."
                    )
                    continue
                raise RuntimeError(
                    "Gemini reached the output-token limit for one repair finding; "
                    "no article changes were committed."
                )
            if not raw_response:
                raise RuntimeError(
                    "Repair agent returned an empty patch response; see finish-reason diagnostics."
                )
            cleaned = raw_response.strip()
            fence = chr(96) * 3
            if cleaned.startswith(fence):
                cleaned = re.sub(
                    r"^" + re.escape(fence) + r"(?:json)?\s*|\s*" + re.escape(fence) + r"$",
                    "",
                    cleaned,
                    flags=re.IGNORECASE,
                )
            try:
                patch_payload = json.loads(cleaned)
            except json.JSONDecodeError as error:
                raise RuntimeError("Repair agent did not return valid JSON patches.") from error

            revised, patch_count = _apply_repair_patches(
                revised,
                patch_payload,
                actionable_sentences=batch_sentences,
            )
            total_patches += patch_count
            batch_count += 1
            if len(revised) > MAX_REPAIR_ARTICLE_CHARS:
                raise RuntimeError("Patched article exceeds the supported processing size.")
    finally:
        client.close()

    revised_word_count = count_article_words(revised)
    if not revised.strip() or not re.search(r"(?m)^#{1,6}\s+\S", revised):
        raise RuntimeError("Patched article is not a structured Markdown article.")
    return {
        "article": revised,
        "model": model,
        "word_count": revised_word_count,
        "patch_count": total_patches,
        "attempts": batch_count,
        "repair_required": True,
        "approval_granted": False,
    }

