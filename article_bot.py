#!/usr/bin/env python3
"""Small SaaS Pricing Lab article builder. Uses only the Python standard library."""
import argparse
import base64
import datetime as dt
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
API_ROOT = "https://generativelanguage.googleapis.com/v1beta/models/"
SITE = os.getenv("WP_URL", "https://saaspricinglab.com").rstrip("/")
MIN_WORDS = 300


def request_json(url, payload=None, headers=None, timeout=90):
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, headers=headers or {}, method="GET" if data is None else "POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read()
            return json.loads(raw.decode("utf-8", "replace")) if "json" in response.headers.get("Content-Type", "") else raw.decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:1200]
        raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc


def gemini(prompt, search=False):
    key = os.environ["GEMINI_API_KEY"]
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.35, "maxOutputTokens": 8192, "responseMimeType": "application/json"},
    }
    if search:
        body["tools"] = [{"google_search": {}}]
    result = request_json(
        f"{API_ROOT}{MODEL}:generateContent?key={urllib.parse.quote(key)}",
        body, {"Content-Type": "application/json"}, timeout=180,
    )
    candidates = result.get("candidates", [])
    if not candidates:
        raise RuntimeError("Gemini returned no candidate")
    parts = candidates[0].get("content", {}).get("parts", [])
    text = "".join(p.get("text", "") for p in parts)
    text = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", text, flags=re.I)
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        # Retry one malformed structured response once; keep the same model,
        # source-search setting, and strict downstream validators.
        retry_body = dict(body)
        retry_body["contents"] = [{"role": "user", "parts": [{"text": prompt + "\n\nIMPORTANT: Your previous response was not valid JSON. Return one complete, syntactically valid JSON object only, with every required key and no Markdown fences. Do not omit any required evidence records."}]}]
        retry_result = request_json(
            f"{API_ROOT}{MODEL}:generateContent?key={urllib.parse.quote(key)}",
            retry_body, {"Content-Type": "application/json"}, timeout=180,
        )
        retry_candidates = retry_result.get("candidates", [])
        if not retry_candidates:
            raise RuntimeError("Gemini returned no candidate on JSON retry")
        retry_parts = retry_candidates[0].get("content", {}).get("parts", [])
        retry_text = "".join(p.get("text", "") for p in retry_parts)
        retry_text = re.sub(r"^\\s*```(?:json)?\\s*|\\s*```\\s*$", "", retry_text, flags=re.I)
        try:
            parsed = json.loads(retry_text)
        except json.JSONDecodeError as exc:
            finish_reason = retry_candidates[0].get("finishReason", "unknown")
            raise RuntimeError(f"Gemini returned malformed JSON twice; retry finishReason={finish_reason}; response={retry_text[:1000]}") from exc
        candidates = retry_candidates
    chunks = candidates[0].get("groundingMetadata", {}).get("groundingChunks", [])
    grounded = []
    for chunk in chunks:
        web = chunk.get("web", {})
        if web.get("uri", "").startswith("http"):
            grounded.append({"title": web.get("title", ""), "url": web["uri"]})
    return parsed, grounded


