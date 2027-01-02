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
EDITORIAL_MIN_WORDS = 800
MAX_WORDS = 3500

NO_QUOTES_POLICY = "Do not write or retain direct quotations, quoted source wording, quotation-marked phrases, or HTML blockquotes. Express all source information in original natural prose supported by fetched evidence. Apply this to every article version and all reader-facing metadata."

PRICE_INCLUSIONS_POLICY = "Whenever any product price is stated, explain in the same paragraph exactly what product and plan the customer receives at that price and what the price includes (such as included features, usage allowance, seats, limits, support, or entitlements). Every included item and product description must be supported by fetched source evidence for that exact product and plan. Never infer, invent, or stitch inclusions across sources or plans. If the included offering cannot be verified, remove the price claim or reject the article. Apply this rule to ideas, research, drafting, expansions, repairs, audits, validation, and final output."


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


def parse_model_json(raw_text):
    """Parse one complete JSON object/array, allowing harmless surrounding prose."""
    text = str(raw_text or "").strip()
    starts = [index for index in (text.find("{"), text.find("[")) if index >= 0]
    if not starts:
        raise RuntimeError(f"Gemini did not return a JSON object or array: {text[:500]}")
    start = min(starts)
    try:
        parsed, end = json.JSONDecoder().raw_decode(text[start:])
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Gemini returned malformed or truncated JSON: {text[:500]}") from exc
    if not isinstance(parsed, (dict, list)):
        raise RuntimeError("Gemini JSON response must be an object or array")
    trailing = text[start + end:].strip()
    if trailing.startswith(("{", "[")):
        raise RuntimeError("Gemini returned more than one JSON value")
    return parsed


def record_gemini_usage(result):
    """Record provider-reported token counts without logging prompts or responses."""
    usage = result.get("usageMetadata") or {}
    record = {
        "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
        "model": MODEL,
        "prompt_tokens": usage.get("promptTokenCount"),
        "candidate_tokens": usage.get("candidatesTokenCount"),
        "total_tokens": usage.get("totalTokenCount"),
        "usage_metadata_available": bool(usage),
    }
    path = os.getenv("GEMINI_USAGE_LOG", "run-state/gemini-usage.jsonl")
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, separators=(",", ":")) + "\n")
    except OSError as exc:
        # Telemetry must never interrupt article generation.
        print(f"WARNING: Could not record Gemini token usage: {exc}")


def gemini(prompt, search=False):
    key = os.environ["GEMINI_API_KEY"]
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.35, "maxOutputTokens": 8192, "responseMimeType": "application/json"},
    }
    if search:
        body["tools"] = [{"google_search": {}}]
    endpoint = f"{API_ROOT}{MODEL}:generateContent?key={urllib.parse.quote(key)}"
    for attempt in range(2):
        result = request_json(
            endpoint, body, {"Content-Type": "application/json"}, timeout=180,
        )
        record_gemini_usage(result)
        candidates = result.get("candidates", [])
        if not candidates:
            raise RuntimeError("Gemini returned no candidate")
        candidate = candidates[0]
        if candidate.get("finishReason") == "MAX_TOKENS":
            raise RuntimeError("Gemini response was truncated because it reached the output-token limit")
        parts = candidate.get("content", {}).get("parts", [])
        response_text = "".join(p.get("text", "") for p in parts)
        try:
            parsed = parse_model_json(response_text)
            break
        except RuntimeError as exc:
            recoverable_json_error = (
                "malformed or truncated JSON" in str(exc)
                or "did not return a JSON object or array" in str(exc)
            )
            if attempt == 0 and recoverable_json_error:
                print("Gemini returned invalid JSON; retrying the same request once.")
                continue
            raise
    chunks = candidate.get("groundingMetadata", {}).get("groundingChunks", [])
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
                return "", url, "", ""
            final_url = response.geturl()
            raw = response.read(1_500_000).decode("utf-8", "replace")
    except Exception:
        return "", url, "", ""
    title_match = re.search(r"(?is)<title\b[^>]*>(.*?)</title>", raw)
    page_title = html.unescape(re.sub(r"(?s)<[^>]+>", "", title_match.group(1))).strip() if title_match else ""
    image_match = re.search(
        r'''(?is)<meta\b[^>]*(?:property|name)=["'](?:og:image|twitter:image)["'][^>]*content=["']([^"']+)["']''',
        raw,
    )
    if not image_match:
        image_match = re.search(
            r'''(?is)<meta\b[^>]*content=["']([^"']+)["'][^>]*(?:property|name)=["'](?:og:image|twitter:image)["']''',
            raw,
        )
    image_url = urllib.parse.urljoin(final_url, html.unescape(image_match.group(1)).strip()) if image_match else ""
    raw = re.sub(r"(?is)<(script|style|noscript|svg).*?>.*?</\1>", " ", raw)
    raw = re.sub(r"(?s)<[^>]+>", " ", raw)
    return re.sub(r"\s+", " ", html.unescape(raw))[:18000], final_url, page_title, image_url


def download_article_image(url):
    if not url.startswith(("https://", "http://")):
        return None
    req = urllib.request.Request(url, headers={"User-Agent": "SaaSPricingLabResearchBot/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            content_type = response.headers.get("Content-Type", "").split(";")[0].lower()
            if content_type not in ("image/jpeg", "image/png", "image/webp"):
                return None
            data = response.read(8_000_001)
            if not data or len(data) > 8_000_000:
                return None
            extension = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}[content_type]
            return data, content_type, extension
    except Exception:
        return None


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


DUPLICATE_INDEX_VERSION = 1
DUPLICATE_INDEX_MAX_AGE_SECONDS = 24 * 60 * 60
DUPLICATE_INDEX_OVERLAP_SECONDS = 60


def duplicate_index_path():
    return os.getenv("WP_DUPLICATE_INDEX_PATH", "duplicate-index/wordpress-posts.json")


def _parse_index_timestamp(value):
    try:
        parsed = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc)
    except (TypeError, ValueError):
        return None