def page_text(url):
    req = urllib.request.Request(url, headers={"User-Agent": "SaaSPricingLabResearchBot/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=25) as response:
            if response.status != 200:
                return "", url, ""
            final_url = response.geturl()
            raw = response.read(1_500_000).decode("utf-8", "replace")
    except Exception:
        return "", url, ""
    title_match = re.search(r"(?is)<title\b[^>]*>(.*?)</title>", raw)
    page_title = html.unescape(re.sub(r"(?s)<[^>]+>", "", title_match.group(1))).strip() if title_match else ""
    raw = re.sub(r"(?is)<(script|style|noscript|svg).*?>.*?</\1>", " ", raw)
    raw = re.sub(r"(?s)<[^>]+>", " ", raw)
    return re.sub(r"\s+", " ", html.unescape(raw))[:18000], final_url, page_title


def wp_auth():
    user = os.environ["WP_USER"]
    password = os.environ["WP_APP_PASSWORD"].replace(" ", "")
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    return {
        "Authorization": f"Basic {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    }


def existing_posts():
    titles, future_dates = [], []
    auth = wp_auth()
    # Published titles are public. For non-public posts, limit the request to
    # the authenticated account's own drafts/future posts so WordPress does
    # not reject access to other authors' content.
    me = request_json(SITE + "/wp-json/wp/v2/users/me?context=edit", headers=auth, timeout=45)
    author_id = me.get("id")
    if not author_id:
        raise RuntimeError("WordPress did not return the authenticated user's ID")
    for status in ("publish", "draft", "future"):
        for page in range(1, 11):
            author_filter = "" if status == "publish" else f"&author={author_id}"
            url = SITE + f"/wp-json/wp/v2/posts?per_page=100&page={page}&status={status}{author_filter}&_fields=slug,title,date_gmt,status"
            try:
                rows = request_json(url, headers=auth, timeout=45)
            except RuntimeError as exc:
                if page > 1 and ("rest_post_invalid_page_number" in str(exc) or "invalid page number" in str(exc).lower()):
                    break
                raise
            if not rows:
                break
            titles.extend(html.unescape(re.sub("<[^>]+>", "", row.get("title", {}).get("rendered", ""))) for row in rows)
            for row in rows:
                if row.get("status") == "future" and row.get("date_gmt"):
                    try:
                        future_dates.append(dt.datetime.fromisoformat(row["date_gmt"].replace("Z", "+00:00")))
                    except ValueError:
                        pass
            if len(rows) < 100:
                break
    return titles, max(future_dates, default=None)


def clean_html(value):
    value = re.sub(r"(?is)<script.*?</script>|<style.*?</style>", "", value or "")
    return value.strip()


def word_count(value):
    plain = html.unescape(re.sub(r"<[^>]+>", " ", value))
    return len(re.findall(r"\b[\w’'-]+\b", plain))


def comparable_text(value):
    # Normalize only HTML entities and whitespace; never change words, numbers, or punctuation.
    plain = html.unescape(re.sub(r"<[^>]+>", " ", value))
    return re.sub(r"\s+", " ", plain).strip()


def source_contains_exact(phrase, sources):
    target = comparable_text(phrase)
    return bool(target) and any(target in comparable_text(source["text"]) for source in sources)


def verbatim_overlap(body, sources, allowed_passages=(), ngram_size=10):
    """Measure exact long-phrase overlap, excluding verified exact price/quote passages."""
    article_words = re.findall(r"[a-z0-9]+(?:['’-][a-z0-9]+)?", comparable_text(body).lower())
    if len(article_words) < ngram_size:
        raise RuntimeError("Article is too short for the originality check")
    allowed_positions = set()
    for passage in allowed_passages:
        passage_words = re.findall(r"[a-z0-9]+(?:['’-][a-z0-9]+)?", comparable_text(passage).lower())
        if passage_words:
            for i in range(max(0, len(article_words) - len(passage_words) + 1)):
                if article_words[i:i + len(passage_words)] == passage_words:
                    allowed_positions.update(range(i, i + len(passage_words)))
    ratios = []
    for source in sources:
        source_words = re.findall(r"[a-z0-9]+(?:['’-][a-z0-9]+)?", comparable_text(source["text"]).lower())
        source_ngrams = {
            tuple(source_words[i:i + ngram_size])
            for i in range(max(0, len(source_words) - ngram_size + 1))
        }
        matched_positions = set()
        for i in range(max(0, len(article_words) - ngram_size + 1)):
            positions = set(range(i, i + ngram_size))
            if positions & allowed_positions:
                continue
            if tuple(article_words[i:i + ngram_size]) in source_ngrams:
                matched_positions.update(positions)
        eligible = max(1, len(article_words) - len(allowed_positions))
        ratios.append((len(matched_positions) / eligible, source))
    return max(ratios, key=lambda item: item[0]) if ratios else (0.0, None)



def verbatim_overlap_examples(body, sources, allowed_passages=(), ngram_size=10, limit=8):
    """Return exact matching phrases so the rewrite can target actual overlap."""
    words = re.findall(r"[a-z0-9]+(?:['’-][a-z0-9]+)?", comparable_text(body).lower())
    allowed = set()
    for passage in allowed_passages:
        pwords = re.findall(r"[a-z0-9]+(?:['’-][a-z0-9]+)?", comparable_text(passage).lower())
        for i in range(max(0, len(words) - len(pwords) + 1)):
            if pwords and words[i:i + len(pwords)] == pwords:
                allowed.update(range(i, i + len(pwords)))
    found = []
    for source in sources:
        sw = re.findall(r"[a-z0-9]+(?:['’-][a-z0-9]+)?", comparable_text(source["text"]).lower())
        grams = {tuple(sw[i:i + ngram_size]) for i in range(max(0, len(sw) - ngram_size + 1))}
        seen = set()
        for i in range(max(0, len(words) - ngram_size + 1)):
            phrase = tuple(words[i:i + ngram_size])
            if any(pos in allowed for pos in range(i, i + ngram_size)):
                continue
            if phrase in grams and phrase not in seen:
                seen.add(phrase)
                found.append({"source_url": source["url"], "phrase": " ".join(phrase)})
                if len(found) >= limit:
                    return found
    return found

def check_verbatim_overlap(body, sources, allowed_passages=(), threshold=0.20):
    overlap, _ = verbatim_overlap(body, sources, allowed_passages)
    if overlap > threshold:
        raise RuntimeError(
            f"Originality check failed: {overlap:.0%} of article wording overlaps "
            "one source in exact 10-word sequences; rewrite independently"
        )

def extract_quoted_passages(value):
    passages = []
    # HTML blockquotes are treated as quotations even without quote marks.
    passages.extend(re.findall(r"(?is)<blockquote\b[^>]*>(.*?)</blockquote>", value))
    plain = html.unescape(re.sub(r"<[^>]+>", " ", value))
    # Paired double quotation marks and explicit single-quoted passages.
    patterns = [
        r"“([^”]{3,})”",
        r"\u201c([^\u201d]{3,})\u201d",
        r'"([^"\n]{3,})"',
        r"‘([^’]{3,})’",
        r"'([^'\n]{12,})'",
    ]
    for pattern in patterns:
        passages.extend(re.findall(pattern, plain))
    return [comparable_text(p) for p in passages if comparable_text(p)]


def build_article(previous_titles):
    prompt = f"""
ROLE AND GOAL
You are the lead SaaS pricing researcher and practical editorial writer for SaaS Pricing Lab.
Create ONE original, genuinely useful article that helps a SaaS buyer, founder, product leader,
finance leader, or operator make a better pricing decision. Do not write generic SEO filler.

TOPIC SELECTION
Choose a specific, timely-enough SaaS pricing question, decision, model, packaging issue, billing
practice, procurement concern, or monetization trade-off. Prefer a narrow topic with a clear reader
problem over a broad overview. Avoid these existing article titles/topics:
{json.dumps(previous_titles[-100:])}
Do not merely rename an existing topic. Do not force a current-news angle if the topic is evergreen.

RESEARCH AND EVIDENCE
Search the open web. No fixed publisher or domain allowlist. Use at least one strong, directly
relevant, fetchable source; prefer three or more independent sources when available. A single
strong source is acceptable when it is sufficient for the article's narrow scope. Prefer primary
sources for product terms, official pricing pages, documentation, contracts, and vendor policies;
use reputable specialist research or expert secondary sources for broader explanations. Check
publication/update dates where relevant and do not present stale information as current.
Use only URLs actually found and fetched. Never invent a source, author, title, URL, study, survey,
customer story, statistic, or citation. Do not treat a source's marketing claim as independently
proven fact. When sources disagree, describe the disagreement only if material and explain the
scope; do not silently blend incompatible claims.

ARTICLE LENGTH AND STRUCTURE
Aim for 450–650 words when the evidence supports it. The hard minimum is 300 words. Do not pad
or repeat ideas to reach a target. Use HTML with:
- One short opening paragraph that identifies the reader's problem and why the decision matters.
- At least THREE descriptive H2 sections, in a logical order.
- At least THREE readable paragraphs; keep each paragraph under about 100 words where practical
  and never over 140 words.
- A practical section with a clearly named H2 and a list of 3–5 concrete checks, questions, or
  actions the reader can actually use.
- A concise closing paragraph that gives a balanced takeaway, not a sales pitch.
- A Sources section will be appended by the system; do not create your own Sources list.
Do not include an H1 in html; WordPress supplies the article title as the page H1. Do not include
scripts, styles, shortcodes, tables used only for decoration, or visible raw HTML/code.

RECOMMENDED ARTICLE FLOW
1. Opening: state the concrete pricing problem and who is likely to face it.
2. Explain the pricing concept or decision in plain English. Define unfamiliar terms briefly.
3. Explain practical implications: how it affects buyer cost, seller revenue predictability,
   adoption, expansion, procurement, budgeting, or customer experience, but only where supported.
4. Compare meaningful trade-offs, including at least one limitation, risk, or situation where the
   approach may be a poor fit.
5. Give practical checks/questions and a balanced conclusion.
Adapt this flow to the topic; do not force irrelevant sections or headings.

WHAT THE ARTICLE MUST DELIVER
- A clear answer to the article's central question, not just a list of facts.
- Specific, actionable guidance tied to the evidence.
- A clear distinction between sourced facts and the writer's analysis or recommendations.
- Fair treatment of both benefits and drawbacks; avoid declaring one pricing model universally best.
- Useful context for the reader's decision: who benefits, who may lose, what to check, and what
  can change the outcome.
- If discussing a vendor/product, identify the exact product/plan and scope; do not generalize
  one plan's terms to the entire product or company.
- Use a hypothetical example only when it genuinely clarifies a concept. Label it hypothetical
  and do not invent real-world results, customer experiences, or unsupported numeric inputs.
- If evidence is insufficient for a claim, omit it or frame a clearly reasoned, non-factual
  recommendation without implying that it is an established fact.

VOICE AND STYLE
Write in natural, straightforward American English. Sound like a knowledgeable, careful human
editor explaining a decision to an intelligent non-specialist. Be clear, calm, specific, and
practical. Use active voice, varied but simple sentence structure, and concrete verbs.
Explain jargon the first time it appears. Use short paragraphs and descriptive, reader-friendly
headings. Address the reader directly only when it improves clarity.
Avoid hype, sales language, sensationalism, clickbait, fake urgency, clichés, robotic transitions,
repetitive conclusions, vague claims, and phrases such as "in today's fast-paced landscape",
"game-changer", "revolutionary", or "unlock the power". Do not mention being an AI.
Do not claim that a strategy is best for everyone. Do not overstate certainty or use unsupported
superlatives. Avoid unnecessary rhetorical questions and empty introductory sentences.

FACTUAL SAFETY — EVIDENCE FIRST, NO INVENTION
Before writing a factual sentence, verify that at least one fetched source contains a contiguous,
word-for-word passage of 8 or more words that directly supports the complete claim. Do not write
a claim first and search for a loosely related excerpt afterward. A source mentioning the same
general topic is not enough. Do not join separate source fragments to manufacture support.
Use strong, relevant sources for factual claims; do not rely on weak promotional or generic vendor
blogs for market-wide conclusions. One strong source is acceptable when it directly supports the
claim; prefer three or more independent strong sources when available.
Every factual statement must be supported by the fetched sources or be clearly marked as analysis,
advice, or a hypothetical illustration. Do not invent or infer statistics, market shares, adoption
rates, dates, product capabilities, plan limits, integrations, customer outcomes, legal obligations,
or company policies. Do not turn a possibility into a fact. Avoid broad industry claims unless
multiple strong sources directly establish them. Keep claims within the exact product, plan,
region, customer type, and time period covered by the source.
For practical recommendations, use clearly recognizable advice or conditional questions (for
example, "Ask the vendor how usage is measured" or "Check whether spending alerts can be set").
Do not present recommendations as facts about what companies must do or what outcomes will occur.
Avoid claims about what "most companies", "vendors", "finance leaders", or "the market" do unless
the supplied evidence directly establishes that exact population-level claim.

ABSOLUTE PRICE RULE
Every price and every part of a price claim must be copied word-for-word exactly as it appears in
ONE individual fetched source, including currency, amount, plan name, billing period, seat basis,
minimums, qualifiers, and surrounding wording. Do not normalize, paraphrase, round, infer,
convert, calculate, or combine details from different sources. Do not calculate totals or
comparisons from source prices. If the complete exact wording cannot be verified in one source,
omit the price claim entirely. Do not invent a price merely to make the article concrete.

ABSOLUTE QUOTE RULE
Every direct quote, text in quotation marks, or blockquote must be copied word-for-word exactly
from ONE cited source. Do not correct grammar, shorten, stitch excerpts, or paraphrase inside
quotation marks. Prefer no direct quotes; explain the point in original words instead. Do not
place ordinary product labels or terms in quotation marks unless they are exact source quotations.

ORIGINALITY AND ATTRIBUTION
Write the explanation and analysis independently. Do not follow a source's sentence structure,
paragraph sequence, or distinctive phrasing. Do not lightly synonym-swap copied text. Synthesize
the relevant facts, explain their practical meaning, and attribute specific factual claims with
clear source links in the sources array. Common technical terms and exact verified price/quote
passages are the only expected verbatim exceptions.

TITLE AND EXCERPT
Write an accurate, specific title that tells readers what decision or question the article helps
with. Avoid clickbait and unsupported promises. Create a useful slug in lowercase hyphenated form.
Write an excerpt of 40–220 characters that accurately summarizes the article without adding claims.

FINAL SELF-REVIEW BEFORE RETURNING
Check that the article:
- Answers one clear reader question and stays focused on its topic.
- Meets the 300-word minimum without padding.
- Has at least three descriptive H2 headings, three readable paragraphs, and a practical list
  containing 3–5 specific checks or actions.
- Explains trade-offs and at least one limitation or poor-fit case.
- Contains no unsupported facts, fabricated numbers, fake quotes, or invented examples presented
  as real.
- Preserves exact source wording for every price-bearing sentence and direct quotation; otherwise
  removes it.
- Uses original wording and structure rather than copying source passages.
- Has a title, slug, excerpt, and source URLs that match the article.

Return ONLY valid JSON with exactly these keys: topic, title, slug, excerpt, html, sources.
html must contain article paragraphs, H2 headings, and the practical list; no H1 and no Sources
section. sources must be an array of objects with title and url, using only URLs actually found
during research. Include three or more independent sources when available, but do not add weak or
irrelevant sources just to increase the count.
"""
    article, grounded = gemini(prompt, search=True)
    sources = article.get("sources", [])
    # Grounding URLs are authoritative discovery results; merge them without duplicates.
    seen = {s.get("url") for s in sources if isinstance(s, dict)}
    for source in grounded:
        if source["url"] not in seen:
            sources.append(source)
            seen.add(source["url"])
    verified = []
    for source in sources[:8]:
        url = source.get("url", "")
        if url.startswith("https://") or url.startswith("http://"):
            text, final_url, page_title = page_text(url)
            final_host = urllib.parse.urlparse(final_url).netloc.lower()
            # Keep the publisher's final destination, not Google's temporary grounding redirect.
            if len(text) > 500 and final_host and "vertexaisearch.cloud.google.com" not in final_host:
                if final_url not in {item["url"] for item in verified}:
                    source_title = str(source.get("title") or "").strip()
                    if not source_title or re.fullmatch(r"(?:https?://)?(?:www\\.)?[^\\s/]+", source_title):
                        source_title = page_title or final_url
                    verified.append({"title": source_title, "url": final_url, "text": text})
    if not verified:
        raise RuntimeError("No research source could be fetched and checked")
    article["sources"] = verified
    body = clean_html(article.get("html", ""))
    for expansion_attempt in range(5):
        if word_count(body) >= MIN_WORDS:
            break
        expansion_prompt = f"""
Improve the article only where it is genuinely underdeveloped. Return the complete article at
approximately 450–650 words, while keeping it concise and useful. Add specific explanation of
reader implications, trade-offs, limitations, or practical decision checks only when supported
by the fetched sources or clearly identified as neutral analysis. Preserve all useful material,
the topic, and the existing logical structure. Do not pad, repeat, or add generic filler.
Keep at least three descriptive H2 headings, short paragraphs, and a practical list of 3–5
specific checks/actions. Keep every factual claim within the evidence. Do not invent statistics,
prices, dates, features, policies, customer results, or sources. Every price-bearing sentence
must remain copied word-for-word from one individual source; every direct quotation must also
remain exact or be omitted. Return ONLY JSON with one key: html.
CURRENT ARTICLE:
{body}
FETCHED SOURCES:
{json.dumps([{"url": s["url"], "text": s["text"][:7000]} for s in verified], ensure_ascii=False)}
"""
        expanded, _ = gemini(expansion_prompt)
        expanded_body = clean_html(expanded.get("html", ""))
        if not expanded_body or word_count(expanded_body) <= word_count(body):
            continue
        body = expanded_body
    if word_count(body) < MIN_WORDS:
        raise RuntimeError(f"Article is too short after five source-based expansion attempts ({word_count(body)} words; minimum {MIN_WORDS})")
    # Every price-bearing sentence and every explicit quotation must occur verbatim
    # in at least one individually fetched source. Only whitespace/HTML entities are normalized.
    plain_body = comparable_text(body)
    price_pattern = re.compile(r"(?:\$|€|£|¥|\bUSD\s?)\s?\d[\d,]*(?:\.\d+)?", re.I)
    # Repair only invalid price-bearing sentences; preserve all other article text.
    original_price_repair_word_count = word_count(body)
    for price_repair_attempt in range(2):
        invalid_price_sentences = [
            sentence for sentence in re.split(r"(?<=[.!?])\\s+", plain_body)
            if price_pattern.search(sentence) and not source_contains_exact(sentence, verified)
        ]
        if not invalid_price_sentences:
            break
        repair_prompt = f"""
Make the smallest possible edit to this article.
ONLY correct these invalid price-bearing sentences:
{json.dumps(invalid_price_sentences, ensure_ascii=False)}
Delete each unverified price statement or replace it with neutral, useful explanation
that contains no price, amount, range, billing term, or unsupported factual claim.
Do not edit any other sentence, paragraph, heading, verified quote, or verified price
sentence. Preserve all existing wording and HTML structure outside the exact offending
sentences. Do not rewrite, polish, shorten, or reorganize the article.
The result MUST contain at least {original_price_repair_word_count} words and at least
{MIN_WORDS} words. If that cannot be achieved safely, return the original article unchanged.
Return ONLY JSON with one key: html.
ARTICLE:
{body}
FETCHED SOURCES:
{json.dumps([{"url": source["url"], "text": source["text"][:7000]} for source in verified], ensure_ascii=False)}
"""
        repaired, _ = gemini(repair_prompt)
        repaired_body = clean_html(repaired.get("html", ""))
        if repaired_body and word_count(repaired_body) >= original_price_repair_word_count:
            repaired_plain = comparable_text(repaired_body)
            remaining_invalid_prices = [
                sentence for sentence in re.split(r"(?<=[.!?])\\s+", repaired_plain)
                if price_pattern.search(sentence) and not source_contains_exact(sentence, verified)
            ]
            if not remaining_invalid_prices:
                body = repaired_body
                plain_body = repaired_plain
    quote_passages = extract_quoted_passages(body)
    original_word_count = word_count(body)
    for quote_repair_attempt in range(2):
        invalid_quotes = [quote for quote in quote_passages if not source_contains_exact(quote, verified)]
        if not invalid_quotes:
            break
        # Minimal repair: preserve the existing article and all verified wording.
        quote_repair_prompt = f"""
Make the smallest possible edit to this article.
ONLY correct these invalid direct quotation(s):
{json.dumps(invalid_quotes, ensure_ascii=False)}
Do not rewrite, polish, reorganize, shorten, or otherwise change any other text.
Remove each invalid quotation or replace it with neutral, useful wording that makes no
unsupported factual claim. Preserve every verified price sentence and every valid quote
exactly. Preserve the HTML structure.
The final article MUST contain at least {original_word_count} words, equal to or greater
than the original word count, and at least {MIN_WORDS} words. If this cannot be done safely,
return the original article unchanged.
Return ONLY JSON with one key: html.
ARTICLE:
{body}
FETCHED SOURCES:
{json.dumps([{"url":source["url"],"text":source["text"][:7000]} for source in verified], ensure_ascii=False)}
"""
        quote_repaired, _ = gemini(quote_repair_prompt)
        candidate = clean_html(quote_repaired.get("html", ""))
        if candidate and word_count(candidate) >= original_word_count:
            candidate_plain = comparable_text(candidate)
            invalid_prices = [
                sentence for sentence in re.split(r"(?<=[.!?])\\s+", candidate_plain)
                if price_pattern.search(sentence) and not source_contains_exact(sentence, verified)
            ]
            candidate_quotes = extract_quoted_passages(candidate)
            if not invalid_prices and all(source_contains_exact(q, verified) for q in candidate_quotes):
                body = candidate
                plain_body = candidate_plain
                quote_passages = candidate_quotes
    for quote in quote_passages:
        if not source_contains_exact(quote, verified):
            raise RuntimeError("Direct quote or blockquote could not be safely corrected without reducing the original article word count")
    allowed_exact = [
        sentence for sentence in re.split(r"(?<=[.!?])\s+", plain_body)
        if price_pattern.search(sentence) and source_contains_exact(sentence, verified)
    ] + quote_passages
    # Target the measured overlap and retain only a valid rewrite that improves it.
    best_body, best_allowed = body, allowed_exact
    best_overlap, _ = verbatim_overlap(best_body, verified, best_allowed)
    for rewrite_attempt in range(5):
        if best_overlap <= 0.20:
            break
        examples = verbatim_overlap_examples(best_body, verified, best_allowed, limit=10)
        rewrite_prompt = f"""
Rewrite this article independently. Its measured exact 10-word-sequence overlap with one
source is {best_overlap:.1%}; the maximum allowed is 20%.
The phrases below are actual matches. Rebuild the relevant passages using different sentence
structures, order, framing, and vocabulary—not superficial synonym swaps. Preserve the same
topic, accurate meaning, practical value, headings, and buyer checks. Use plain English and
aim for 350–450 words, never below 300. Do not add facts, prices, dates, features, statistics,
or quotations. Preserve each verified price-bearing sentence and direct quotation EXACTLY
unchanged. Omit any other detail that cannot be expressed independently without adding facts.
Return ONLY JSON with one key: html.
MATCHING PHRASES TO REWRITE:
{json.dumps(examples, ensure_ascii=False)}
ARTICLE:
{best_body}
FETCHED SOURCES FOR FACTUAL CHECKING ONLY (do not copy their wording):
{json.dumps([{"url": item["url"], "text": item["text"][:7000]} for item in verified], ensure_ascii=False)}
"""
        rewritten, _ = gemini(rewrite_prompt)
        candidate = clean_html(rewritten.get("html", ""))
        if not candidate or word_count(candidate) < MIN_WORDS:
            continue
        candidate_plain = comparable_text(candidate)
        candidate_prices = [x for x in re.split(r"(?<=[.!?])\s+", candidate_plain) if price_pattern.search(x)]
        if any(not source_contains_exact(x, verified) for x in candidate_prices):
            continue
        candidate_quotes = extract_quoted_passages(candidate)
        if any(not source_contains_exact(q, verified) for q in candidate_quotes):
            continue
        candidate_allowed = candidate_prices + candidate_quotes
        candidate_overlap, _ = verbatim_overlap(candidate, verified, candidate_allowed)
        if candidate_overlap < best_overlap:
            best_body, best_allowed, best_overlap = candidate, candidate_allowed, candidate_overlap
    body, allowed_exact = best_body, best_allowed
    check_verbatim_overlap(body, verified, allowed_exact)

    # A focused editorial and evidence review: map material claims to source URLs,
    # identify overstatement, and assess whether readers can make a better decision.
    def run_editorial_audit(current_body, current_title, current_excerpt):
        prompt = f"""
You are an independent fact-checking editor for SaaS Pricing Lab.
Review the article claim by claim against ONLY the fetched source text below.
For every material factual claim, identify at least one exact source URL that directly supports it.
Do not treat a source merely mentioning a topic as support for a specific claim.
Flag claims that exaggerate what the evidence proves, imply causation from correlation,
use outdated/current language without date support, or generalize one vendor's policy to the market.
A source count is not proof. Do not invent support or accept unsupported claims.

STRICT PRICE AND QUOTE RULES:
Every price-bearing sentence must be copied word-for-word from one individual source.
Every direct quote/blockquote must be word-for-word exact from one individual source.
No rounding, paraphrasing, normalization, inference, or stitching.

READER-VALUE REVIEW:
The article should help a SaaS buyer, founder, or operator understand a specific pricing decision.
Check that it explains who is affected, practical implications, meaningful trade-offs or limitations,
and a practical section containing 3–5 specific questions or checks a reader can actually use. A broad sentence such as 'consider your needs' is not actionable. Questions should name the thing to inspect (for example usage variability, budget predictability, overage controls, value metric, customer segment, or margin exposure) only when relevant to the article's topic.
Avoid generic filler, repetitive conclusions, keyword stuffing, sensational titles,
fabricated first-hand experience, and claims of expertise not supplied by the author.
Use clear plain English, descriptive headings, short paragraphs, and a useful non-clickbait title.
Do not demand a fixed word count beyond the existing 300-word minimum.

Return ONLY JSON with this exact shape:
{{"pass":true_or_false,
"unsupported_claims":["specific claim and why evidence is insufficient"],
"overstatements":["specific exaggerated or misleading wording"],
"reader_value_gaps":["specific missing practical explanation"],
"style_issues":["specific readability or structure issue"],
"title_issue":"empty if acceptable, otherwise specific issue",
"excerpt_issue":"empty if acceptable, otherwise specific issue",
"claim_evidence":[{{"exact_sentence":"copy the complete sentence exactly as it appears in the article","classification":"fact|analysis|guidance|unsupported","source_urls":["exact URL from supplied sources"],"evidence":[{{"source_url":"exact supplied URL","exact_excerpt":"a contiguous exact excerpt copied from that source that directly supports this sentence"}}]}}],
"source_quality":[{{"url":"exact supplied source URL","classification":"primary|official|specialist_research|expert_secondary|weak","reason":"brief reason based on publisher, author, evidence and methodology"}}]}}
Review every supplied source carefully. Use these exact classifications:
- primary: original survey, dataset, experiment, financial filing, or research from the entity responsible for the data.
- official: official product/pricing documentation, release notes, policy pages, or regulatory documents.
- specialist_research: a dedicated research or analyst organization with relevant subject expertise and transparent evidence or methodology.
- expert_secondary: an independent specialist publication or recognized practitioner with a named author, relevant expertise, a publication date, and clear supporting evidence or references.
- weak: generic marketing-agency or web-development-agency blogs, generic SEO listicles, affiliate content, anonymous pages, unsupported promotional claims, thin rewrites, or sources that make claims without evidence.

Do not classify a source as expert_secondary merely because it is long, polished, or discusses SaaS. A company blog can qualify only when its author and subject expertise are relevant and its claims are supported. Do not use a fixed domain allowlist. Create one source_quality record for every fetched source and explain the classification briefly.
Create one claim_evidence record for EVERY complete article sentence containing a material factual assertion, interpretation, recommendation, or decision-relevant guidance. Copy the full sentence exactly into exact_sentence; do not summarize it. Do not omit broad or qualitative market claims such as "the market has gravitated toward", "has become dominant", "companies report advantages", "typically", "most", or similar statements. A fact requires at least one directly supporting supplied source URL AND at least one exact, contiguous source excerpt that directly supports the sentence. The excerpt must be copied exactly from that source, not paraphrased. Analysis must be explicitly framed as analysis and must not smuggle in factual premises. Guidance may be unsourced only when clearly presented as advice or a conditional decision framework, not as an empirical claim. Classify unsupported factual statements as unsupported and list them in unsupported_claims.
ARTICLE TITLE:
{current_title}
EXCERPT:
{current_excerpt}
ARTICLE HTML:
{current_body[:18000]}
COMPLETE SENTENCE INVENTORY (you MUST create exactly one claim_evidence record for every sentence below, including each list item/question; do not omit questions or sentences you consider obvious):
{json.dumps(article_audit_sentences(current_body), ensure_ascii=False)}
The sentence inventory is the required checklist. If a factual sentence cannot be directly supported by an exact excerpt, classify it as unsupported and list it in unsupported_claims. Clearly hypothetical examples may be classified as analysis only if explicitly labeled hypothetical in the article.
FETCHED SOURCES:
{json.dumps([{"url":s["url"],"title":s["title"],"text":s["text"][:9000]} for s in verified], ensure_ascii=False)}
"""
        result, _ = gemini(prompt)
        return result

    allowed_source_urls = {source["url"] for source in verified}

    def article_audit_sentences(value):
        # Build a deterministic inventory of reader-facing sentences so the model
        # cannot silently omit broad factual claims from its evidence map.
        blocks = re.findall(r"(?is)<p\b[^>]*>(.*?)</p>|<li\b[^>]*>(.*?)</li>", value)
        found = []
        for pair in blocks:
            fragment = next((part for part in pair if part), "")
            plain = comparable_text(fragment)
            for sentence in re.split(r"(?<=[.!?])\s+", plain):
                sentence = sentence.strip()
                if len(re.findall(r"\b[\w’'-]+\b", sentence)) >= 6 and sentence not in found:
                    found.append(sentence)
        return found

    expected_audit_sentences = set(article_audit_sentences(body))

    def audit_validation_issues(result):
        """Return precise deterministic reasons an otherwise clean editorial audit is rejected."""
        issues = []
        if not isinstance(result, dict):
            return ["Audit response is not a JSON object"]
        if result.get("pass") is not True:
            issues.append("Reviewer pass flag is not true")
        for key in ("unsupported_claims", "overstatements", "reader_value_gaps", "style_issues"):
            if result.get(key):
                issues.append(f"{key} is not empty")
        if result.get("title_issue"):
            issues.append("Title issue remains")
        if result.get("excerpt_issue"):
            issues.append("Excerpt issue remains")

        source_reviews = result.get("source_quality", [])
        strong_source_urls = set()
        reviewed_urls = []
        valid_labels = ("primary", "official", "specialist_research", "expert_secondary", "weak")
        for index, review in enumerate(source_reviews):
            if not isinstance(review, dict):
                issues.append(f"Source review #{index + 1} is not an object")
                continue
            url = review.get("url")
            label = review.get("classification")
            if url not in allowed_source_urls:
                issues.append(f"Source review #{index + 1} uses an unknown URL: {url}")
            reviewed_urls.append(url)
            if label not in valid_labels:
                issues.append(f"Source {url} has invalid classification: {label}")
            elif label != "weak":
                strong_source_urls.add(url)
        duplicates = sorted({url for url in reviewed_urls if reviewed_urls.count(url) > 1})
        missing_urls = sorted(allowed_source_urls - set(reviewed_urls))
        if duplicates:
            issues.append("Duplicate source-quality reviews: " + ", ".join(duplicates))
        if missing_urls:
            issues.append("Missing source-quality reviews: " + ", ".join(missing_urls))
        if set(reviewed_urls) - allowed_source_urls:
            issues.append("Source-quality review contains URLs not present in fetched sources")
        if not strong_source_urls:
            issues.append("No source was classified as strong")

        claims = result.get("claim_evidence", [])
        covered = []
        for index, claim in enumerate(claims):
            label = f"Claim #{index + 1}"
            if not isinstance(claim, dict):
                issues.append(f"{label} is not an object")
                continue
            sentence = comparable_text(str(claim.get("exact_sentence", "")))
            classification = claim.get("classification")
            urls = claim.get("source_urls", [])
            evidence = claim.get("evidence", [])
            if not sentence or sentence not in expected_audit_sentences:
                issues.append(f"{label} sentence does not exactly match the article sentence inventory: {sentence[:180]}")
            covered.append(sentence)
            if classification == "unsupported":
                issues.append(f"{label} is classified unsupported: {sentence[:180]}")
            elif classification == "fact":
                if not isinstance(urls, list) or not urls:
                    issues.append(f"{label} fact has no source_urls: {sentence[:180]}")
                elif not any(url in strong_source_urls for url in urls):
                    issues.append(f"{label} fact cites no source classified as strong: {sentence[:180]}")
                if not isinstance(evidence, list) or not evidence:
                    issues.append(f"{label} fact has no evidence excerpts: {sentence[:180]}")
                valid_evidence = False
                for item in evidence if isinstance(evidence, list) else []:
                    if not isinstance(item, dict):
                        continue
                    source_url = item.get("source_url")
                    excerpt = comparable_text(str(item.get("exact_excerpt", "")))
                    source = next((s for s in verified if s["url"] == source_url), None)
                    if source and source_url in (urls if isinstance(urls, list) else []) and len(re.findall(r"\b[\w’'-]+\b", excerpt)) >= 8 and excerpt in comparable_text(source["text"]):
                        valid_evidence = True
                if evidence and not valid_evidence:
                    issues.append(f"{label} has no exact, contiguous (8+ word) excerpt from one of its cited source_urls: {sentence[:180]}")
                numeric_claim = bool(re.search(r"\b\\d+(?:[,.]\\d+)?\\s?%|\b\\d{4}\b|\b(?:million|billion|trillion)\b", sentence, re.I))
                if numeric_claim and not any(
                    url in strong_source_urls and next((review.get("classification") for review in source_reviews if isinstance(review, dict) and review.get("url") == url), "") in ("primary", "official", "specialist_research")
                    for url in (urls if isinstance(urls, list) else [])
                ):
                    issues.append(f"{label} numerical claim lacks primary, official, or specialist-research support: {sentence[:180]}")
            elif classification in ("analysis", "guidance"):
                if not isinstance(urls, list) or any(url not in allowed_source_urls for url in urls):
                    issues.append(f"{label} analysis/guidance cites an unknown source URL: {sentence[:180]}")
            else:
                issues.append(f"{label} has invalid classification: {classification}")
        duplicate_claims = sorted({sentence for sentence in covered if covered.count(sentence) > 1})
        missing_claims = sorted(expected_audit_sentences - set(covered))
        extra_claims = sorted(set(covered) - expected_audit_sentences)
        if duplicate_claims:
            issues.append(f"Duplicate claim records: {len(duplicate_claims)}")
        if missing_claims:
            issues.append(f"Missing claim records: {len(missing_claims)}")
        if extra_claims:
            issues.append(f"Extra claim records: {len(extra_claims)}")
        return issues

    def audit_is_clean(result):
        if result.get("pass") is not True:
            return False
        for key in ("unsupported_claims", "overstatements", "reader_value_gaps", "style_issues"):
            if result.get(key):
                return False
        if result.get("title_issue") or result.get("excerpt_issue"):
            return False
        source_reviews = result.get("source_quality", [])
        if not source_reviews:
            return False
        strong_source_urls = set()
        reviewed_urls = set()
        for review in source_reviews:
            if not isinstance(review, dict) or review.get("url") not in allowed_source_urls:
                return False
            reviewed_urls.add(review["url"])
            if review.get("classification") in ("primary", "official", "specialist_research", "expert_secondary"):
                strong_source_urls.add(review["url"])
            elif review.get("classification") != "weak":
                return False
        if reviewed_urls != allowed_source_urls or not strong_source_urls:
            return False
        claims = result.get("claim_evidence", [])
        if not claims:
            return False
        covered_sentences = set()
        for claim in claims:
            if not isinstance(claim, dict):
                return False
            exact_sentence = comparable_text(str(claim.get("exact_sentence", "")))
            classification = claim.get("classification")
            urls = claim.get("source_urls", [])
            evidence = claim.get("evidence", [])
            if not exact_sentence or exact_sentence not in expected_audit_sentences:
                return False
            if exact_sentence in covered_sentences:
                return False
            covered_sentences.add(exact_sentence)
            if classification == "unsupported":
                return False
            if classification == "fact":
                if not isinstance(urls, list) or not urls or not any(url in strong_source_urls for url in urls):
                    return False
                if not isinstance(evidence, list) or not evidence:
                    return False
                valid_evidence = False
                for item in evidence:
                    if not isinstance(item, dict):
                        return False
                    source_url = item.get("source_url")
                    excerpt = comparable_text(str(item.get("exact_excerpt", "")))
                    source = next((s for s in verified if s["url"] == source_url), None)
                    if source and len(re.findall(r"\b[\w’'-]+\b", excerpt)) >= 8 and excerpt in comparable_text(source["text"]):
                        valid_evidence = True
                if not valid_evidence:
                    return False
                # Numerical or market-size claims need primary/official/research evidence,
                # not a secondary marketing article repeating an unsourced statistic.
                numeric_claim = bool(re.search(r"\b\d+(?:[,.]\d+)?\s?%|\b\d{4}\b|\b(?:million|billion|trillion)\b", exact_sentence, re.I))
                if numeric_claim and not any(
                    url in strong_source_urls and next((r.get("classification") for r in source_reviews if r.get("url") == url), "") in ("primary", "official", "specialist_research")
                    for url in urls
                ):
                    return False
            elif classification in ("analysis", "guidance"):
                if urls and not all(url in allowed_source_urls for url in urls):
                    return False
            else:
                return False
        # Every substantive article sentence must be accounted for exactly once.
        if covered_sentences != expected_audit_sentences:
            return False
        return True

    audit = run_editorial_audit(body, article.get("title", ""), article.get("excerpt", ""))
    if not audit_is_clean(audit):
        repair_prompt = f"""
Act as a careful senior editor. Improve this SaaS pricing article using ONLY the fetched source text.
Resolve every listed unsupported claim and overstatement by either correcting it to what a source
actually establishes or removing it. For each item in unsupported_claims, remove the exact sentence
from the article unless you can replace it with a sentence directly supported by an exact passage
in the fetched sources. Do not keep a statistic merely because it sounds plausible. Do not invent
replacement facts, prices, quotes, dates, features, statistics, customer experiences, or sources.
If a numerical claim has no exact supporting source passage, delete the entire numerical sentence. Preserve exact verified price-bearing sentences and
exact verified quotations word-for-word, unchanged. If they cannot remain unchanged, remove them.
Address the reader-value gaps by adding concrete, source-supported implications, useful trade-offs,
limitations, and practical buyer/operator questions or next steps. Make the article more useful,
not longer for its own sake. Use plain English, descriptive H2 headings, short paragraphs,
a measured title, and a concise accurate excerpt. No generic filler or exaggerated claims.
Keep at least 300 words. Keep the same topic and source URLs.
Return ONLY JSON with keys title, excerpt, html.
EDITORIAL FINDINGS:
{json.dumps(audit, ensure_ascii=False)}
CURRENT TITLE:
{article.get("title", "")}
CURRENT EXCERPT:
{article.get("excerpt", "")}
CURRENT ARTICLE:
{body}
FETCHED SOURCES:
{json.dumps([{"url":s["url"],"title":s["title"],"text":s["text"][:9000]} for s in verified], ensure_ascii=False)}
"""
        repaired, _ = gemini(repair_prompt)
        repaired_body = clean_html(repaired.get("html", ""))
        # Do not rely on the language model to obey removal instructions. Deterministically
        # remove each exact sentence the first audit marked unsupported before re-auditing.
        unsupported_sentences = [
            comparable_text(str(item.get("exact_sentence", "")))
            for item in audit.get("claim_evidence", [])
            if isinstance(item, dict) and item.get("classification") == "unsupported"
        ]
        safe_original_body = body
        for unsupported_sentence in unsupported_sentences:
            if unsupported_sentence:
                # The audit's exact_sentence is the article text, unlike the
                # explanatory unsupported_claims note. Remove only that exact text.
                repaired_body = repaired_body.replace(unsupported_sentence, "")
                safe_original_body = safe_original_body.replace(unsupported_sentence, "")
        # A full rewrite can collapse a complete draft into a short summary.
        # Prefer the original draft with only explicitly unsupported sentences
        # removed when that preserves the 300-word minimum; it is re-audited below.
        if word_count(repaired_body) < MIN_WORDS and word_count(safe_original_body) >= MIN_WORDS:
            repaired_body = safe_original_body
        repaired_title = str(repaired.get("title", article.get("title", ""))).strip()
        repaired_excerpt = str(repaired.get("excerpt", article.get("excerpt", ""))).strip()
        if not repaired_body or word_count(repaired_body) < MIN_WORDS:
            # A repair model may return a shortened draft even when the original article
            # already met the minimum. Give it two focused chances to restore useful depth
            # before failing; never pad with unsupported facts or lower the word minimum.
            short_body = repaired_body or body
            for completion_attempt in range(2):
                completion_prompt = f"""
Complete and improve this SaaS pricing article so it contains at least 300 words
(aim for 400–550). The current draft is incomplete or too short. Keep the same topic,
title direction, and factual scope. Restore useful explanation of the reader's decision,
trade-offs, limitations, and practical checks using only the fetched sources or clearly
identified neutral analysis. Do not add unsupported facts, statistics, prices, dates,
features, customer outcomes, or quotations. Preserve exact verified price-bearing sentences
and direct quotations unchanged, or omit them. Use at least three descriptive H2 headings,
short paragraphs, and a practical list of 3–5 checks/actions. Do not pad or repeat.
Return ONLY JSON with one key: html.
CURRENT DRAFT:
{short_body}
FETCHED SOURCES:
{json.dumps([{"url":s["url"],"text":s["text"][:9000]} for s in verified], ensure_ascii=False)}
"""
                completed, _ = gemini(completion_prompt)
                candidate_body = clean_html(completed.get("html", ""))
                if candidate_body and word_count(candidate_body) >= MIN_WORDS:
                    repaired_body = candidate_body
                    break
                if candidate_body:
                    short_body = candidate_body
        if not repaired_body or word_count(repaired_body) < MIN_WORDS:
            raise RuntimeError(
                f"Editorial repair returned {word_count(repaired_body)} words after two completion attempts; "
                f"minimum is {MIN_WORDS}"
            )
        if not repaired_title or not repaired_excerpt:
            raise RuntimeError("Editorial repair returned a missing title or excerpt")
        body = re.sub(r"(?i)\b([a-z][a-z’'-]*)\s+\1\b", r"\1", repaired_body)
        article["title"] = repaired_title
        article["excerpt"] = repaired_excerpt
        plain_body = comparable_text(body)
        # Recheck every price and quotation after the editor has changed the article.
        for sentence in re.split(r"(?<=[.!?])\s+", plain_body):
            if price_pattern.search(sentence) and not source_contains_exact(sentence, verified):
                raise RuntimeError("Editorial repair introduced or changed an unverified price sentence")
        for quote in extract_quoted_passages(body):
            if not source_contains_exact(quote, verified):
                raise RuntimeError("Editorial repair introduced or changed an unverified quotation")
        allowed_after_repair = [
            sentence for sentence in re.split(r"(?<=[.!?])\s+", plain_body)
            if price_pattern.search(sentence) and source_contains_exact(sentence, verified)
        ] + extract_quoted_passages(body)
        # If repair reintroduced overlap, use targeted rewrites and keep the best valid result.
        best_body, best_allowed = body, allowed_after_repair
        best_overlap, _ = verbatim_overlap(best_body, verified, best_allowed)
        for post_repair_rewrite_attempt in range(5):
            if best_overlap <= 0.20:
                break
            examples = verbatim_overlap_examples(best_body, verified, best_allowed, limit=10)
            originality_prompt = f"""
Rewrite this article independently to reduce exact 10-word source overlap.
Current measured overlap: {best_overlap:.1%}; maximum allowed: 20%.
The listed phrases are actual source matches. Rebuild the matching passages with different
structure, order, and wording, not synonym substitutions. Preserve accurate meaning, reader
value, headings, and at least 300 words. Do not invent facts, prices, dates, features, statistics,
or quotations. Preserve every verified price-bearing sentence and direct quotation EXACTLY
unchanged; omit any that cannot be preserved. Do not copy source wording elsewhere.
Return ONLY JSON with one key: html.
MATCHING PHRASES:
{json.dumps(examples, ensure_ascii=False)}
ARTICLE:
{best_body}
FETCHED SOURCES FOR FACTUAL CHECKING ONLY:
{json.dumps([{"url": item["url"], "text": item["text"][:7000]} for item in verified], ensure_ascii=False)}
"""
            rewritten, _ = gemini(originality_prompt)
            candidate = clean_html(rewritten.get("html", ""))
            if not candidate or word_count(candidate) < MIN_WORDS:
                continue
            candidate_plain = comparable_text(candidate)
            candidate_prices = [x for x in re.split(r"(?<=[.!?])\s+", candidate_plain) if price_pattern.search(x)]
            if any(not source_contains_exact(x, verified) for x in candidate_prices):
                continue
            candidate_quotes = extract_quoted_passages(candidate)
            if any(not source_contains_exact(q, verified) for q in candidate_quotes):
                continue
            candidate_allowed = candidate_prices + candidate_quotes
            candidate_overlap, _ = verbatim_overlap(candidate, verified, candidate_allowed)
            if candidate_overlap < best_overlap:
                best_body, best_allowed, best_overlap = candidate, candidate_allowed, candidate_overlap
        body, allowed_after_repair = best_body, best_allowed
        plain_body = comparable_text(body)
        check_verbatim_overlap(body, verified, allowed_after_repair)
        # The editor may legitimately change sentence wording or structure.
        # Rebuild the required sentence inventory from the final repaired body.
        expected_audit_sentences = set(article_audit_sentences(body))
        audit = run_editorial_audit(body, article["title"], article["excerpt"])
        # If the editorial reviewer passes but deterministic evidence checks reject its
        # evidence map, request one targeted evidence-map correction. Do not rewrite or
        # weaken the article, source standards, or sentence inventory.
        if audit.get("pass") is True and not any(audit.get(key) for key in (
            "unsupported_claims", "overstatements", "reader_value_gaps", "style_issues"
        )) and not audit.get("title_issue") and not audit.get("excerpt_issue"):
            evidence_issues = audit_validation_issues(audit)
            if evidence_issues:
                evidence_repair_prompt = f"""
Correct ONLY this evidence-review JSON. The article itself must remain unchanged.
The deterministic validator rejected the current evidence map for the exact reasons below.
For every claim, copy the complete article sentence exactly and use only URLs copied exactly
from the supplied fetched-source list. For each factual claim, provide at least one contiguous,
word-for-word excerpt of 8 or more words that is actually present in that source's fetched text
and directly supports the complete claim. Do not invent or paraphrase excerpts. If no supplied
source directly supports a factual claim, classify it as unsupported and list the reason in
unsupported_claims. Keep analysis/guidance only when it is genuinely interpretation or advice,
not a factual assertion. Provide exactly one source_quality record for every supplied fetched
source URL, with no duplicates, and use only the allowed classifications. Numerical claims
require primary, official, or specialist_research support. Do not change article text or relax
any rule. Return the complete audit JSON using the exact schema in the previous audit.
VALIDATOR REJECTIONS:
{json.dumps(evidence_issues, ensure_ascii=False)}
CURRENT AUDIT JSON:
{json.dumps(audit, ensure_ascii=False)}
EXACT ARTICLE SENTENCE INVENTORY:
{json.dumps(article_audit_sentences(body), ensure_ascii=False)}
FETCHED SOURCES (URL and text are authoritative):
{json.dumps([{"url": source["url"], "title": source["title"], "text": source["text"][:18000]} for source in verified], ensure_ascii=False)}
"""
                corrected_audit, _ = gemini(evidence_repair_prompt)
                if isinstance(corrected_audit, dict):
                    audit = corrected_audit
        if not audit_is_clean(audit):
            claims = audit.get("claim_evidence", []) if isinstance(audit, dict) else []
            covered = {
                comparable_text(str(item.get("exact_sentence", "")))
                for item in claims if isinstance(item, dict)
            }
            expected = expected_audit_sentences
            quality = audit.get("source_quality", []) if isinstance(audit, dict) else []
            diagnostics = {
                "expected_sentence_count": len(expected),
                "claim_record_count": len(claims),
                "missing_sentences": sorted(expected - covered)[:12],
                "extra_sentences": sorted(covered - expected)[:12],
                "source_quality_count": len(quality),
                "source_quality_classifications": {
                    label: sum(1 for item in quality if isinstance(item, dict) and item.get("classification") == label)
                    for label in ("primary", "official", "specialist_research", "expert_secondary", "weak")
                },
                "fetched_source_count": len(allowed_source_urls),
            }
            print("Editorial/evidence review findings after repair: " + json.dumps({"audit": audit, "validator_diagnostics": diagnostics}, ensure_ascii=False)[:16000])
            problems = []
            for key in ("unsupported_claims", "overstatements", "reader_value_gaps", "style_issues"):
                problems.extend(str(item) for item in audit.get(key, [])[:3])
            if audit.get("title_issue"):
                problems.append("Title: " + str(audit["title_issue"]))
            if audit.get("excerpt_issue"):
                problems.append("Excerpt: " + str(audit["excerpt_issue"]))
            if diagnostics["missing_sentences"] or diagnostics["extra_sentences"]:
                problems.append(
                    f"Sentence evidence coverage mismatch: {len(diagnostics['missing_sentences'])} missing and {len(diagnostics['extra_sentences'])} extra records"
                )
            if diagnostics["source_quality_count"] != diagnostics["fetched_source_count"]:
                problems.append("Source-quality review did not cover every fetched source")
            validator_issues = audit_validation_issues(audit)
            if validator_issues:
                problems.extend(validator_issues[:12])
            if not problems:
                problems.append("Evidence validator rejected source classifications or sentence-level evidence despite a clean editorial summary")
            raise RuntimeError("Editorial/evidence review failed after one repair: " + "; ".join(problems[:12]))

    # Final deterministic checks for reader-facing metadata and article structure.
    if len(article.get("excerpt", "").strip()) < 40 or len(article.get("excerpt", "").strip()) > 220:
        raise RuntimeError("Article excerpt must be a clear, accurate 40–220 character summary")
    h2_count = len(re.findall(r"(?i)<h2\b", body))
    if h2_count < 3:
        raise RuntimeError("Article needs at least three descriptive H2 sections for reader navigation")
    paragraphs = re.findall(r"(?is)<p\b[^>]*>(.*?)</p>", body)
    if len(paragraphs) < 3:
        raise RuntimeError("Article needs at least three readable paragraphs")
    if max(word_count(p) for p in paragraphs) > 140:
        raise RuntimeError("A paragraph is too long; break it into shorter, easier-to-scan paragraphs")
    list_items = re.findall(r"(?is)<li\b[^>]*>(.*?)</li>", body)
    if len(list_items) < 3:
        raise RuntimeError("Article needs a practical list with at least three specific reader checks or actions")
    article["quality_review"] = audit
    refs = "<h2>Sources</h2><ul>" + "".join(
        f'<li><a href="{html.escape(s["url"], quote=True)}" target="_blank" rel="noopener noreferrer">{html.escape(s["title"])}</a></li>'
        for s in verified[:8]
    ) + "</ul>"
    article["html"] = body + "\n" + refs
    article["slug"] = re.sub(r"[^a-z0-9-]+", "-", (article.get("slug") or article.get("title", "")).lower()).strip("-")[:90]
    if not article.get("title") or not article["slug"]:
        raise RuntimeError("Article title or slug is missing")
    if article["title"].strip().casefold() in {t.strip().casefold() for t in previous_titles}:
        raise RuntimeError("Duplicate article title")
    return article


def post_to_wordpress(article, publish_at):
    status = "future" if publish_at else "draft"
    payload = {
        "title": article["title"],
        "slug": article["slug"],
        "content": article["html"],
        "excerpt": article.get("excerpt", ""),
        "status": status,
    }
    if publish_at:
        # WordPress date_gmt avoids interpreting UTC as the site's local timezone.
        payload["date_gmt"] = publish_at.astimezone(dt.timezone.utc).isoformat(timespec="seconds")
    result = request_json(SITE + "/wp-json/wp/v2/posts", payload, wp_auth(), timeout=60)
    print(f"WordPress {status}: {result.get('link', result.get('id'))}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--schedule", action="store_true", help="Create future posts spaced by interval")
    parser.add_argument("--interval-hours", type=int, default=6)
    parser.add_argument("--auth-check-only", action="store_true", help="Verify WordPress credentials without generating or posting an article")
    parser.add_argument("--writing-only", action="store_true", help="Generate and verify one article without contacting WordPress")
    args = parser.parse_args()
    if not 1 <= args.count <= 25:
        raise SystemExit("--count must be between 1 and 25 per batch")
    if not 4 <= args.interval_hours <= 6:
        raise SystemExit("--interval-hours must be 4, 5, or 6")
    if args.schedule and os.getenv("ENABLE_SCHEDULING", "false").lower() != "true":
        raise SystemExit("Scheduling is disabled. Set ENABLE_SCHEDULING=true only after review.")
    if args.writing_only:
        if not os.getenv("GEMINI_API_KEY"):
            raise SystemExit("Missing existing GEMINI_API_KEY secret")
        article = build_article([])
        os.makedirs("article-test", exist_ok=True)
        with open("article-test/article.html", "w", encoding="utf-8") as handle:
            handle.write(article["html"])
        with open("article-test/article.json", "w", encoding="utf-8") as handle:
            json.dump(article, handle, ensure_ascii=False, indent=2)
        print(f"Writing-only test passed: {word_count(article['html'])} words; {len(article.get('sources', []))} verified sources.")
        print("Saved article-test/article.html and article-test/article.json. WordPress was not contacted.")
        return
    if not os.getenv("WP_USER") or not os.getenv("WP_APP_PASSWORD"):
        raise SystemExit("Missing existing WordPress username or application-password secret")
    if args.auth_check_only:
        existing_posts()
        print("WordPress authentication successful. No article was generated or posted.")
        return
    if not os.getenv("GEMINI_API_KEY"):
        raise SystemExit("Missing existing GEMINI_API_KEY secret")
    titles, latest_future = existing_posts()
    now = dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=15)
    if args.schedule and latest_future:
        now = max(now, latest_future + dt.timedelta(hours=args.interval_hours))
    made = 0
    for index in range(args.count):
        try:
            article = build_article(titles)
            when = now + dt.timedelta(hours=index * args.interval_hours) if args.schedule else None
            post_to_wordpress(article, when)
            titles.append(article["title"])
            made += 1
            print(f"Completed {made}/{args.count}: {article['title']}")
        except Exception as exc:
            print(f"SKIPPED article {index + 1}/{args.count}: {exc}")
            continue
        time.sleep(2)
    print(f"Finished. Created {made}; skipped {args.count - made}.")
    if made == 0:
        raise SystemExit("No articles were created")


if __name__ == "__main__":
    main()