def _load_duplicate_index(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        synced_at = _parse_index_timestamp(data.get("synced_at"))
        records = data.get("records")
        if data.get("version") != DUPLICATE_INDEX_VERSION or not synced_at or not isinstance(records, list):
            return None
        if any(not isinstance(item, dict) or not item.get("id") for item in records):
            return None
        return {"synced_at": synced_at, "records": records}
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def _save_duplicate_index(path, records, synced_at):
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    temporary_path = path + ".tmp"
    payload = {
        "version": DUPLICATE_INDEX_VERSION,
        "synced_at": synced_at.astimezone(dt.timezone.utc).isoformat(timespec="seconds"),
        "records": sorted(records.values(), key=lambda item: int(item["id"])),
    }
    with open(temporary_path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
    os.replace(temporary_path, path)


def _inventory_record(row, default_status):
    title = html.unescape(re.sub("<[^>]+>", "", row.get("title", {}).get("rendered", ""))).strip()
    excerpt = html.unescape(re.sub("<[^>]+>", " ", row.get("excerpt", {}).get("rendered", "")))
    content = row.get("content", {}).get("rendered", "")
    headings = [
        html.unescape(re.sub("<[^>]+>", "", heading)).strip()
        for heading in re.findall(r"(?is)<h[2-3]\b[^>]*>(.*?)</h[2-3]>", content)
    ]
    return {
        "id": row.get("id"),
        "title": title,
        "slug": row.get("slug", ""),
        "excerpt": re.sub(r"\s+", " ", excerpt).strip()[:500],
        "angles": headings[:8],
        "status": row.get("status", default_status),
        "date_gmt": row.get("date_gmt", ""),
        "modified_gmt": row.get("modified_gmt", ""),
    }


def existing_posts(force_full=False):
    auth = wp_auth()
    # A complete duplicate check requires visibility into every draft and
    # scheduled post, not only posts owned by the automation account.
    me = request_json(SITE + "/wp-json/wp/v2/users/me?context=edit", headers=auth, timeout=45)
    if not me.get("id"):
        raise RuntimeError("WordPress did not return the authenticated user's ID")
    capabilities = me.get("capabilities") or {}
    if capabilities.get("edit_others_posts") is not True:
        raise RuntimeError(
            "Complete duplicate protection requires WordPress edit_others_posts access "
            "so all published posts, drafts, and scheduled posts can be checked. "
            "No article will be created."
        )

    index_path = duplicate_index_path()
    cached = None if force_full else _load_duplicate_index(index_path)
    now = dt.datetime.now(dt.timezone.utc)
    cache_is_fresh = bool(
        cached and 0 <= (now - cached["synced_at"]).total_seconds() < DUPLICATE_INDEX_MAX_AGE_SECONDS
    )
    full_rebuild = not cache_is_fresh
    records = {} if full_rebuild else {str(item["id"]): item for item in cached["records"]}
    modified_after = None
    if not full_rebuild:
        overlap = cached["synced_at"] - dt.timedelta(seconds=DUPLICATE_INDEX_OVERLAP_SECONDS)
        modified_after = overlap.isoformat(timespec="seconds")

    for status in ("publish", "draft", "future"):
        page = 1
        seen_page_signatures = set()
        while True:
            url = SITE + f"/wp-json/wp/v2/posts?per_page=100&page={page}&status={status}&context=edit&_fields=id,slug,title,excerpt,content,date_gmt,modified_gmt,status"
            if modified_after:
                url += "&modified_after=" + urllib.parse.quote(modified_after, safe="")
            try:
                rows = request_json(url, headers=auth, timeout=45)
            except RuntimeError as exc:
                if page > 1 and ("rest_post_invalid_page_number" in str(exc) or "invalid page number" in str(exc).lower()):
                    break
                raise
            if not rows:
                break
            # A server/proxy that ignores the page parameter can repeat a full
            # page forever. Treat that as an incomplete inventory and fail closed.
            page_signature = tuple(str(row.get("id", "")) for row in rows)
            if page_signature in seen_page_signatures:
                raise RuntimeError(
                    f"WordPress repeated inventory page {page} for status {status}; "
                    "complete duplicate protection cannot be verified. No article will be created."
                )
            seen_page_signatures.add(page_signature)
            for row in rows:
                record = _inventory_record(row, status)
                if record.get("id"):
                    records[str(record["id"])] = record
            if len(rows) < 100:
                break
            page += 1

    synced_at = dt.datetime.now(dt.timezone.utc)
    try:
        _save_duplicate_index(index_path, records, synced_at)
    except OSError as exc:
        # The in-memory WordPress inventory remains complete for this run. A
        # failed cache write only means the next run must rebuild from WordPress.
        print(f"WARNING: Could not persist duplicate index; next run will rebuild it: {exc}")

    history = list(records.values())
    titles = [item.get("title", "") for item in history]
    future_dates = []
    for item in history:
        if item.get("status") == "future" and item.get("date_gmt"):
            try:
                future_dates.append(dt.datetime.fromisoformat(item["date_gmt"].replace("Z", "+00:00")))
            except ValueError:
                pass
    return titles, max(future_dates, default=None), history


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


def practical_reader_action_count(value):
    """Count concrete buyer/operator checks, not generic advice or repeated filler."""
    blocks = re.findall(r"(?is)<(?:li|p)\b[^>]*>(.*?)</(?:li|p)>", value or "")
    if not blocks:
        blocks = [value or ""]
    generic = re.compile(
        r"\b(do your research|consider your needs|compare your options|choose the best|"
        r"make an informed decision|evaluate your options|find the right solution)\b", re.I
    )
    action = re.compile(
        r"\b(check|verify|confirm|calculate|compare|inspect|identify|review|test|measure|"
        r"ask|request|map|estimate|audit|document|model|track|validate|look for)\b", re.I
    )
    specific = re.compile(
        r"\b(price|pricing|plan|seat|user|usage|limit|overage|renewal|contract|billing|"
        r"feature|integration|support|export|security|permission|workflow|budget|cost|"
        r"margin|customer|volume|allowance|term|discount|fee|data|capacity)\w*\b", re.I
    )
    accepted = set()
    for block in blocks:
        text = comparable_text(block)
        normalized = re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip()
        if len(normalized.split()) < 7 or generic.search(text):
            continue
        if action.search(text) and specific.search(text):
            accepted.add(normalized)
    return len(accepted)


def practical_check_section(value):
    """Return the dedicated reader-check section, ending at the next H2."""
    match = re.search(r"(?is)<h2\b[^>]*>\s*(?:what to check before you decide|questions to ask)\s*</h2>(.*?)(?=<h2\b|$)", value or "")
    return match.group(1) if match else ""

def practical_check_section_action_count(value):
    return practical_reader_action_count(practical_check_section(value))

def validate_practical_reader_actions(value):
    section = practical_check_section(value)
    if not section:
        raise ValueError("Article must include a dedicated What to Check Before You Decide or Questions to Ask section")
    count = practical_reader_action_count(section)
    if not 4 <= count <= 5:
        raise ValueError(f"Dedicated practical section must contain 4–5 specific, non-generic checks; found {count}")
    return count


def merge_practical_checklist(article_html, checklist_fragment):
    """Replace an incomplete dedicated checklist with one validated four-item list.

    Keep the article's other paragraphs and sections unchanged. This avoids
    appending a second checklist heading that the validator would not inspect.
    """
    items = re.findall(r"(?is)<li\b[^>]*>(.*?)</li>", checklist_fragment or "")
    if len(items) != 4:
        return None
    list_html = "<ul>" + "".join(f"<li>{item.strip()}</li>" for item in items) + "</ul>"
    if practical_reader_action_count(list_html) != 4:
        return None

    section_pattern = re.compile(
        r"(?is)<h2\b[^>]*>\s*(?:what to check before you decide|questions to ask)\s*</h2>(.*?)(?=<h2\b|$)"
    )
    replacement_count = 0

    def replace_section(match):
        nonlocal replacement_count
        replacement_count += 1
        if replacement_count > 1:
            return ""
        preserved = re.sub(r"(?is)<(?:ul|ol)\b[^>]*>.*?</(?:ul|ol)>", "", match.group(1)).strip()
        heading = "<h2>What to Check Before You Decide</h2>"
        return heading + (("\n" + preserved) if preserved else "") + "\n" + list_html

    updated = section_pattern.sub(replace_section, article_html or "")
    if replacement_count == 0:
        updated = (article_html or "").rstrip() + "\n<h2>What to Check Before You Decide</h2>\n" + list_html
    try:
        validate_practical_reader_actions(updated)
    except ValueError:
        return None
    return updated


def remove_price_bearing_blocks(value):
    """Remove complete HTML blocks containing currency prices that failed structured verification."""
    price_pattern = re.compile(r"(?:\$|€|£|¥|\bUSD\s?)\s?\d[\d,]*(?:\.\d+)?", re.I)
    block_pattern = re.compile(r"(?is)<(p|li|td|th)\b[^>]*>.*?</\1>")
    removed = 0

    def strip_block(match):
        nonlocal removed
        if price_pattern.search(comparable_text(match.group(0))):
            removed += 1
            return ""
        return match.group(0)

    cleaned = block_pattern.sub(strip_block, value or "")
    if price_pattern.search(comparable_text(cleaned)):
        raise RuntimeError("Unverified currency price remains outside removable HTML blocks")
    return cleaned, removed


def cosine_topic_similarity(left, right):
    """Cosine similarity over normalized terms; deterministic and dependency-free."""
    from collections import Counter
    a = Counter(re.findall(r"[a-z0-9]+", str(left or "").casefold()))
    b = Counter(re.findall(r"[a-z0-9]+", str(right or "").casefold()))
    if not a or not b: return 0.0
    dot = sum(a[k] * b[k] for k in (set(a) & set(b)))
    na = sum(v*v for v in a.values()) ** 0.5
    nb = sum(v*v for v in b.values()) ** 0.5
    return dot / (na * nb) if na and nb else 0.0

def topic_concept_text(item):
    """Build a comparable concept from planning fields and article structure."""
    angles = item.get("angles", []) if isinstance(item.get("angles", []), list) else []
    outline = item.get("outline", []) if isinstance(item.get("outline", []), list) else []
    return " ".join(str(value or "") for value in (
        item.get("topic", ""), item.get("title", ""), item.get("reader_problem", ""),
        item.get("angle", ""), item.get("excerpt", ""), *angles, *outline,
    ))


def early_topic_similarity_reason(plan, history):
    candidate = topic_concept_text(plan)
    candidate_tokens = topic_tokens(candidate)
    for old in history or []:
        old_text = topic_concept_text(old)
        shared = len(candidate_tokens & topic_tokens(old_text))
        score = cosine_topic_similarity(candidate, old_text)
        if score >= 0.55 and shared >= 4:
            return f"early cosine topic similarity {score:.2f} with existing article: {old.get('title', '')}"
    return None

def topic_tokens(value):
    """Return meaningful normalized words for conservative topic comparison."""
    stop = {
        "about", "after", "again", "also", "and", "are", "can", "could", "for",
        "from", "how", "into", "its", "more", "most", "not", "of", "on", "or",
        "our", "over", "should", "that", "the", "their", "them", "then", "these",
        "this", "those", "through", "under", "using", "what", "when", "where",
        "which", "while", "with", "within", "would", "your",
    }
    words = re.findall(r"[a-z0-9]+", str(value or "").lower())
    normalized = set()
    for word in words:
        if len(word) > 5 and word.endswith("ing"):
            word = word[:-3]
            if len(word) > 3 and word[-1] == word[-2]:
                word = word[:-1]
        elif len(word) > 5 and word.endswith("ed"):
            word = word[:-2]
        elif len(word) > 4 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        if len(word) > 2 and word not in stop:
            normalized.add(word)
    return normalized


def normalized_article_name(value):
    """Normalize title/name identity without depending on punctuation or casing."""
    return " ".join(re.findall(r"[a-z0-9]+", html.unescape(str(value or "")).casefold()))


def duplicate_topic_reason(article, history):
    """Reject reused names/slugs and strongly overlapping article topics or angles."""
    candidate_title = str(article.get("title", "")).strip()
    candidate_name = normalized_article_name(candidate_title)
    candidate_slug = str(article.get("slug", "")).strip().lower()
    candidate_angles = re.findall(
        r"(?is)<h[2-3]\b[^>]*>(.*?)</h[2-3]>",
        article.get("html", ""),
    )
    candidate_text = topic_concept_text({
        **article,
        "angles": [html.unescape(re.sub(r"<[^>]+>", " ", heading)) for heading in candidate_angles],
    })
    candidate_tokens = topic_tokens(candidate_text)
    title_tokens = topic_tokens(candidate_title)
    for old in history or []:
        old_title = str(old.get("title", "")).strip()
        old_slug = str(old.get("slug", "")).strip().lower()
        if candidate_slug and old_slug and candidate_slug == old_slug:
            return f"duplicate slug: {old_slug}"
        if candidate_name and old_title and candidate_name == normalized_article_name(old_title):
            return f"duplicate article name/title: {old_title}"
        old_title_tokens = topic_tokens(old_title)
        if len(title_tokens) >= 4 and len(old_title_tokens) >= 4:
            title_overlap = len(title_tokens & old_title_tokens) / max(1, len(title_tokens | old_title_tokens))
            if title_overlap >= 0.30 and len(title_tokens & old_title_tokens) >= 3 and (len(title_tokens & old_title_tokens) / min(len(title_tokens), len(old_title_tokens))) >= 0.50:
                return f"near-duplicate title/topic: {old_title}"
        old_text = topic_concept_text(old)
        old_tokens = topic_tokens(old_text)
        if len(candidate_tokens) >= 8 and len(old_tokens) >= 8:
            overlap = len(candidate_tokens & old_tokens) / max(1, len(candidate_tokens | old_tokens))
            containment = len(candidate_tokens & old_tokens) / max(1, min(len(candidate_tokens), len(old_tokens)))
            if overlap >= 0.35 and containment >= 0.60:
                return f"near-duplicate topic and article angle: {old_title}"
    return None


def source_contains_exact(phrase, sources):
    target = comparable_text(phrase)
    return bool(target) and any(target in comparable_text(source["text"]) for source in sources)

def _price_context_key(claim):
    """Return the exact pricing dimensions that must match before comparing prices."""
    dimensions = ("product", "plan", "billing_period", "seat_type", "pricing_basis")
    values = []
    for field in dimensions:
        value = re.sub(r"\s+", " ", str(claim.get(field, "")).strip().casefold())
        if not value:
            raise ValueError(f"Price claim is missing required context: {field}")
        values.append(value)
    return tuple(values)


def _price_signature(claim):
    """Preserve exact numeric values and range structure; do not convert currencies."""
    kind = str(claim.get("kind", "fixed")).strip().casefold()
    if kind not in ("fixed", "range", "starting"):
        raise ValueError("Price claim kind must be fixed, range, or starting")
    amounts = claim.get("amounts")
    if not isinstance(amounts, (list, tuple)) or not amounts:
        raise ValueError("Price claim must include one or more exact amounts")
    normalized = tuple(re.sub(r"\s+", "", str(value)) for value in amounts)
    if kind == "fixed" and len(normalized) != 1:
        raise ValueError("A fixed price claim must contain exactly one amount")
    if kind == "range" and len(normalized) != 2:
        raise ValueError("A range price claim must contain exactly two amounts")
    if kind == "starting" and len(normalized) != 1:
        raise ValueError("A starting price claim must contain exactly one amount")
    return kind, normalized



def validate_price_claim_evidence(claims, sources):
    """Accept structured claims only when one exact fetched-source passage proves them.

    The passage must be contiguous within one source and contain every pricing
    dimension and exact amount. This deliberately rejects inferred or cross-source
    context. It is a validation primitive, not an automatic claim extractor.
    """
    source_text = {
        str(source.get("url", "")).strip(): comparable_text(source.get("text", ""))
        for source in sources
        if isinstance(source, dict) and str(source.get("url", "")).strip()
    }
    validated = []
    for claim in claims:
        if not isinstance(claim, dict):
            raise ValueError("Each price claim must be a structured object")
        source_url = str(claim.get("source_url", "")).strip()
        if source_url not in source_text:
            raise ValueError("Price claim source URL is not one of the fetched sources")
        evidence = comparable_text(claim.get("evidence_text", ""))
        if not evidence or evidence not in source_text[source_url]:
            raise ValueError("Price claim evidence must be an exact contiguous passage from its source")
        context = _price_context_key(claim)
        signature = _price_signature(claim)
        included_offering = comparable_text(claim.get("included_offering", ""))
        generic_offerings = {
            "access to the product", "access to the platform", "product access",
            "platform access", "use of the product", "access to the software",
            "access to all features", "standard product access",
        }
        evidence_folded = evidence.casefold()
        for field_value in context:
            if field_value not in evidence_folded:
                raise ValueError("Price claim context is not fully present in its evidence passage")
        for amount in signature[1]:
            if amount.casefold() not in evidence_folded:
                raise ValueError("Exact price amount is not present in its evidence passage")
        if len(included_offering.split()) < 3 or included_offering.casefold() in generic_offerings:
            raise ValueError("Price claim must explain the specific product, plan, and included customer entitlements")
        if included_offering.casefold() not in evidence.casefold():
            raise ValueError("Included offering is not present in the exact source evidence passage")
        if signature[0] == "starting" and not re.search(r"\b(starting\s+at|starts?\s+at|from)\b", evidence, re.I):
            raise ValueError("Starting-price qualifier is not present in its evidence passage")
        validated.append(claim)
    return validated


def resolve_verified_price_conflicts(claims, sources):
    """Validate each claim against one fetched source before comparing sources."""
    return resolve_price_conflicts(validate_price_claim_evidence(claims, sources))



def is_vendor_pricing_breakdown(article):
    if not isinstance(article, dict): return False
    category = str(article.get("category", "")).strip().casefold().replace("-", "_").replace(" ", "_")
    if category:
        return category == "vendor_pricing_breakdown"
    title = str(article.get("title", "")).strip()
    return bool(re.match(r"^[A-Z][A-Za-z0-9&.+-]*(?:\s+[A-Z][A-Za-z0-9&.+-]*){0,2}\s+(?:pricing|plans|costs)\b", title, re.I))

def editorial_repair_is_safe(original_body, repaired_body):
    """Reject empty, sub-800-word, or severely truncated editorial repair output."""
    original_count = word_count(original_body)
    repaired_count = word_count(repaired_body)
    minimum = max(EDITORIAL_MIN_WORDS, int(original_count * 0.70))
    return bool(repaired_body) and repaired_count >= MIN_WORDS and repaired_count >= minimum

def validate_article_price_claims(body, sources, article=None):
    """Verify every article price sentence against structured, source-local evidence.

    The model only extracts candidate claims. Exact passage, context, amount,
    article-sentence coverage, and cross-source conflict decisions are all
    checked deterministically before a price sentence is allowed to remain.
    """
    price_pattern = re.compile(r"(?:\$|€|£|¥|\bUSD\s?)\s?\d[\d,]*(?:\.\d+)?", re.I)
    illustrative_spans = re.findall(
        r'(?is)<span\b(?=[^>]*data-price-example=["\']illustrative["\'])[^>]*>(.*?)</span>', body or ""
    )
    for span in illustrative_spans:
        for amount in price_pattern.findall(comparable_text(span)):
            if not any(amount.casefold() in comparable_text(source.get("text", "")).casefold() for source in sources):
                raise RuntimeError("Illustrative price example contains an amount not present in fetched source text")
    body_for_price_scan = re.sub(
        r'(?is)<span\b(?=[^>]*data-price-example=["\']illustrative["\'])[^>]*>.*?</span>',
        " ", body or ""
    )
    article_sentences = [
        sentence for sentence in re.split(r"(?<=[.!?])\s+", comparable_text(body_for_price_scan))
        if price_pattern.search(sentence)
    ]
    if not article_sentences:
        return []
    if article is not None and not is_vendor_pricing_breakdown(article):
        if article_sentences:
            raise RuntimeError("General strategy/engineering guides must not present untagged dollar amounts; tag only source-derived illustrative examples.")
        return []

    prompt = f"""
Extract ALL explicit SaaS product-price claims from the fetched source text below.
Also identify which exact article price sentence, if any, each source claim supports.
Return ONLY JSON: {{"claims":[{{"product":"exact product name","plan":"exact plan name",
"billing_period":"monthly or annual or exact source wording","seat_type":"per user, per seat, flat, etc.",
"pricing_basis":"subscription, usage, one-time, etc.","kind":"fixed|range|starting",
"amounts":["exact amount string(s), including currency symbol"],
"included_offering":"exact source-supported description of what the customer receives for this price, including included features, usage, seats, limits, support, or entitlements",
"source_url":"exact supplied source URL","evidence_text":"one exact contiguous passage from that source",
"article_sentence":"exact article sentence supported by this claim, or empty string"}}]}}.
Rules:
- Extract every explicit price claim in every supplied source, including differing values.
- Do not merge or stitch information from different sources.
- Use only exact context and amount wording actually present in the evidence passage.
- included_offering must be a specific, useful description of the product/plan bundle the customer receives for that price; do not use vague wording such as access to the product.
- included_offering must be copied as an exact contiguous phrase from the same evidence_text and must be present in the same article paragraph as the price sentence.
- The article paragraph must explain the actual product/plan and what is included at that price, using only the verified included_offering phrase; do not add unsupported inclusions.
- Each evidence_text must be copied as one contiguous passage from its own source.
- For a range, provide exactly two exact amount strings. For starting price, provide one amount and retain the starting-at/from qualifier in evidence.
- Do not turn non-price numbers into prices.
- article_sentence must exactly match one of the article sentences below, and only when that source passage supports its full product, plan, billing period, seat type, pricing basis, amount and qualifier.
- Include source claims even when they support no article sentence; set article_sentence to empty string.
- If a required pricing dimension is absent or ambiguous, do not guess; omit that claim.
ARTICLE PRICE SENTENCES:
{json.dumps(article_sentences, ensure_ascii=False)}
FETCHED SOURCES:
{json.dumps([{"url":s["url"],"text":s["text"][:12000]} for s in sources], ensure_ascii=False)}
"""
    extracted, _ = gemini(prompt)
    claims = extracted.get("claims") if isinstance(extracted, dict) else None
    if not isinstance(claims, list):
        raise RuntimeError("Structured price extraction did not return a claims array")
    if not claims:
        raise RuntimeError("Article contains price sentences but no source-verified structured claims")
    validated = validate_price_claim_evidence(claims, sources)

    # A price and its included offering must be explained together in one reader-facing block.
    price_blocks = [
        comparable_text(match.group(2))
        for match in re.finditer(r"<(p|li|td|th)\b[^>]*>(.*?)</\1>", body, flags=re.I | re.S)
    ]
    if not price_blocks:
        price_blocks = [comparable_text(body)]

    sentence_claims = {}
    for claim in validated:
        sentence = comparable_text(claim.get("article_sentence", ""))
        if not sentence:
            continue
        if sentence not in article_sentences:
            raise ValueError("Structured price claim maps to an article sentence that is not present verbatim")
        context = _price_context_key(claim)
        signature = _price_signature(claim)
        included_offering = comparable_text(claim.get("included_offering", ""))
        folded_sentence = sentence.casefold()
        if any(value not in folded_sentence for value in context):
            raise ValueError("Article price sentence omits or changes required pricing context")
        if any(amount.casefold() not in folded_sentence for amount in signature[1]):
            raise ValueError("Article price sentence omits or changes an exact source-backed amount")
        matching_blocks = [block for block in price_blocks if sentence.casefold() in block.casefold()]
        if not matching_blocks or not any(included_offering.casefold() in block.casefold() for block in matching_blocks):
            raise ValueError("Price claim and included offering must appear in the same paragraph")
        if signature[0] == "starting" and not re.search(r"\b(starting\s+at|starts?\s+at|from)\b", folded_sentence):
            raise ValueError("Article price sentence omits the starting-price qualifier")
        sentence_claims.setdefault(sentence, []).append(claim)

    source_claims = [
        {key:value for key,value in claim.items() if key != "article_sentence"}
        for claim in validated
    ]
    resolution = resolve_price_conflicts(source_claims)
    if resolution["conflicts"]:
        raise RuntimeError("Conflicting same-context price evidence remains unresolved; article rejected")
    accepted_keys = {
        (_price_context_key(claim), _price_signature(claim))
        for claim in resolution["accepted"]
    }
    for sentence in article_sentences:
        mapped = sentence_claims.get(sentence, [])
        if not mapped:
            raise RuntimeError("Article price sentence has no exact source-backed structured claim")
        if not any(
            (_price_context_key(claim), _price_signature(claim)) in accepted_keys
            for claim in mapped
        ):
            raise RuntimeError("Article price sentence relies on an outlier or unresolved price claim")
    return article_sentences

def resolve_price_conflicts(claims):
    """Resolve only same-context, independently sourced exact price claims.

    Returns majority-supported claims, minority outliers, and unresolved conflicts.
    A range-versus-starting-price pair is not itself treated as a contradiction.
    """
    grouped = {}
    for claim in claims:
        if not isinstance(claim, dict):
            raise ValueError("Each price claim must be a structured object")
        context = _price_context_key(claim)
        signature = _price_signature(claim)
        source = str(claim.get("source_url", "")).strip()
        if not source:
            raise ValueError("Each price claim must identify its source URL")
        grouped.setdefault(context, {}).setdefault(signature, {})[source] = claim

    accepted, outliers, conflicts = [], [], []
    for context, signatures in grouped.items():
        # Compare fixed prices only with fixed prices, ranges only with ranges,
        # and starting prices only with starting prices. A starting price and a
        # range may coexist without either one overriding other claim types.
        by_kind = {}
        for signature, source_claims in signatures.items():
            by_kind.setdefault(signature[0], {})[signature] = source_claims
        for kind_signatures in by_kind.values():
            claims_by_source = {}
            for signature, source_claims in kind_signatures.items():
                for source_url, claim in source_claims.items():
                    claims_by_source.setdefault(source_url, []).append((signature, claim))
            internally_conflicted = {
                source_url for source_url, entries in claims_by_source.items()
                if len({signature for signature, _ in entries}) > 1
            }
            if internally_conflicted:
                # A self-conflicting source makes this pricing dimension
                # unresolved; remaining single-source claims cannot settle it.
                conflicts.extend(
                    claim
                    for source_url in internally_conflicted
                    for _, claim in claims_by_source[source_url]
                )
                continue
            ranked = sorted(kind_signatures.items(), key=lambda item: len(item[1]), reverse=True)
            if len(ranked) == 1:
                accepted.extend(ranked[0][1].values())
            elif len(ranked[0][1]) >= 2 and len(ranked[0][1]) > len(ranked[1][1]):
                accepted.extend(ranked[0][1].values())
                for _, source_claims in ranked[1:]:
                    outliers.extend(source_claims.values())
            else:
                conflicts.extend(claim for source_claims in kind_signatures.values() for claim in source_claims.values())
    return {"accepted": accepted, "outliers": outliers, "conflicts": conflicts}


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


def check_verbatim_overlap(body, sources, allowed_passages=(), threshold=0.25):
    overlap, _ = verbatim_overlap(body, sources, allowed_passages)
    if overlap > threshold:
        raise RuntimeError(
            f"Originality check failed: {overlap:.0%} of article wording overlaps "
            "one source in exact 10-word sequences; rewrite independently"
        )

def contains_quotation_markup(value):
    """Detect quotations in reader-facing text while ignoring HTML attribute delimiters and apostrophes."""
    source = str(value or "")
    if re.search(r"(?is)<blockquote\b", source):
        return True
    plain = html.unescape(re.sub(r"(?s)<[^>]+>", " ", source))
    if re.search(r'["“”„‟«»]', plain):
        return True
    if re.search(r"‘[^’]+’", plain):
        return True
    # Paired straight single quotes are prohibited; contractions and possessives remain valid.
    if re.search(r"(?<![A-Za-z0-9])'[^'\n]+'(?![A-Za-z0-9])", plain):
        return True
    return False


def assert_no_quotations(value, stage="article"):
    if contains_quotation_markup(value):
        raise RuntimeError(f"Zero-quotation policy violation at {stage}; article rejected")


TOPIC_LEDGER_VERSION = 1


def topic_ledger_path():
    return os.getenv("TOPIC_LEDGER_PATH", "duplicate-index/topic-ledger.json")


def load_topic_ledger(path=None):
    path = path or topic_ledger_path()
    try:
        with open(path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        if payload.get("version") != TOPIC_LEDGER_VERSION or not isinstance(payload.get("records"), list):
            return []
        return [item for item in payload["records"] if isinstance(item, dict)]
    except (OSError, ValueError, TypeError, AttributeError):
        return []


def save_topic_ledger(records, path=None):
    path = path or topic_ledger_path()
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    temporary = path + ".tmp"
    payload = {"version": TOPIC_LEDGER_VERSION, "records": records}
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
    os.replace(temporary, path)


def record_topic_ledger(records, plan, status, reason=""):
    entry = {
        "topic": str(plan.get("topic", "")),
        "title": str(plan.get("title", "")),
        "reader_problem": str(plan.get("reader_problem", "")),
        "angle": str(plan.get("angle", "")),
        "outline": [str(item) for item in plan.get("outline", [])] if isinstance(plan.get("outline", []), list) else [],
        "status": status,
        "reason": str(reason)[:500],
        "recorded_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }
    if topic_concept_text(entry).strip():
        records.append(entry)
        # Persist every decision immediately. A runner interruption during
        # candidate-pool evaluation must not make rejected concepts reusable.
        save_topic_ledger(records)


def topic_history_context(history, limit=150):
    """Keep prompts bounded while local duplicate checks still use the complete history."""
    compact = []
    for item in history or []:
        compact.append({
            "title": item.get("title", ""),
            "topic": item.get("topic", ""),
            "reader_problem": item.get("reader_problem", ""),
            "angle": item.get("angle", ""),
            "excerpt": item.get("excerpt", ""),
            "angles": item.get("angles", [])[:8] if isinstance(item.get("angles", []), list) else [],
        })
    return compact[-limit:]


def topic_discovery_index(history, max_chars=24000):
    """Build a bounded vocabulary index from the complete history for topic discovery.

    Full records remain in local duplicate checks and semantic review. This index
    gives the generator broad historical coverage without sending every full
    article record (which becomes impractical as the archive grows) in each prompt.
    """
    stopwords = {
        "about", "after", "against", "also", "among", "before", "being", "between",
        "buyer", "buyers", "could", "does", "each", "from", "have", "into", "more",
        "most", "other", "over", "same", "should", "their", "there", "these",
        "they", "this", "those", "through", "under", "using", "what", "when",
        "where", "which", "while", "with", "within", "would", "your", "guide",
        "strategy", "practical", "complete", "understanding", "explained",
    }
    phrase_counts = {}
    for item in history or []:
        if not isinstance(item, dict):
            continue
        fields = [
            item.get("title", ""), item.get("topic", ""),
            item.get("reader_problem", ""), item.get("angle", ""),
        ]
        words = []
        for field in fields:
            words.extend(
                token for token in re.findall(r"[a-z0-9]+", str(field).lower())
                if len(token) > 2 and token not in stopwords
            )
        unique_words = list(dict.fromkeys(words))
        for word in unique_words:
            phrase_counts[word] = phrase_counts.get(word, 0) + 1
        for left, right in zip(unique_words, unique_words[1:]):
            phrase = left + " " + right
            phrase_counts[phrase] = phrase_counts.get(phrase, 0) + 1
    # Prefer distinctive, less-repeated phrases; include common terms afterward
    # so the model can still recognize broad areas already covered.
    ranked = sorted(phrase_counts, key=lambda phrase: (phrase_counts[phrase], len(phrase)), reverse=False)
    selected = []
    used = 0
    for phrase in ranked:
        addition = len(phrase) + 2
        if used + addition > max_chars:
            continue
        selected.append(phrase)
        used += addition
    return selected


def semantic_topic_review(candidates, history):
    """Use one model review to catch conceptual duplicates with different wording."""
    if not candidates or not history:
        return {}
    reviewed_history = []
    for candidate_index, candidate in enumerate(candidates):
        candidate_text = topic_concept_text(candidate)
        ranked = sorted(
            history,
            key=lambda old: cosine_topic_similarity(candidate_text, topic_concept_text(old)),
            reverse=True,
        )[:3]
        reviewed_history.append({
            "candidate_index": candidate_index,
            "candidate": {
                "title": candidate.get("title", ""),
                "topic": candidate.get("topic", ""),
                "reader_problem": candidate.get("reader_problem", ""),
                "angle": candidate.get("angle", ""),
                "outline": candidate.get("outline", []),
            },
            "closest_existing_concepts": [
                {
                    "title": old.get("title", ""),
                    "topic": old.get("topic", ""),
                    "reader_problem": old.get("reader_problem", ""),
                    "angle": old.get("angle", ""),
                    "excerpt": old.get("excerpt", ""),
                    "angles": old.get("angles", []) if isinstance(old.get("angles", []), list) else [],
                }
                for old in ranked
            ],
        })
    prompt = f"""
Act as an independent editorial originality reviewer for SaaS Pricing Lab.
Compare each proposed concept with its closest existing concepts. Judge the underlying idea,
not matching words. Mark duplicate=true when the central reader problem, decision, purpose,
substance, or intended answer is substantially the same, even if the wording, vendor label,
industry label, title, or outline wording differs. Mark duplicate=false only when the proposed
article has a genuinely different central problem and independent purpose. A broad shared subject
such as SaaS pricing alone is not enough to reject an idea.
Return JSON only: {{"reviews":[{{"candidate_index":0,"duplicate":true,"matching_existing_title":"...","reason":"..."}}]}}
Return exactly one review for every candidate index. Do not omit any candidate.
CANDIDATES AND CLOSEST EXISTING CONCEPTS:
{json.dumps(reviewed_history, ensure_ascii=False)}
"""
    result, _ = gemini(prompt)
    reviews = result.get("reviews") if isinstance(result, dict) else None
    if not isinstance(reviews, list):
        raise RuntimeError("Semantic topic review returned no valid reviews; uniqueness check failed closed")
    by_index = {}
    for review in reviews:
        if not isinstance(review, dict) or not isinstance(review.get("candidate_index"), int):
            raise RuntimeError("Semantic topic review returned a malformed candidate index; uniqueness check failed closed")
        index = review["candidate_index"]
        if index in by_index or not isinstance(review.get("duplicate"), bool):
            raise RuntimeError("Semantic topic review returned an incomplete or conflicting result; uniqueness check failed closed")
        by_index[index] = review
    if set(by_index) != set(range(len(candidates))):
        raise RuntimeError("Semantic topic review did not assess every candidate; uniqueness check failed closed")
    return by_index


def choose_independent_topic(full_history, ledger):
    """Generate candidate pools and retain only concepts distinct from all known ideas."""
    combined_history = list(full_history) + list(ledger)
    allowed_categories = {"vendor_pricing_breakdown", "strategy_guide", "engineering_guide", "buyer_operations_guide"}
    diversity_directions = [
        "construction, property management, agriculture, energy, utilities, telecom, travel, hospitality, retail, media, legal services, public sector, nonprofits, and scientific research",
        "identity and access management, observability, incident response, backup and recovery, content management, digital experience, workflow automation, field service, workforce management, supply chain, and vertical-specific systems",
        "minimum commitments, prepaid credits, reservations, concurrency, storage tiers, data retention, bandwidth, active users, billable events, feature entitlements, and seasonal demand",
        "CFOs, procurement leaders, security teams, developers, data leaders, operations managers, franchise operators, channel partners, and implementation consultants",
        "renewal negotiation, vendor consolidation, shadow IT, chargeback design, budget ownership, contract portability, compliance evidence, and cost attribution",
        "deployment architecture, regional data residency, multi-tenant isolation, API reliability, observability coverage, disaster recovery, and environment sprawl",
        "customer onboarding, partner ecosystems, reseller economics, usage forecasting, service credits, support tiers, and professional services",
        "data quality, model evaluation, AI inference economics, vector search, model hosting, training workloads, and governance workflows",
        "mobile device fleets, connected equipment, edge deployments, IoT connectivity, embedded software, and hardware-software bundles",
        "accessibility, localization, multi-currency billing, tax handling, regulated workflows, audit trails, and records retention",
    ]
    for pool_attempt in range(4):
        # Refresh after every rejected pool so the model sees concepts already
        # rejected during this selection cycle and does not keep regenerating them.
        history_context = topic_history_context(combined_history, 150)
        history_index = topic_discovery_index(combined_history)
        prompt = f"""
You are the SaaS Pricing Lab topic discovery engine. Generate exactly 20 genuinely different article concepts.
Return a JSON object with a candidates array. Each candidate must contain topic, title, category,
reader_problem, angle, and outline with 5–7 concise H2 headings.
Allowed categories: vendor_pricing_breakdown, strategy_guide, engineering_guide, buyer_operations_guide.
A vendor_pricing_breakdown must concern a named vendor's actual current plans and entitlements.
The other categories must address a specific decision or operational problem, not generic SaaS pricing.
Explore distinct industries, software categories, pricing mechanics, buyer roles and operational situations.
Use these discovery directions as prompts, not as templates to reword:
{json.dumps(diversity_directions, ensure_ascii=False)}
RECENT CONCEPT DETAILS (latest sample):
{json.dumps(history_context, ensure_ascii=False)}
COMPRESSED COVERAGE INDEX BUILT FROM THE COMPLETE ARTICLE AND TOPIC HISTORY:
{json.dumps(history_index, ensure_ascii=False)}
The compressed index is a broad coverage signal, not a complete readable record of every concept.
Avoid proposing concepts centered on the indexed terms and combinations when they overlap an existing reader problem.
Every candidate is still checked against the complete local history using strict lexical and semantic duplicate checks.
Do not return title variants, vendor substitutions, new wording for an old reader problem, or overlapping outlines.
Each idea must be independently useful and substantively different from the others in this candidate pool.
"""
        result, _ = gemini(prompt)
        candidates = result.get("candidates", []) if isinstance(result, dict) else []
        if not isinstance(candidates, list):
            candidates = []
        eligible = []
        seen_pool = []
        for plan in candidates:
            if not isinstance(plan, dict) or not plan.get("title") or not plan.get("topic"):
                continue
            if not isinstance(plan.get("outline"), list) or len(plan["outline"]) < 4:
                continue
            if plan.get("category") not in allowed_categories:
                record_topic_ledger(ledger, plan, "rejected", "invalid category or incomplete outline")
                combined_history.append(plan)
                continue
            reason = early_topic_similarity_reason(plan, combined_history)
            if not reason:
                reason = early_topic_similarity_reason(plan, seen_pool)
            if reason:
                record_topic_ledger(ledger, plan, "rejected", reason)
                combined_history.append(plan)
                print("TOPIC REJECTED: " + str(plan.get("title", "")) + " — " + reason)
                continue
            seen_pool.append(plan)
            eligible.append(plan)
        semantic_reviews = semantic_topic_review(eligible, combined_history)
        for candidate_index, plan in enumerate(eligible):
            review = semantic_reviews[candidate_index]
            if review["duplicate"]:
                reason = (
                    "semantic concept overlap with "
                    + str(review.get("matching_existing_title", "an existing article"))
                    + ": " + str(review.get("reason", "same underlying reader problem or purpose"))
                )
                record_topic_ledger(ledger, plan, "rejected", reason)
                combined_history.append(plan)
                print("TOPIC REJECTED: " + str(plan.get("title", "")) + " — " + reason)
                continue
            record_topic_ledger(ledger, plan, "reserved", "Passed lexical and semantic uniqueness checks; reserved for research")
            save_topic_ledger(ledger)
            print("TOPIC SELECTED: " + str(plan.get("title", "")))
            return plan
        save_topic_ledger(ledger)
        print(f"Topic pool {pool_attempt + 1}/4 contained no independent candidate; requesting a fresh pool.")
    raise RuntimeError("No sufficiently independent topic found after four candidate pools; no article was written")


def topic_ledger_without_selected_plan(ledger, plan):
    """Exclude only the reserved record for the plan currently being written."""
    selected_title = normalized_article_name(plan.get("title", ""))
    selected_topic = normalized_article_name(plan.get("topic", ""))
    return [
        item for item in ledger or []
        if normalized_article_name(item.get("title", "")) != selected_title
        and normalized_article_name(item.get("topic", "")) != selected_topic
    ]


def build_article(previous_titles, article_history=None):
    full_history = list(article_history or [])
    known_titles = {str(item.get("title", "")).casefold() for item in full_history}
    for old_title in previous_titles:
        if str(old_title).casefold() not in known_titles:
            full_history.append({"title": str(old_title), "angles": []})
    ledger = load_topic_ledger()
    plan = choose_independent_topic(full_history, ledger)
    # The topic selector builds its own bounded prompt context. Rebuild the
    # writer context here from the same complete history, excluding only the
    # current reserved plan so it is not presented as an existing article.
    writer_history = full_history + topic_ledger_without_selected_plan(ledger, plan)
    history_context = topic_history_context(writer_history, 150)
    planned_outline = "\n".join(str(x) for x in plan["outline"])
    prompt = f"""
You are the SaaS Pricing Lab researcher and writer. Research and write ONE article from this approved plan:
{json.dumps(plan, ensure_ascii=False)}
Use the planned topic, title, category, reader problem and distinct angle. Do not change the angle.
Approved H2 outline:
{planned_outline}
ARTICLE HISTORY (titles, summaries and existing section angles; do not repeat or lightly reword these):
{json.dumps(history_context, ensure_ascii=False)}
Also avoid these existing article titles: {json.dumps(previous_titles[-150:], ensure_ascii=False)}
Choose a genuinely new, adjacent subject when possible: expand into a related buyer question, pricing model,
implementation challenge, cost driver, packaging decision, billing operation, or emerging SaaS practice.
A related topic must have a distinct reader problem and a distinct article angle—not merely a new title
for an existing article. Use the history to identify useful gaps and unexplored neighboring questions.
Search the open web. Use at least one strong, directly relevant source; prefer 3 or more independent sources when available. No fixed publisher allowlist.
Write a practical, original article in plain English, aiming for 1,000–1,300 words. Do not pad; every paragraph must add useful, source-supported information. The finished article must contain at least 800 words and no more than 3,500 words.
Make the article useful to a real SaaS buyer, founder, or operator—not just a summary of industry trends. Explain who is affected, what decision they face, the trade-offs, and when the approach may not fit. Include exactly one dedicated <h2>What to Check Before You Decide</h2> section containing one <ul> or <ol> with 4–5 separate <li> items. Each item must name a concrete metric, configuration, operational control, or contract term to inspect and state a specific buyer/operator action or question. Generic advice does not count. Include all 4–5 items in the first draft; do not scatter these checks through ordinary paragraphs. For general strategy or engineering guides, do not invent hypothetical dollar amounts. If an illustrative dollar example is essential, use only an exact amount present in fetched source text and wrap the complete example sentence in <span data-price-example="illustrative">...</span>. Never tag an actual vendor plan price as illustrative. Avoid sweeping market claims unless multiple strong sources directly establish them. Distinguish reported facts from your own clearly labeled analysis.
Use factual claims supported by the sources you found. Do not invent statistics, dates, product features, quotes, or prices.
PRICE RULE BY ARTICLE CATEGORY: for vendor_pricing_breakdown articles, every real vendor plan price must have its exact amount, product, plan, billing period, seat type, pricing basis, qualifier, and included offering supported together by one exact contiguous passage in one fetched source. For strategy, engineering, localization, and buyer-operations guides, do not invent hypothetical dollar amounts. If an illustrative dollar example is essential, it must be an exact source-derived example wrapped in <span data-price-example="illustrative">...</span>; untagged dollar amounts are not allowed. Never use the illustrative tag for a real vendor plan price.
ZERO-QUOTATION POLICY: do not include direct quotations, quoted source wording, quotation-marked phrases, or HTML blockquotes, even when the source wording is exact. Express all supported information in original natural prose.
Return ONLY JSON with keys: topic, title, category, slug, excerpt, html, sources. Preserve the approved category.
html must contain article paragraphs and h2 headings, not an h1. sources must be an array of objects with title and url. Include 3+ sources if available, and use only URLs actually found in your research.
"""
    prompt += "\n\nZERO-QUOTATION POLICY: " + NO_QUOTES_POLICY
    prompt += "\n\nPRICE-INCLUSIONS POLICY: " + PRICE_INCLUSIONS_POLICY
    article, grounded = gemini(prompt, search=True)
    article["category"] = plan.get("category", article.get("category", ""))
    article["topic"] = plan.get("topic", article.get("topic", ""))
    article["reader_problem"] = plan.get("reader_problem", "")
    article["angle"] = plan.get("angle", "")
    assert_no_quotations(article.get("html", ""), "initial article generation")
    assert_no_quotations(article.get("title", ""), "initial title generation")
    assert_no_quotations(article.get("excerpt", ""), "initial excerpt generation")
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
            text, final_url, page_title, image_url = page_text(url)
            final_host = urllib.parse.urlparse(final_url).netloc.lower()
            # Keep the publisher's final destination, not Google's temporary grounding redirect.
            if len(text) > 500 and final_host and "vertexaisearch.cloud.google.com" not in final_host:
                if final_url not in {item["url"] for item in verified}:
                    source_title = str(source.get("title") or "").strip()
                    if not source_title or re.fullmatch(r"(?:https?://)?(?:www\\.)?[^\s/]+", source_title):
                        source_title = page_title or final_url
                    verified.append({"title": source_title, "url": final_url, "text": text, "image_url": image_url})
    if not verified:
        raise RuntimeError("No research source could be fetched and checked")
    image_result = None
    image_source_url = ""
    for source in verified:
        candidate_url = source.get("image_url", "")
        image_result = download_article_image(candidate_url)
        if image_result:
            image_source_url = candidate_url
            break
    if image_result:
        image_bytes, image_type, image_extension = image_result
        image_alt = f"{str(article.get('title') or article.get('topic') or 'SaaS pricing').strip()} – SaaS pricing article illustration"
        article["image"] = {
            "filename": re.sub(r"[^a-z0-9-]+", "-", (article.get("slug") or article.get("title", "saas-pricing")).lower()).strip("-")[:80] + "." + image_extension,
            "alt_text": image_alt[:180],
            "title": str(article.get("title") or article.get("topic") or "SaaS pricing").strip()[:180],
            "source_url": image_source_url,
            "content_type": image_type,
        }
        article["_image_bytes"] = image_bytes
    else:
        # Images are optional: never reject an otherwise valid article for lacking one.
        article.pop("image", None)
        article.pop("_image_bytes", None)
    for source in verified:
        source["title"] = re.sub(r'["“”„‟«»‘’]', "", str(source.get("title", ""))).strip()
    article["sources"] = verified
    body = clean_html(article.get("html", ""))
    assert_no_quotations(body, "initial article body")
    for expansion_attempt in range(5):
        if word_count(body) >= EDITORIAL_MIN_WORDS:
            break
        expansion_prompt = f"""
The article below needs more depth. Return the complete article expanded toward 1,000–1,300 words and never below 800 words.
Preserve every useful paragraph and heading already present, then add useful detail to reach the target using only factual details and explanations supported by the fetched sources. Include a dedicated <h2>What to Check Before You Decide</h2> section with 4–5 separate HTML list items; each must name a specific metric, configuration, operational control, or contract term and a concrete action.
Do not shorten, summarize, or replace the existing useful material.
Do not pad, repeat points, or invent facts. It must remain clear, readable and useful.
ABSOLUTE PRICE RULE: any price amount and its full product, plan, billing period, seat type, pricing basis, and qualifiers must be supported together by one exact contiguous passage in one individual source. Do not infer or combine details across sources.
ZERO-QUOTATION POLICY: do not use direct quotations, quotation marks to present source wording, or blockquotes. Express supported information only in original natural prose. Never add a quotation even when the source wording is exact.
PRICE-INCLUSIONS POLICY: ${PRICE_INCLUSIONS_POLICY}
If a detail is not supported, leave it out. Return ONLY JSON with one key: html.
CURRENT ARTICLE:
{body}
FETCHED SOURCES:
{json.dumps([{"url": s["url"], "text": s["text"][:7000]} for s in verified], ensure_ascii=False)}
"""
        expanded, _ = gemini(expansion_prompt)
        expanded_body = clean_html(expanded.get("html", ""))
        assert_no_quotations(expanded_body, f"expansion attempt {expansion_attempt + 1}")
        if not expanded_body or word_count(expanded_body) <= word_count(body):
            continue
        body = expanded_body
    if word_count(body) < EDITORIAL_MIN_WORDS:
        raise RuntimeError(f"Article is too short after five source-based expansion attempts ({word_count(body)} words; minimum {EDITORIAL_MIN_WORDS})")
    if word_count(body) > MAX_WORDS:
        raise RuntimeError(f"Article exceeds the {MAX_WORDS}-word maximum ({word_count(body)} words)")
    # Validate structured price claims against exact passages from individual sources.
    # Amounts and pricing dimensions remain exact; surrounding editorial prose need not
    # be a verbatim copy of an entire source sentence.
    plain_body = comparable_text(body)
    price_pattern = re.compile(r"(?:\\$|€|£|¥|\bUSD\\s?)\\s?\\d[\\d,]*(?:\\.\\d+)?", re.I)
    price_validation_error = None
    allowed_price_sentences = []
    for price_repair_attempt in range(2):
        try:
            allowed_price_sentences = validate_article_price_claims(body, verified, article)
            price_validation_error = None
            break
        except (RuntimeError, ValueError) as exc:
            price_validation_error = str(exc)
        repair_prompt = f"""
ZERO-QUOTATION POLICY: do not use direct quotations, quoted source wording, quotation marks for source wording, or blockquotes. Use original natural prose only.
Revise the article to remove any price claim that cannot be verified against one exact,
contiguous passage in one individual fetched source. A price sentence may use natural
editorial wording, but its exact amount, product, plan, billing period, seat basis,
pricing basis, and any starting-price or range qualifier must all be directly supported
together by that one source passage. Do not infer, normalize, convert, round, or stitch
details across sources. Do not retain a price when same-context sources conflict and no
two-source majority resolves the disagreement. Remove unsupported or disputed price claims
rather than substituting another amount. For every retained price, explain in the same paragraph
the actual product and plan the customer receives and the specific included features, usage,
seats, limits, support, or entitlements. Every inclusion must be supported for that exact plan
by the same source evidence; vague phrases such as access to the product are not sufficient.
If the source does not establish the included offering, remove the price claim. Keep all other
supported information.
PRICE-INCLUSIONS POLICY: ${PRICE_INCLUSIONS_POLICY}
Return ONLY JSON with one key: html.
VALIDATION FINDING:
{price_validation_error}
ARTICLE:
{body}
FETCHED SOURCES:
{json.dumps([{"url": s["url"], "text": s["text"][:9000]} for s in verified], ensure_ascii=False)}
"""
        repaired, _ = gemini(repair_prompt)
        repaired_body = clean_html(repaired.get("html", ""))
        assert_no_quotations(repaired_body, "price-evidence repair")
        if repaired_body and word_count(repaired_body) >= MIN_WORDS:
            body = repaired_body
            plain_body = comparable_text(body)
    if price_validation_error is not None:
        try:
            allowed_price_sentences = validate_article_price_claims(body, verified, article)
        except (RuntimeError, ValueError) as exc:
            # Keep useful article content, but remove whole blocks containing prices
            # when structured source evidence still cannot verify them.
            body, removed_price_blocks = remove_price_bearing_blocks(body)
            if not removed_price_blocks:
                raise RuntimeError("Structured price evidence failed after two repair attempts: " + str(exc)) from exc
            print(f"Removed {removed_price_blocks} price-bearing block(s) after structured price verification failed.")
            allowed_price_sentences = validate_article_price_claims(body, verified, article)
    assert_no_quotations(body, "pre-originality validation")
    plain_body = comparable_text(body)
    allowed_exact = validate_article_price_claims(body, verified, article)
    # Rewrite independently when non-price/non-quote wording overlaps a source.
    for rewrite_attempt in range(3):
        overlap, _ = verbatim_overlap(body, verified, allowed_exact)
        if overlap <= 0.25:
            break
        rewrite_prompt = f"""
ZERO-QUOTATION POLICY: do not include direct quotations, quoted source wording, quotation marks used to present source wording, or blockquotes.
Rewrite this article independently in fresh, natural language. Do not copy source sentences,
paragraphs, or distinctive 10-word sequences. Explain supported ideas in your own structure
and wording. Keep the same topic and practical value. Keep the article between 800 and 1,300 words.
Do not add facts, prices, dates, product features, or quotations. Keep every price amount and its verified product, plan, billing period, seat type, pricing basis,
and qualifiers unchanged. You may use natural wording around those details, but do not add,
remove, or alter price details. You may reorganize the remaining material.
Return ONLY JSON with one key: html.
ARTICLE:
{body}
VERIFIED SOURCES FOR FACTUAL SUPPORT:
{json.dumps([{"url": s["url"], "text": s["text"][:7000]} for s in verified], ensure_ascii=False)}
"""
        rewritten, _ = gemini(rewrite_prompt)
        rewritten_body = clean_html(rewritten.get("html", ""))
        assert_no_quotations(rewritten_body, f"originality rewrite {rewrite_attempt + 1}")
        if rewritten_body and word_count(rewritten_body) >= MIN_WORDS:
            body = rewritten_body
            plain_body = comparable_text(body)
            allowed_exact = validate_article_price_claims(body, verified, article)
            assert_no_quotations(body, "post-originality rewrite")
            plain_body = comparable_text(body)
            allowed_exact = validate_article_price_claims(body, verified, article)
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

STRICT PRICE AND ZERO-QUOTATION RULES:
Do not include direct quotations, quoted source wording, quotation-marked phrases, or HTML blockquotes. All source information must be expressed in original natural prose. For vendor_pricing_breakdown articles, every real plan-price sentence must have its complete structured context and included offering supported together by one exact contiguous passage in one source. For general strategy and engineering guides, do not invent hypothetical dollar examples; allow only source-derived illustrative examples explicitly wrapped in data-price-example="illustrative" markup. In the same paragraph, explain the actual product and plan the customer
gets for that price and its source-supported inclusions (features, usage, seats, limits, support,
or entitlements). Reject vague descriptions such as access to the product. Never infer inclusions.
${PRICE_INCLUSIONS_POLICY}
Natural explanatory wording is allowed, but no inference,
rounding, conversion, or cross-source stitching. Do not include direct quotations or blockquotes.

READER-VALUE REVIEW:
The article should help a SaaS buyer, founder, or operator understand a specific pricing decision.
Check that it explains who is affected, practical implications, meaningful trade-offs or limitations,
and a dedicated What to Check Before You Decide or Questions to Ask section containing 4–5 specific questions or checks a reader can actually use. A broad sentence such as 'consider your needs' is not actionable. Questions should name the thing to inspect (for example usage variability, budget predictability, overage controls, value metric, customer segment, or margin exposure) only when relevant to the article's topic.
Avoid generic filler, repetitive conclusions, keyword stuffing, sensational titles,
fabricated first-hand experience, and claims of expertise not supplied by the author.
Use clear plain English, descriptive headings, short paragraphs, and a useful non-clickbait title.
Require a final article between 800 and 3,500 words. Do not reward padding or repetition.

Return ONLY JSON with this exact shape:
{{"pass":true_or_false,
"unsupported_claims":["specific claim and why evidence is insufficient"],
"overstatements":["specific exaggerated or misleading wording"],
"reader_value_gaps":["specific missing practical explanation"],
"style_issues":["specific readability or structure issue"],
"title_issue":"empty if acceptable, otherwise specific issue",
"excerpt_issue":"empty if acceptable, otherwise specific issue",
"claim_evidence":[{{"claim":"short factual claim","classification":"fact|analysis|guidance|unsupported","source_urls":["exact URL from supplied sources"]}}],
"source_quality":[{{"url":"exact supplied source URL","classification":"primary|official|specialist_research|expert_secondary|weak","reason":"brief reason based on publisher, author, evidence and methodology"}}]}}
Review every supplied source carefully. Use these exact classifications:
- primary: original survey, dataset, experiment, financial filing, or research from the entity responsible for the data.
- official: official product/pricing documentation, release notes, policy pages, or regulatory documents.
- specialist_research: a dedicated research or analyst organization with relevant subject expertise and transparent evidence or methodology.
- expert_secondary: an independent specialist publication or recognized practitioner with a named author, relevant expertise, a publication date, and clear supporting evidence or references.
- weak: generic marketing-agency or web-development-agency blogs, generic SEO listicles, affiliate content, anonymous pages, unsupported promotional claims, thin rewrites, or sources that make claims without evidence.

Do not classify a source as expert_secondary merely because it is long, polished, or discusses SaaS. A company blog can qualify only when its author and subject expertise are relevant and its claims are supported. Do not use a fixed domain allowlist. Create one source_quality record for every fetched source and explain the classification briefly.
Create one claim_evidence record for every material factual claim. A fact requires at least one directly supporting supplied source URL. Analysis must be clearly framed as analysis in the article. Guidance may be unsourced only when it is clearly presented as general advice, not as a factual claim. Classify unsupported factual statements as unsupported and list them in unsupported_claims.
ARTICLE TITLE:
{current_title}
EXCERPT:
{current_excerpt}
ARTICLE HTML:
{current_body[:18000]}
FETCHED SOURCES:
{json.dumps([{"url":s["url"],"title":s["title"],"text":s["text"][:9000]} for s in verified], ensure_ascii=False)}
"""
        result, _ = gemini(prompt)
        return result

    allowed_source_urls = {source["url"] for source in verified}

    def audit_failure_reasons(result):
        reasons = []
        if result.get("pass") is not True:
            reasons.append("editorial reviewer returned pass=false")
        for key in ("unsupported_claims", "overstatements", "reader_value_gaps", "style_issues"):
            values = result.get(key, [])
            if values:
                reasons.append(f"{key}: {len(values)} finding(s)")
        try:
            validate_practical_reader_actions(body)
        except ValueError as exc:
            reasons.append("practical reader-action gate: " + str(exc))
        if result.get("title_issue"):
            reasons.append("title issue: " + str(result["title_issue"]))
        if result.get("excerpt_issue"):
            reasons.append("excerpt issue: " + str(result["excerpt_issue"]))
        source_reviews = result.get("source_quality", [])
        if not source_reviews:
            reasons.append("source-quality review is missing")
        strong_source_urls = set()
        reviewed_urls = set()
        for review in source_reviews:
            if not isinstance(review, dict) or review.get("url") not in allowed_source_urls:
                reasons.append("source-quality review contains a missing, malformed, or unknown source URL")
                continue
            reviewed_urls.add(review["url"])
            classification = review.get("classification")
            if classification in ("primary", "official", "specialist_research", "expert_secondary"):
                strong_source_urls.add(review["url"])
            elif classification != "weak":
                reasons.append("source-quality review contains an invalid classification")
        if reviewed_urls != allowed_source_urls:
            reasons.append("source-quality review does not cover every fetched source exactly")
        if not strong_source_urls:
            reasons.append("no fetched source was classified as strong")
        claims = result.get("claim_evidence", [])
        if not claims:
            reasons.append("claim-to-source evidence map is missing")
        for claim in claims:
            if not isinstance(claim, dict):
                reasons.append("claim-to-source evidence contains a malformed record")
                continue
            classification = claim.get("classification")
            urls = claim.get("source_urls", [])
            if classification == "unsupported":
                reasons.append("at least one material claim is classified unsupported")
            elif classification == "fact" and (not urls or not any(url in strong_source_urls for url in urls)):
                reasons.append("at least one factual claim lacks a matching strong-source URL")
            elif classification not in ("fact", "analysis", "guidance"):
                reasons.append("claim-to-source evidence contains an invalid classification")
        return reasons

    def audit_is_clean(result):
        return not audit_failure_reasons(result)

    audit = run_editorial_audit(body, article.get("title", ""), article.get("excerpt", ""))
    initial_audit_failures = audit_failure_reasons(audit)
    if audit.get("pass") is True and not initial_audit_failures:
        print("Initial editorial review and all deterministic gates passed; skipping repair.")
    elif initial_audit_failures:
        print("Initial editorial/evidence review findings before repair: " + json.dumps(audit, ensure_ascii=False)[:6000])
        repair_prompt = f"""
Act as a careful senior editor. Improve this SaaS pricing article using ONLY the fetched source text.
ZERO-QUOTATION POLICY: do not add or retain direct quotations, quoted source wording, quotation marks used to present source wording, or blockquotes. Use original natural prose only.
Resolve every listed unsupported claim and overstatement by either correcting it to what a source
actually establishes or removing it. Never invent a replacement fact, price, quote, date, feature,
statistic, customer experience, or source. Preserve every verified price amount and its full pricing context exactly; do not change or infer any price detail. For every price, preserve a same-paragraph explanation of the actual product/plan and the exact source-supported features, usage, seats, limits, support, or entitlements included at that price. Never use vague access-only descriptions or invent inclusions; if the offering cannot be verified, remove the price claim. ${PRICE_INCLUSIONS_POLICY} Do not include direct quotations, quoted source wording, quotation-marked phrases, or blockquotes. Express supported information only in original natural prose.
Address reader-value gaps without rewriting useful existing paragraphs. If practical checks are missing,
preserve the existing article paragraphs and add a dedicated checklist containing exactly 4 distinct
HTML bullet items. If an incomplete What to Check Before You Decide or Questions to Ask section already
exists, replace only its incomplete list; do not create a second checklist heading. Each item must identify
a concrete metric, configuration, operational control, or contract term to inspect and state a specific
buyer/operator action or question. Do not count generic advice or duplicate checks. Aim for 1,000–1,300 words.
Make the article more useful, not longer for its own sake. Use plain English, descriptive H2 headings,
short paragraphs, a measured title, and a concise accurate excerpt. No generic filler or exaggerated claims.
SOURCE-QUALITY HANDOFF: Treat the source_quality classifications in the editorial findings as binding.
A material factual claim may be classified as fact only when directly supported by a source classified
primary, official, specialist_research, or expert_secondary. Never use a source classified weak as
the evidence for a fact claim. If a claim is supported only by weak sources, remove it or replace it
only with a different factual statement directly supported by one of the strong fetched sources.
Do not invent or infer a replacement. Ensure each fact claim's source_urls points to a strong source
that directly supports that exact claim. If no strong source supports it, do not leave it as a fact.
Keep at least 800 words and no more than 3,500 words. Include exactly four concrete, distinct practical bullet items in the dedicated checklist section, each naming a buyer/operator check and the object being checked. When checks are missing, do not rewrite existing paragraphs to manufacture them; add or replace only the checklist. Keep the same topic and source URLs.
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
        original_body_before_repair = body
        original_title_before_repair = article.get("title", "")
        original_excerpt_before_repair = article.get("excerpt", "")
        repaired_body = clean_html(repaired.get("html", ""))
        repaired_title = str(repaired.get("title", article.get("title", ""))).strip()
        repaired_excerpt = str(repaired.get("excerpt", article.get("excerpt", ""))).strip()
        assert_no_quotations(repaired_body, "editorial repair body")
        assert_no_quotations(repaired.get("title", ""), "editorial repair title")
        assert_no_quotations(repaired.get("excerpt", ""), "editorial repair excerpt")
        minimum_safe_repair_words = max(EDITORIAL_MIN_WORDS, int(word_count(original_body_before_repair) * 0.70))
        if not editorial_repair_is_safe(original_body_before_repair, repaired_body):
            print(f"Rejected truncated editorial repair ({word_count(repaired_body)} words; original {word_count(original_body_before_repair)}; required {minimum_safe_repair_words}); retaining the pre-repair draft.")
            repaired_body = original_body_before_repair
            repaired_title = original_title_before_repair
            repaired_excerpt = original_excerpt_before_repair
        if not repaired_title or not repaired_excerpt:
            raise RuntimeError("Editorial repair returned a missing title or excerpt")
        body = repaired_body
        article["title"] = repaired_title
        article["excerpt"] = repaired_excerpt
        plain_body = comparable_text(body)
        # Recheck price evidence and the zero-quotation rule after editorial repair.
        assert_no_quotations(body, "post-editorial repair")
        allowed_after_repair = validate_article_price_claims(body, verified, article)
        check_verbatim_overlap(body, verified, allowed_after_repair)
        # Repair missing practical actions and under-length output in two focused passes.
        for action_repair_attempt in range(2):
            current_section = practical_check_section(body)
            current_items = re.findall(r"(?is)<li\b[^>]*>(.*?)</li>", current_section)
            if word_count(body) >= EDITORIAL_MIN_WORDS and 4 <= practical_check_section_action_count(body) <= 5 and 4 <= len(current_items) <= 5:
                break
            action_repair_prompt = f"""
Return ONLY JSON with one key: checklist_html. Do not rewrite or return the article.
Return one <ul> containing exactly 4 distinct <li> bullet items. Each item must name a
concrete metric, configuration, operational control, or contract term to inspect and state
a specific buyer/operator action or question. Do not duplicate existing checks. Do not
rewrite, summarize, shorten, or otherwise change any existing article paragraph or heading.
The application will replace only the incomplete checklist list (or add the dedicated
checklist section if none exists). General guidance is allowed, but do not introduce
unsupported vendor facts, prices, features, statistics, or results. Return only the short
HTML fragment; do not include the existing article.
CURRENT WORD COUNT: {word_count(body)}
CURRENT CHECKLIST:
{current_section}
EXISTING ARTICLE:
{body}
FETCHED SOURCES:
{json.dumps([{"url": source["url"], "text": source["text"][:7000]} for source in verified], ensure_ascii=False)}
"""
            action_repaired, _ = gemini(action_repair_prompt)
            checklist_fragment = clean_html(action_repaired.get("checklist_html", ""))
            assert_no_quotations(checklist_fragment, f"practical-checklist repair {action_repair_attempt + 1}")
            updated_body = merge_practical_checklist(body, checklist_fragment)
            if updated_body is not None:
                body = updated_body
            else:
                print("Rejected incomplete practical checklist repair; preserved the existing article.")
            continue
        if word_count(body) < EDITORIAL_MIN_WORDS:
            raise RuntimeError("Article remained below the 800-word minimum after targeted repair")
        validate_practical_reader_actions(body)
        audit = run_editorial_audit(body, article["title"], article["excerpt"])
        if not audit_is_clean(audit):
            reasons = audit_failure_reasons(audit)
            print("Editorial/evidence review findings after repair: " + json.dumps(audit, ensure_ascii=False)[:6000])
            raise RuntimeError("Editorial/evidence review failed after one repair: " + "; ".join(reasons[:8]))

    excerpt = str(article.get("excerpt", "")).strip()
    if len(excerpt) < 40 or len(excerpt) > 220:
        excerpt_prompt = f"""
Write one clear, accurate article excerpt between 40 and 220 characters.
Summarize ONLY information already stated in the article below. Do not add facts,
numbers, prices, dates, product features, or conclusions that the article does not establish.
Use plain English, no quotation marks, and no explanation of removed quotations.
Return ONLY JSON with one key: excerpt.
ARTICLE TITLE:
{article.get("title", "")}
ARTICLE:
{body}
"""
        excerpt_result, _ = gemini(excerpt_prompt)
        excerpt = str(excerpt_result.get("excerpt", "")).strip()
        if len(excerpt) < 40 or len(excerpt) > 220:
            raise RuntimeError("Excerpt repair failed: summary must be 40–220 characters and accurately reflect the article")
        article["excerpt"] = excerpt

    # Final deterministic checks for reader-facing metadata and article structure.
    assert_no_quotations(article.get("title", ""), "final title")
    assert_no_quotations(article.get("excerpt", ""), "final excerpt")
    assert_no_quotations(body, "final article body")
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
    validate_practical_reader_actions(body)
    article["quality_review"] = audit
    refs = "<h2>Sources</h2><ul>" + "".join(
        f'<li><a href="{html.escape(s["url"], quote=True)}" target="_blank" rel="noopener noreferrer">{html.escape(s["title"])}</a></li>'
        for s in verified[:8]
    ) + "</ul>"
    article["html"] = body + "\n" + refs
    assert_no_quotations(article["html"], "final WordPress content")
    if word_count(article["html"]) > MAX_WORDS:
        raise RuntimeError(f"Final article exceeds the {MAX_WORDS}-word maximum ({word_count(article['html'])} words)")
    article["slug"] = re.sub(r"[^a-z0-9-]+", "-", (article.get("slug") or article.get("title", "")).lower()).strip("-")[:90]
    if not article.get("title") or not article["slug"]:
        raise RuntimeError("Article title or slug is missing")
    if article["title"].strip().casefold() in {t.strip().casefold() for t in previous_titles}:
        raise RuntimeError("Duplicate article title")
    final_ledger = topic_ledger_without_selected_plan(load_topic_ledger(), plan)
    duplicate_reason = duplicate_topic_reason(article, list(article_history or []) + final_ledger)
    if duplicate_reason:
        raise RuntimeError("Duplicate protection rejected article: " + duplicate_reason)
    return article


def upload_featured_image(article):
    image = article.get("image", {})
    data = article.get("_image_bytes")
    if not data or not image.get("filename"):
        raise RuntimeError("Article image or SEO filename is missing")
    req = urllib.request.Request(
        SITE + "/wp-json/wp/v2/media",
        data=data,
        headers={
            **wp_auth(),
            "Content-Type": image["content_type"],
            "Content-Disposition": f'attachment; filename="{image["filename"]}"',
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as response:
            media = json.loads(response.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:1000]
        raise RuntimeError(f"WordPress image upload failed (HTTP {exc.code}): {detail}") from exc
    media_id = media.get("id")
    media_url = media.get("source_url")
    if not media_id or not media_url:
        raise RuntimeError("WordPress did not return the uploaded image ID and URL")
    metadata = {
        "alt_text": image["alt_text"],
        "title": image["title"],
        "description": image["alt_text"],
    }
    request_json(SITE + f"/wp-json/wp/v2/media/{media_id}", metadata, wp_auth(), timeout=60)
    return media_id, media_url


def post_to_wordpress(article, publish_at):
    assert_no_quotations(article.get("title", ""), "WordPress title boundary")
    assert_no_quotations(article.get("excerpt", ""), "WordPress excerpt boundary")
    assert_no_quotations(article.get("html", ""), "WordPress content boundary")
    # Refresh the complete WordPress inventory immediately before any media or
    # post write, so posts/drafts added after the batch started are also checked.
    current_titles, _, current_history = existing_posts()
    duplicate_reason = duplicate_topic_reason(article, current_history)
    if duplicate_reason:
        raise RuntimeError("Final WordPress duplicate check rejected article: " + duplicate_reason)
    current_names = {normalized_article_name(title) for title in current_titles if normalized_article_name(title)}
    if normalized_article_name(article.get("title", "")) in current_names:
        raise RuntimeError("Final WordPress duplicate check rejected reused article title/name")
    status = "future" if publish_at else "draft"
    image_html = ""
    media_id = None
    if article.get("_image_bytes") and article.get("image"):
        media_id, media_url = upload_featured_image(article)
        image_html = (
            '<figure class="wp-block-image size-large">'
            f'<img src="{html.escape(media_url, quote=True)}" alt="{html.escape(article["image"]["alt_text"], quote=True)}" '
            f'title="{html.escape(article["image"]["title"], quote=True)}" loading="lazy" />'
            '</figure>\n'
        )
    payload = {
        "title": article["title"],
        "slug": article["slug"],
        "content": image_html + article["html"],
        "excerpt": article.get("excerpt", ""),
        "status": status,
    }
    if media_id:
        payload["featured_media"] = media_id
    if publish_at:
        # WordPress date_gmt avoids interpreting UTC as the site's local timezone.
        payload["date_gmt"] = publish_at.astimezone(dt.timezone.utc).isoformat(timespec="seconds")
    result = request_json(SITE + "/wp-json/wp/v2/posts", payload, wp_auth(), timeout=60)
    print(f"WordPress {status}: {result.get('link', result.get('id'))}")


def wordpress_write_test():
    """Upload a harmless test image and create one clearly labelled draft; never schedule or publish."""
    image_bytes = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p7sAAAAASUVORK5CYII="
    )
    filename = "saas-pricing-lab-permission-test.png"
    req = urllib.request.Request(
        SITE + "/wp-json/wp/v2/media",
        data=image_bytes,
        headers={**wp_auth(), "Content-Type": "image/png", "Content-Disposition": f'attachment; filename="{filename}"'},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as response:
            media = json.loads(response.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:1000]
        raise RuntimeError(f"Permission test media upload failed (HTTP {exc.code}): {detail}") from exc
    media_id, media_url = media.get("id"), media.get("source_url")
    if not media_id or not media_url:
        raise RuntimeError("WordPress did not return the test media ID and URL")
    print(f"TEST MEDIA UPLOAD SUCCESS: media_id={media_id}; url={media_url}")
    payload = {
        "title": "AUTOMATION PERMISSION TEST — SAFE TO DELETE",
        "slug": "automation-permission-test-" + str(int(time.time())),
        "content": "<p>Temporary technical test only. This draft verifies WordPress REST media upload, post creation, and featured-image assignment. It is not an article. Please delete this draft and its test image after verification. Do not publish.</p>",
        "status": "draft",
        "featured_media": media_id,
    }
    post = request_json(SITE + "/wp-json/wp/v2/posts", payload, wp_auth(), timeout=60)
    if not post.get("id"):
        raise RuntimeError("WordPress did not return the test draft ID")
    print(f"TEST DRAFT CREATION SUCCESS: post_id={post['id']}; status={post.get('status')}")
    print(f"TEST DRAFT LINK: {post.get('link', 'not returned')}")
    print("No article was generated. No post was scheduled or published.")
    print("Cleanup required: delete this test draft and its test media from WordPress.")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--schedule", action="store_true", help="Create future posts spaced by interval")
    parser.add_argument("--interval-hours", type=int, default=6)
    parser.add_argument("--auth-check-only", action="store_true", help="Verify WordPress credentials without generating or posting an article")
    parser.add_argument("--wp-write-test-only", action="store_true", help="Upload a test image and create one clearly labelled WordPress draft; never schedule or publish")
    parser.add_argument("--writing-only", action="store_true", help="Generate and verify one article without contacting WordPress")
    parser.add_argument("--inventory-count-only", action="store_true", help="Read WordPress article inventory and report the unique count without writing anything")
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
        image_bytes = article.pop("_image_bytes", b"")
        image = article.get("image")
        with open("article-test/article.json", "w", encoding="utf-8") as handle:
            json.dump(article, handle, ensure_ascii=False, indent=2)
        if image and image_bytes:
            with open("article-test/featured-image." + image["filename"].rsplit(".", 1)[-1], "wb") as handle:
                handle.write(image_bytes)
            image_status = "SEO image saved"
        else:
            image_status = "no image available; article retained without one"
        print(f"Writing-only test passed: {word_count(article['html'])} words; {len(article.get('sources', []))} verified sources; {image_status}.")
        print("Saved article-test/article.html and article-test/article.json. WordPress was not contacted.")
        return
    if not os.getenv("WP_USER") or not os.getenv("WP_APP_PASSWORD"):
        raise SystemExit("Missing existing WordPress username or application-password secret")
    if args.inventory_count_only:
        titles, latest_future, article_history = existing_posts()
        unique_keys = {
            (str(item.get("slug", "")).strip().lower() or str(item.get("title", "")).strip().casefold())
            for item in article_history
            if item.get("slug") or item.get("title")
        }
        print(f"INVENTORY_COUNT={len(unique_keys)}")
        print("Read-only inventory check complete. No article, media item, or post was created, changed, scheduled, or published.")
        return
    if args.wp_write_test_only:
        wordpress_write_test()
        return
    if args.auth_check_only:
        existing_posts()
        me = request_json(SITE + "/wp-json/wp/v2/users/me?context=edit", headers=wp_auth(), timeout=45)
        roles = me.get("roles", [])
        capabilities = me.get("capabilities") or {}
        required = ("read", "upload_files", "edit_posts", "publish_posts")
        print("WordPress authentication successful.")
        print("Authenticated roles: " + ", ".join(roles or ["not exposed"]))
        if capabilities:
            for capability in required:
                status = "GRANTED" if capabilities.get(capability) is True else "NOT GRANTED"
                print("Capability " + capability + ": " + status)
        else:
            print("WordPress REST did not expose the capability map; permission status remains unverified.")
        print("Read-only check complete. No article, media item, or post was created or scheduled.")
        return
    if not os.getenv("GEMINI_API_KEY"):
        raise SystemExit("Missing existing GEMINI_API_KEY secret")
    titles, latest_future, article_history = existing_posts()
    now = dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=15)
    if args.schedule and latest_future:
        now = max(now, latest_future + dt.timedelta(hours=args.interval_hours))
    made = 0
    for index in range(args.count):
        try:
            article = build_article(titles, article_history)
            when = now + dt.timedelta(hours=index * args.interval_hours) if args.schedule else None
            post_to_wordpress(article, when)
            titles.append(article["title"])
            article_history.append({
                "title": article.get("title", ""),
                "slug": article.get("slug", ""),
                "excerpt": article.get("excerpt", ""),
                "angles": [html.unescape(re.sub("<[^>]+>", "", heading)).strip() for heading in re.findall(r"(?is)<h[2-3]\b[^>]*>(.*?)</h[2-3]>", article.get("html", ""))][:8],
                "status": "future" if when else "draft",
            })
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
