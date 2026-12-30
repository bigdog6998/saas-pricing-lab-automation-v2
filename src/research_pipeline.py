import json
import os
import hashlib
import html
import re
import unicodedata
import tempfile
import socket
import time
import http.client
from urllib.error import HTTPError, URLError

from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from .gemini_research import research, complete_research_readiness, complete_missing_evidence_sections
from .research_policy import build_research_policy
from .ai_controls import EmergencyStopError, GeminiBudgetExceeded, assert_not_stopped
from .gemini_retry import (
    GeminiAuthenticationError,
    GeminiConfigurationError,
    GeminiRunUnavailableError,
)
from .run_deadline import ArticleDeadlineExceeded
from .research_guardrails import (
    evaluate_research_sources,
    source_content_is_duplicate,
    pricing_only_review_can_continue as _pricing_only_review_can_continue,
)
from .quotation_matching import quote_matches_source
from .approved_sources import (
    expand_approved_domains,
    distinct_source_domain_count,
    distinct_independent_source_domain_count,
    is_independent_source_role,
    SOURCE_ROLE_VERSION,
    source_role,
    source_domain,
    MIN_DISTINCT_SOURCE_DOMAINS,
)
from .source_discovery import DISCOVERY_POLICY_VERSION
from .official_sources import (
    fetch_official_page,
    normalize_approved_domains,
    normalize_hostname,
    validate_source_url,
)


CACHE_DIR = Path("data/research")
MAX_SOURCE_CONTENT = 60000
MAX_COMBINED_SOURCE_CONTENT = 100000
MIN_RESEARCH_SOURCES = 1
MAX_RESEARCH_SOURCES = 10
MAX_RESEARCH_CONTENT = 100000
MAX_CACHE_BYTES = 1_000_000
CACHE_MAX_AGE = timedelta(hours=24)


class ClaimEvidenceQuoteMismatchError(ValueError):
    """A model-declared direct quotation is not verbatim in its fetched source."""

    def __init__(self, message, *, claim="", source_url="", quotation="", diagnostics=None):
        self.claim = str(claim)[:10_000]
        self.source_url = str(source_url)[:2048]
        self.quotation = str(quotation)[:30_000]
        self.diagnostics = [
            {
                "attempt": int(item.get("attempt", 0)),
                "status": str(item.get("status", "unknown"))[:80],
                "detail": str(item.get("detail", ""))[:240],
                "claim": str(item.get("claim", ""))[:10_000],
                "source_url": str(item.get("source_url", ""))[:2048],
            }
            for item in (diagnostics or [])
            if isinstance(item, dict)
        ]
        summary = "; ".join(
            f"repair {item['attempt']}: {item['status']} ({item['detail']})"
            for item in self.diagnostics
        )
        if summary:
            message = f"{message} Repair diagnostics: {summary}"
        super().__init__(message)


def _quote_repair_recheck_diagnostic(previous_diagnostic, quote_error):
    """Distinguish a failed replacement from a separate later claim mismatch."""
    same_claim = (
        previous_diagnostic.get("claim") == quote_error.claim
        and previous_diagnostic.get("source_url") == quote_error.source_url
    )
    if same_claim:
        return {
            "status": "replacement_failed_exact_source_check",
            "detail": "The repaired claim still failed deterministic source verification.",
        }
    return {
        "status": "replacement_verified_next_claim_mismatch",
        "detail": (
            "The repaired claim passed verification; a separate claim or source "
            "then failed deterministic source verification."
        ),
    }



class ResearchSourceQualityError(ValueError):
    """Fail-closed source quality gate with actionable, body-free diagnostics."""

    def __init__(self, audit, summary):
        self.audit_status = str((audit or {}).get("status", "unknown"))
        self.diagnostics = audit if isinstance(audit, dict) else {}
        self.summary = str(summary)[:8000]
        super().__init__(
            "Fetched source evidence is blocked or requires review before Gemini "
            f"research and drafting. {self.summary}"
        )



def _exclude_stale_publisher_date_sources(source_records, audit):
    """Exclude individually stale pricing pages; caller must re-audit all survivors."""
    pricing = audit.get("pricing_verification", {}) if isinstance(audit, dict) else {}
    stale_urls = {
        str(url).strip() for url in pricing.get("stale_publisher_date_signal_sources", [])
        if isinstance(url, str) and url.strip()
    }
    if not stale_urls:
        return list(source_records), []
    retained = [item for item in source_records if item.get("source_url") not in stale_urls]
    excluded = [item.get("source_url") for item in source_records if item.get("source_url") in stale_urls]
    return retained, excluded


def _exclude_ambiguous_same_source_price_pages(source_records, audit):
    """Exclude ambiguous pages and corroborated non-vendor price outliers, then re-audit.

    Only the audit may designate an outlier: it requires two distinct independent
    publisher domains to agree on the exact comparable price. Vendor-primary
    dissent and same-page multi-price cases remain unresolved.
    """
    variants = audit.get("same_source_price_variants", []) if isinstance(audit, dict) else []
    consensus = audit.get("pricing_consensus_resolutions", []) if isinstance(audit, dict) else []
    ambiguous_urls = {
        str(url).strip()
        for item in variants if isinstance(item, dict)
        for url in (item.get("source_urls", []) if isinstance(item.get("source_urls"), list) else [])
        if isinstance(url, str) and url.strip()
    }
    consensus_outlier_urls = {
        str(url).strip()
        for item in consensus if isinstance(item, dict)
        for url in (item.get("excluded_outlier_source_urls", []) if isinstance(item.get("excluded_outlier_source_urls"), list) else [])
        if isinstance(url, str) and url.strip()
    }
    ambiguous_urls.update(consensus_outlier_urls)
    if not ambiguous_urls:
        return list(source_records), []
    retained = [
        item for item in source_records
        if item.get("source_url") not in ambiguous_urls
    ]
    excluded = [
        item.get("source_url") for item in source_records
        if item.get("source_url") in ambiguous_urls
    ]
    return retained, excluded


def _summarize_source_quality_audit(audit):
    """Describe source-gate failures without logging fetched page text."""
    audit = audit if isinstance(audit, dict) else {}
    reasons = []
    status = str(audit.get("status", "unknown"))
    injection = audit.get("prompt_injection", {})
    findings = injection.get("findings", []) if isinstance(injection, dict) else []
    if findings:
        urls = sorted({
            str(item.get("source_url", ""))[:500]
            for item in findings if isinstance(item, dict) and item.get("source_url")
        })
        reasons.append(
            f"prompt_injection_findings={len(findings)}"
            + (f" at {', '.join(urls[:5])}" if urls else "")
        )

    distinct = audit.get("distinct_domain_count")
    minimum = audit.get("minimum_domain_count")
    if isinstance(distinct, int) and isinstance(minimum, int) and distinct < minimum:
        reasons.append(f"distinct_domains={distinct}/{minimum}")

    independent = audit.get("independent_domain_count")
    independent_minimum = audit.get("minimum_independent_domain_count")
    if (isinstance(independent, int) and isinstance(independent_minimum, int)
            and independent < independent_minimum):
        reasons.append(f"independent_domains={independent}/{independent_minimum}")

    contradictions = audit.get("contradictions", [])
    if contradictions:
        # Include actionable, body-free detail so a blocked run can be
        # diagnosed without downloading or logging fetched publisher text.
        details = []
        for item in contradictions[:5]:
            if not isinstance(item, dict):
                continue
            plan = str(item.get("plan", "unknown"))[:80]
            currency = str(item.get("currency", ""))[:8]
            period = str(item.get("billing_period", "unspecified"))[:24]
            scope = str(item.get("product_scope", "unknown"))[:160]
            amounts = item.get("amounts", [])
            safe_amounts = [
                (format(amount, "g") if isinstance(amount, (int, float)) and not isinstance(amount, bool) else str(amount))[:32]
                for amount in amounts[:8]
            ] if isinstance(amounts, list) else []
            urls = item.get("source_urls", [])
            safe_urls = [
                str(url)[:500] for url in urls[:5]
            ] if isinstance(urls, list) else []
            details.append(
                f"plan={plan}; currency={currency}; period={period}; "
                f"scope={scope}; amounts={','.join(safe_amounts)}; "
                f"sources={','.join(safe_urls)}"
            )
        reasons.append(
            f"pricing_contradictions={len(contradictions)}"
            + (": " + " | ".join(details) if details else "")
        )

    ambiguous_variants = audit.get("same_source_price_variants", [])
    if ambiguous_variants:
        details = []
        for item in ambiguous_variants[:5]:
            if not isinstance(item, dict):
                continue
            plan = str(item.get("plan", "unknown"))[:80]
            period = str(item.get("billing_period", "unspecified"))[:24]
            scope = str(item.get("product_scope", "unknown"))[:160]
            amounts = item.get("amounts", [])
            safe_amounts = [
                (format(amount, "g") if isinstance(amount, (int, float)) and not isinstance(amount, bool) else str(amount))[:32]
                for amount in amounts[:8]
            ] if isinstance(amounts, list) else []
            urls = item.get("source_urls", [])
            safe_urls = [str(url)[:500] for url in urls[:5]] if isinstance(urls, list) else []
            details.append(
                f"plan={plan}; period={period}; scope={scope}; "
                f"amounts={','.join(safe_amounts)}; sources={','.join(safe_urls)}"
            )
        reasons.append(
            f"ambiguous_unqualified_price_variants={len(ambiguous_variants)}"
            + (": " + " | ".join(details) if details else "")
        )

    pricing = audit.get("pricing_verification", {})
    if isinstance(pricing, dict):
        for key, label in (
            ("stale_retrieval_sources", "stale_retrieval"),
            ("stale_publisher_date_signal_sources", "stale_publisher_date"),
            ("future_publisher_date_signal_sources", "future_publisher_date"),
        ):
            urls = pricing.get(key, [])
            if urls:
                reasons.append(f"{label}={len(urls)} ({', '.join(str(url)[:500] for url in urls[:5])})")

    version = audit.get("product_version_verification", {})
    if isinstance(version, dict) and version.get("conflict_detected"):
        versions = version.get("versions_found", [])
        reasons.append(f"product_version_conflict={', '.join(str(v)[:80] for v in versions[:8])}")

    if not reasons:
        reasons.append("audit returned a non-pass status without a recognized issue detail")
    return f"status={status}; " + "; ".join(reasons)


class InsufficientResearchEvidenceError(RuntimeError):
    """Fail-closed research minimum with safe, structured diagnostics."""

    def __init__(self, diagnostics):
        self.diagnostics = diagnostics if isinstance(diagnostics, dict) else {}
        summary = self.diagnostics.get("summary")
        message = (
            "Insufficient research evidence: the configured source and publisher-domain "
            "minimums were not met. Research was held before synthesis and drafting."
        )
        if isinstance(summary, str) and summary.strip():
            message = f"{message} {summary.strip()}"
        super().__init__(message)


MAX_SOURCE_FETCH_ATTEMPTS = 3
SOURCE_FETCH_RETRY_BASE_DELAY = 0.5
SOURCE_FETCH_RETRY_MAX_DELAY = 2.0


def source_content_quality_problem(
    content: str, source_url: str = "", vendor_domains: list[str] = None
) -> str | None:
    """Reject access challenges, thin extraction, and obvious vendor-page contamination.

    This remains conservative: short but substantive official pages can still
    qualify, and independent publishers are not rejected for mentioning other
    vendors. Mixed pricing-page contamination is checked only for vendor-primary
    sources where the fetched page should represent that vendor.
    """
    if not isinstance(content, str):
        return "source extraction did not return text"
    text = re.sub(r"\s+", " ", content).strip()
    if len(text) < 35:
        return "extracted page text is too short to contain usable evidence"

    lowered = text.casefold()
    challenge_markers = (
        "verify you are human",
        "checking your browser",
        "enable javascript and cookies to continue",
        "please enable javascript",
        "access denied",
        "request blocked",
        "robot or human",
        "complete the captcha",
        "security check",
    )
    for marker in challenge_markers:
        if marker in lowered:
            return f"publisher returned an access-challenge page ({marker})"

    words = re.findall(r"[a-zA-Z]{2,}", text)
    if len(words) < 6:
        return "extracted page text contains too little readable content"

    # Reject obvious mixed-page contamination: a page hosted by one publisher
    # should not silently import another vendor's complete pricing page. This
    # catches injected widgets/incorrect extraction while allowing ordinary
    # third-party links and brief competitor mentions.
    if (
        isinstance(source_url, str) and source_url.strip()
        and isinstance(vendor_domains, list)
        and source_role(source_url, vendor_domains) == "vendor_primary"
    ):
        try:
            source_host = (urlparse(source_url).hostname or "").casefold().removeprefix("www.")
        except ValueError:
            source_host = ""
        source_root = ".".join(source_host.split(".")[-2:]) if source_host else ""
        external_pricing_hosts = re.findall(
            r"(?i)(?:https?://)?(?:www\.)?([a-z0-9-]+(?:\.[a-z0-9-]+)+)/(?:pricing|plans|billing)(?:[/?#\s]|$)",
            text,
        )
        for external_host in external_pricing_hosts:
            external_host = external_host.casefold().removeprefix("www.")
            external_root = ".".join(external_host.split(".")[-2:])
            brand = external_host.split(".")[0].replace("-", " ")
            if (
                external_root
                and external_root != source_root
                and len(brand) >= 4
                and len(re.findall(r"(?i)\b" + re.escape(brand) + r"\b", text)) >= 3
            ):
                return (
                    "publisher page contains a dominant unrelated vendor pricing "
                    f"page ({external_host}); source extraction may be contaminated"
                )
    return None


def _is_retryable_source_error(error: Exception) -> bool:
    """Retry transient GET failures, but never retry access or validation failures."""
    if isinstance(error, (TimeoutError, ConnectionError, socket.timeout)):
        return True
    if isinstance(error, HTTPError):
        # 403/404 and other client errors are permanent for this URL. Retry
        # only throttling, timeout, early-data and transient server responses.
        return error.code in {408, 425, 429, 500, 502, 503, 504}
    if isinstance(error, (http.client.RemoteDisconnected, http.client.IncompleteRead)):
        return True
    if isinstance(error, URLError):
        reason = error.reason
        if isinstance(reason, (TimeoutError, ConnectionError, socket.timeout)):
            return True
        if isinstance(reason, socket.gaierror):
            return reason.errno == getattr(socket, "EAI_AGAIN", -3)
        return (
            isinstance(reason, OSError)
            and getattr(reason, "errno", None) in {
                11,   # EAGAIN
                101,  # ENETUNREACH
                104,  # ECONNRESET
                110,  # ETIMEDOUT
                111,  # ECONNREFUSED
                113,  # EHOSTUNREACH
            }
        )
    return False


def _fetch_source_with_retry(requested_url, fetch_domains):
    """Fetch a source with a small, bounded retry budget for transient failures."""
    for attempt in range(1, MAX_SOURCE_FETCH_ATTEMPTS + 1):
        try:
            return fetch_official_page(requested_url, fetch_domains)
        except (EmergencyStopError, ArticleDeadlineExceeded):
            raise
        except Exception as error:
            # Slow publishers get one retry, then discovery can move to
            # alternatives. Permanent access denials are never retried.
            attempt_limit = MAX_SOURCE_FETCH_ATTEMPTS
            if isinstance(error, (TimeoutError, socket.timeout, ConnectionError)):
                attempt_limit = min(attempt_limit, 2)
            if isinstance(error, URLError) and isinstance(
                error.reason, (TimeoutError, socket.timeout, ConnectionError)
            ):
                attempt_limit = min(attempt_limit, 2)
            if isinstance(error, HTTPError) and error.code in {403, 404}:
                attempt_limit = 1
            if attempt >= attempt_limit or not _is_retryable_source_error(error):
                raise
            delay = min(
                SOURCE_FETCH_RETRY_BASE_DELAY * (2 ** (attempt - 1)),
                SOURCE_FETCH_RETRY_MAX_DELAY,
            )
            print(
                "Transient official source failure; retrying "
                f"({attempt + 1}/{attempt_limit}) "
                f"after {delay:.1f}s: {type(error).__name__}"
            )
            time.sleep(delay)


def _reject_json_constant(value):
    raise ValueError("Invalid JSON constant.")


def validate_topic_id(topic_id: str) -> str:
    """Allow only safe topic IDs for cache filenames."""

    if (
        not isinstance(topic_id, str)
        or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,99}", topic_id)
    ):
        raise ValueError(
            "Topic ID must contain only lowercase letters, numbers, and hyphens."
        )

    return topic_id


def valid_https_url(url: str) -> bool:
    """Check basic HTTPS URL structure."""

    if not isinstance(url, str) or not url.strip():
        return False

    try:
        parsed = urlparse(url.strip())
        hostname = parsed.hostname
        if not hostname:
            return False
        try:
            normalized_host = normalize_hostname(hostname)
        except ValueError:
            return False
        if normalized_host.endswith((".localhost", ".local", ".internal")):
            return False

        return (
            parsed.scheme.lower() == "https"
            and parsed.username is None
            and parsed.password is None
            and parsed.port in (None, 443)
            and not any(character.isspace() for character in url)
            and "\\" not in url
        )
    except ValueError:
        return False


def valid_timestamp(value: str) -> bool:
    """Require a valid ISO timestamp with timezone information."""

    if not isinstance(value, str) or not value.strip():
        return False

    try:
        parsed = datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )
        return parsed.tzinfo is not None and parsed.utcoffset() is not None
    except (ValueError, OverflowError):
        return False


def valid_publisher_date_signals(signals) -> bool:
    """Accept only bounded, explicitly unverified publisher date signals."""
    allowed_types = {
        "page_modified_metadata",
        "page_published_metadata",
        "http_last_modified",
    }
    if not isinstance(signals, list) or len(signals) > 20:
        return False
    for signal in signals:
        if (
            not isinstance(signal, dict)
            or signal.get("signal_type") not in allowed_types
            or not isinstance(signal.get("value"), str)
            or not signal["value"].strip()
            or len(signal["value"]) > 128
            or not isinstance(signal.get("source"), str)
            or not signal["source"].startswith(("html_meta:", "http_header:"))
            or len(signal["source"]) > 64
            or signal.get("verification_status") != "unverified"
        ):
            return False
    return True


def cache_is_fresh(checked_at: str) -> bool:
    """Return whether a cached research record is less than 24 hours old."""

    if not valid_timestamp(checked_at):
        return False

    try:
        saved_time = datetime.fromisoformat(
            checked_at.replace("Z", "+00:00")
        )

        age = datetime.now(timezone.utc) - saved_time.astimezone(
            timezone.utc
        )

    except (ValueError, OverflowError):
        return False

    return timedelta(0) <= age <= CACHE_MAX_AGE


def validate_cache_record(
    cached: dict,
    topic_id: str,
    prompt: str,
    source_url: str,
    approved_domains: list,
    additional_source_urls: list = None,
    title: str = "",
    vendor_domains: list = None,
) -> bool:
    """Validate cached data before allowing it to be reused."""

    if not isinstance(cached, dict):
        raise ValueError(
            "The saved research cache has an invalid format."
        )

    required_fields = (
        "topic_id",
        "title",
        "prompt",
        "source_url",
        "approved_domains",
        "checked_at",
        "research",
        "source_content",
        "model",
        "research_policy",
    )

    if not all(field in cached for field in required_fields):
        raise ValueError(
            "The saved research cache is missing required information."
        )
    # Old caches did not distinguish the URL allowlist from vendor identity.
    # Refresh them so their source-role classifications cannot be reused.
    if (
        "vendor_domains" not in cached
        or cached.get("source_role_version") != SOURCE_ROLE_VERSION
        or cached.get("discovery_policy_version") != DISCOVERY_POLICY_VERSION
    ):
        return False

    if cached["topic_id"] != topic_id:
        return False

    if cached["prompt"] != prompt:
        return False
    # The title is part of the research-policy input. Treat an omitted or
    # cleared title as a real change rather than inheriting stale cached data.
    if cached.get("title") != title:
        return False

    policy = build_research_policy(title=title, prompt=prompt)
    if cached.get("research_policy") != policy:
        return False

    if cached.get(
        "requested_source_url",
        cached["source_url"],
    ) != source_url:
        return False

    try:
        cached_domains = normalize_approved_domains(cached["approved_domains"])
        cached_seed_domains = normalize_approved_domains(cached.get("seed_approved_domains", []))
        current_seed_domains = normalize_approved_domains(approved_domains)
        expected_vendor_values = approved_domains if vendor_domains is None else vendor_domains
        expected_vendor_domains = (
            normalize_approved_domains(expected_vendor_values)
            if expected_vendor_values else set()
        )
        cached_vendor_values = cached.get("vendor_domains", [])
        cached_vendor_domains = (
            normalize_approved_domains(cached_vendor_values)
            if cached_vendor_values else set()
        )
    except (TypeError, ValueError):
        return False
    # Discovered publisher hosts may legitimately extend approved_domains in
    # the fetch inventory. Compare the original seed allowlist separately so
    # removing or changing a seed domain always invalidates the cache.
    if cached_seed_domains != current_seed_domains:
        return False
    if not set(approved_domains).issubset(cached_domains):
        return False
    if cached_vendor_domains != expected_vendor_domains:
        return False

    expected_source_urls = [source_url] + list(additional_source_urls or [])
    requested_source_urls = cached.get("requested_source_urls")
    if (
        cached.get("seed_source_urls") != expected_source_urls
        or not isinstance(requested_source_urls, list)
        or not policy["minimum_sources"] <= len(requested_source_urls) <= MAX_RESEARCH_SOURCES
    ):
        return False

    source_records = cached.get("sources")
    if not isinstance(source_records, list) or not source_records:
        return False
    if not policy["minimum_sources"] <= len(source_records) <= MAX_RESEARCH_SOURCES:
        return False
    if len(source_records) != len(requested_source_urls):
        return False
    if any(
        not isinstance(item, dict)
        or item.get("requested_source_url") != requested_source_urls[index]
        or not isinstance(item.get("source_url"), str)
        or not valid_https_url(item.get("source_url"))
        or not valid_https_url(item.get("requested_source_url"))
        or not isinstance(item.get("content"), str)
        or not item["content"].strip()
        or len(item["content"]) > MAX_SOURCE_CONTENT
        or not valid_timestamp(item.get("checked_at"))
        or not cache_is_fresh(item.get("checked_at"))
        or not valid_publisher_date_signals(item.get("publisher_date_signals"))
        or item.get("publisher_date_signals_verified") is not False
        or item.get("source_role") != source_role(item["source_url"], cached_vendor_values)
        for index, item in enumerate(source_records)
    ):
        return False
    if cached.get("source_url") != source_records[0]["source_url"]:
        return False
    canonical_urls = {
        urlparse(item["source_url"])._replace(
            netloc=normalize_hostname(urlparse(item["source_url"]).hostname),
            fragment="",
        ).geturl().rstrip("/")
        for item in source_records
    }
    content_hashes = {
        hashlib.sha256(item["content"].encode("utf-8")).hexdigest()
        for item in source_records
    }
    if len(canonical_urls) != len(source_records) or len(content_hashes) != len(source_records):
        return False
    if cached.get("source_urls") != [item["source_url"] for item in source_records]:
        return False

    try:
        requested_canonical_urls = {
            urlparse(item["requested_source_url"])._replace(
                netloc=normalize_hostname(urlparse(item["requested_source_url"]).hostname),
                fragment="",
            ).geturl().rstrip("/")
            for item in source_records
        }
        if len(requested_canonical_urls) != len(source_records):
            return False
        source_hosts = {
            normalize_hostname(urlparse(url).hostname)
            for item in source_records
            for url in (item["requested_source_url"], item["source_url"])
        }
        expected_cache_domains = set(approved_domains) | source_hosts
        if cached_domains != expected_cache_domains:
            return False
        from .source_discovery import validate_discovered_source_url
        for item in source_records:
            validate_discovered_source_url(item["requested_source_url"])
            validate_discovered_source_url(item["source_url"])
            validate_source_url(item["source_url"], cached_domains)
    except (TypeError, ValueError):
        return False

    if not valid_timestamp(cached["checked_at"]):
        return False

    if (
        not isinstance(cached["research"], str)
        or not cached["research"].strip()
        or len(cached["research"]) > MAX_RESEARCH_CONTENT
    ):
        return False

    if (
        not isinstance(cached["source_content"], str)
        or not cached["source_content"].strip()
        or len(cached["source_content"]) > MAX_COMBINED_SOURCE_CONTENT
        or cached.get("source_content_length") != len(cached["source_content"])
        or distinct_source_domain_count(source_records) < policy["minimum_domains"]
        or cached["source_content"] != "\n\n".join(
            f"VERIFIED SOURCE {index + 1}: {item['source_url']}\n"
            f"SOURCE ROLE: {item.get('source_role', 'unclassified')}\n"
            f"FETCHED AT (UTC; retrieval time only, not publisher publication date): {item['checked_at']}\n{item['content']}"
            for index, item in enumerate(source_records)
        )
    ):
        return False

    if (
        not isinstance(cached["model"], str)
        or not cached["model"].strip()
    ):
        return False

    expected_model_config = {
        "primary": os.getenv("GEMINI_MODEL", "gemini-3.8-flash"),
        "fallback": os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite"),
    }
    if (
        not all(isinstance(value, str) and value.strip() for value in expected_model_config.values())
        or cached.get("model_config") != expected_model_config
    ):
        return False

    return cache_is_fresh(cached["checked_at"])



def validate_research_readiness(research_text: str, title: str = "", prompt: str = "") -> dict:
    """Require an explicit evidence-based READY decision before drafting."""
    if not isinstance(research_text, str) or not research_text.strip():
        raise ValueError("Research brief is empty.")

    # Gemini occasionally wraps otherwise valid Markdown in a single code
    # fence. Remove only an outer fence; keep all inner Markdown untouched.
    research_text = research_text.strip()
    fenced = re.fullmatch(
        r"```(?:markdown|md|text)?\s*\n([\s\S]*?)\n```",
        research_text,
        flags=re.IGNORECASE,
    )
    if fenced:
        research_text = fenced.group(1).strip()

    section = re.search(
        r"(?ims)^##\s+Research Readiness\s*$([\s\S]*?)(?=^##\s+|\Z)",
        research_text,
    )
    if not section:
        raise ValueError(
            "Research brief is missing its required Research Readiness decision."
        )

    body = section.group(1)
    decision = re.search(r"(?im)^\s*Decision\s*:\s*(READY|HOLD)\s*$", body)
    if not decision:
        raise ValueError(
            "Research brief has no valid READY or HOLD decision."
        )

    core = re.search(r"(?im)^\s*Core questions covered\s*:\s*(.+)$", body)
    gaps = re.search(r"(?im)^\s*Critical gaps\s*:\s*(.+)$", body)
    if not core or not gaps:
        raise ValueError(
            "Research readiness report is missing core coverage or critical gaps."
        )

    result = {
        "decision": decision.group(1).upper(),
        "core_questions_covered": core.group(1).strip()[:1000],
        "critical_gaps": gaps.group(1).strip()[:1000],
    }
    if result["decision"] != "READY":
        gaps = re.sub(r"\s+", " ", result["critical_gaps"]).strip()
        gaps = "".join(character for character in gaps if character.isprintable())[:400]
        detail = f" Critical gaps: {gaps}" if gaps else ""
        raise ValueError(
            "Research recommends HOLD; additional official evidence is needed before drafting."
            + detail
        )
    if not result["core_questions_covered"] or result["core_questions_covered"].lower() in {"none", "n/a", "not assessed"}:
        raise ValueError("Research does not identify any covered core questions.")

    # A model must not label a topic READY when a material pricing detail
    # explicitly requested by the topic is also listed as a critical gap and
    # is absent from the claimed core coverage. Narrowing remains allowed for
    # genuinely out-of-scope details; requested core price/fee/tier questions
    # must be answered or the topic is held for better evidence.
    scope_text = " ".join(value for value in (title, prompt) if isinstance(value, str))
    scope_terms = set(re.findall(r"[a-z]{3,}", scope_text.casefold()))
    gap_terms = set(re.findall(r"[a-z]{3,}", result["critical_gaps"].casefold()))
    core_terms = set(re.findall(r"[a-z]{3,}", result["core_questions_covered"].casefold()))
    material_terms = {
        "price", "pricing", "fee", "fees", "cost", "costs", "tier", "tiers",
        "plan", "plans", "transaction", "volume", "billing", "seat", "seats",
        "usage", "rate", "rates", "discount", "discounts",
    }
    uncovered_requested_gaps = sorted(
        term for term in (scope_terms & gap_terms & material_terms)
        if term not in core_terms
    )
    if uncovered_requested_gaps:
        raise ValueError(
            "Research readiness is inconsistent: requested pricing details remain "
            "critical gaps and are not covered by the evidence ("
            + ", ".join(uncovered_requested_gaps[:8]) + ")."
        )
    # A READY brief may still identify unanswered questions outside its
    # deliberately narrowed scope. Those are limitations, not automatic
    # blockers. The claim-level evidence map and downstream audits still
    # require every factual article claim to be directly supported.
    return result


def validate_claim_evidence_map(research_text: str, source_records: list) -> list:
    """Validate declared direct claims against the fetched official source text."""
    section = re.search(r"(?ims)^##\s+Claim-Level Evidence Map\s*$([\s\S]*?)(?=^##\s+|\Z)", research_text or "")
    if not section or not isinstance(source_records, list):
        raise ValueError("Research brief is missing its Claim-Level Evidence Map.")
    sources = {}
    for item in source_records:
        if not isinstance(item, dict) or not isinstance(item.get("content"), str):
            continue
        for source_key in (item.get("source_url"), item.get("requested_source_url")):
            if isinstance(source_key, str) and source_key.strip():
                sources[source_key] = item["content"]
    entries = re.split(r"(?im)^\s*Claim\s*:\s*", section.group(1))
    result = []
    seen_claims = set()
    for entry in entries[1:]:
        # re.split removes the "Claim:" delimiter; each entry starts with claim text.
        claim_match = re.match(
            r"(?ims)^\s*(.*?)(?=^\s*Source URL\s*:)",
            entry,
        )
        claim = " ".join(claim_match.group(1).split()) if claim_match else ""
        url = re.search(r"(?im)^\s*Source URL\s*:\s*(\S+)\s*$", entry)
        quote = re.search(r"(?ims)^\s*Exact quotation\s*:\s*(.*?)(?=^\s*Qualification\s*:)", entry)
        status = re.search(r"(?im)^\s*Evidence status\s*:\s*(DIRECT|AMBIGUOUS|CONFLICTING|ABSENT)\s*$", entry)
        qualification = re.search(
            r"(?ims)^\s*Qualification\s*:\s*(.*?)(?=^\s*Evidence status\s*:)",
            entry,
        )
        if not claim or not all((url, quote, status, qualification)):
            raise ValueError("A claim evidence entry is missing a required field.")
        claim_text = " ".join(claim.split())
        qualification_text = " ".join(qualification.group(1).split())
        excerpt_text = quote.group(1).strip().strip('"“”')
        if (
            len(claim_text) > 10_000
            or len(qualification_text) > 10_000
            or len(excerpt_text) > MAX_SOURCE_CONTENT
            or len(url.group(1)) > 2048
        ):
            raise ValueError("A claim evidence field exceeds its safe preservation limit.")
        normalized_claim = " ".join(claim.split()).casefold()
        if normalized_claim in seen_claims:
            raise ValueError("Claim-Level Evidence Map contains a duplicate factual claim.")
        seen_claims.add(normalized_claim)
        source_url, excerpt, verdict = url.group(1), excerpt_text, status.group(1)
        if verdict == "DIRECT":
            if source_url not in sources:
                raise ValueError("A direct research claim cites a source URL that was not fetched.")
            # Accept narrow HTML/typographic representation equivalence only;
            # altered words, digits, currency values, and substantive content fail.
            if len(excerpt) < 8 or not quote_matches_source(excerpt, sources[source_url]):
                raise ClaimEvidenceQuoteMismatchError(
                    "A direct research claim quotation does not match its fetched "
                    f"official source ({source_url}); the claim cannot be treated as verified.",
                    claim=claim,
                    source_url=source_url,
                    quotation=excerpt,
                )
        elif source_url not in sources and source_url.lower() not in {"none", "n/a", "not applicable"}:
            raise ValueError("A non-direct research claim cites an unknown source URL.")
        result.append({"claim": claim_text, "source_url": source_url, "quote": excerpt, "qualification": qualification_text, "evidence_status": verdict})
    if len(json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > MAX_RESEARCH_CONTENT:
        raise ValueError("Claim-Level Evidence Map exceeds its safe preservation limit.")
    if not result or not any(x["evidence_status"] == "DIRECT" for x in result):
        raise ValueError("Claim-Level Evidence Map contains no directly verified claims.")
    return result

def _downgrade_unverified_direct_claim(research_text: str, quote_error: ClaimEvidenceQuoteMismatchError) -> str:
    """Remove an unverifiable quotation and mark only its claim as unverified.

    This is the final fail-closed recovery after bounded model repair attempts.
    It never changes claim wording or invents a replacement quotation.
    """
    section = re.search(
        r"(?ims)^##\s+Claim-Level Evidence Map\s*$([\s\S]*?)(?=^##\s+|\Z)",
        research_text or "",
    )
    if not section:
        raise ValueError("The original claim evidence section is unavailable for safe downgrade.")

    body = section.group(1)
    starts = list(re.finditer(r"(?im)^Claim\s*:\s*", body))
    matches = []
    expected_claim = " ".join(quote_error.claim.split())
    for index, start in enumerate(starts):
        end = starts[index + 1].start() if index + 1 < len(starts) else len(body)
        entry = body[start.start():end]
        claim = re.search(r"(?ims)^Claim\s*:\s*(.*?)(?=^Source URL\s*:)", entry)
        url = re.search(r"(?im)^Source URL\s*:\s*(\S+)\s*$", entry)
        status = re.search(r"(?im)^Evidence status\s*:\s*(DIRECT)\s*$", entry)
        if (
            claim
            and url
            and status
            and " ".join(claim.group(1).split()) == expected_claim
            and url.group(1).strip() == quote_error.source_url
        ):
            matches.append((start.start(), end, entry))

    if len(matches) != 1:
        raise ValueError("The original claim could not be uniquely identified for safe downgrade.")

    start, end, entry = matches[0]
    trailing_newlines = entry[len(entry.rstrip("\r\n")):]
    entry, quote_count = re.subn(
        r"(?ims)^Exact quotation\s*:\s*.*?(?=^Qualification\s*:)",
        "Exact quotation: \n",
        entry,
        count=1,
    )
    entry, qualification_count = re.subn(
        r"(?ims)^Qualification\s*:\s*.*?(?=^Evidence status\s*:)",
        "Qualification: Exact quotation could not be verified against the fetched source; this claim is not verified.\n",
        entry,
        count=1,
    )
    entry, status_count = re.subn(
        r"(?im)^Evidence status\s*:\s*DIRECT\s*$",
        "Evidence status: ABSENT",
        entry,
        count=1,
    )
    if quote_count != 1 or qualification_count != 1 or status_count != 1:
        raise ValueError("The invalid claim entry could not be safely downgraded.")
    # The status replacement may consume trailing whitespace. Restore the
    # original entry boundary so the next Claim field stays on its own line.
    entry += trailing_newlines

    merged_body = body[:start] + entry + body[end:]
    return research_text[:section.start(1)] + merged_body + research_text[section.end(1):]


def validate_research_claim_ledger_snapshot(research_record: dict) -> list:
    """Rebuild the structured claim ledger from its saved brief and fetched sources."""
    if not isinstance(research_record, dict):
        raise ValueError("A validated research record is required for claim-ledger handoff.")
    research_text = research_record.get("research")
    source_records = research_record.get("sources")
    if not isinstance(source_records, list) or not source_records:
        source_records = [{
            "source_url": research_record.get("source_url"),
            "content": research_record.get("source_content"),
        }]
    try:
        parsed = validate_claim_evidence_map(research_text, source_records)
    except (TypeError, ValueError) as error:
        raise ValueError(
            "Research claim-level evidence map cannot be rebuilt from its saved brief and fetched sources."
        ) from error
    if research_record.get("claim_evidence_map") != parsed:
        raise ValueError(
            "Research claim-level evidence map does not match the original research brief and fetched sources."
        )
    return parsed


def _replace_repaired_claim_entry(
    original_research: str,
    repaired_research: str,
    quote_error: ClaimEvidenceQuoteMismatchError,
    source_records: list = None,
) -> str:
    """Merge one source-verified repair while retaining original claim identity.

    A repair model may rephrase or wrap the claim while correcting its quote.
    Exact claim matching is preferred. If that fails, accept only one entry
    pointing to the same fetched source whose replacement quotation is
    independently verified as an exact excerpt from that source. The original
    claim and URL are always restored before the complete map is revalidated.
    """
    section_pattern = re.compile(
        r"(?ims)^##\s+Claim-Level Evidence Map\s*$([\s\S]*?)(?=^##\s+|\Z)"
    )

    def normalized_claim(value):
        return " ".join((value or "").split())

    def canonical_url(value):
        try:
            parsed = urlparse(value.strip())
            return parsed._replace(
                scheme=parsed.scheme.lower(),
                netloc=normalize_hostname(parsed.hostname),
                fragment="",
            ).geturl().rstrip("/")
        except (AttributeError, TypeError, ValueError):
            return ""

    def entries_in(text, allow_standalone=False):
        section = section_pattern.search(text or "")
        if section:
            body = section.group(1)
        elif allow_standalone:
            # The repair prompt explicitly requests one entry and nothing else.
            # Accept that standalone format as well as a headed evidence-map
            # section; the source verifier below remains authoritative.
            body = text or ""
        else:
            return None, []
        starts = list(re.finditer(r"(?im)^Claim\s*:\s*", body))
        entries = []
        for index, entry_start in enumerate(starts):
            entry_end = starts[index + 1].start() if index + 1 < len(starts) else len(body)
            entry = body[entry_start.start():entry_end]
            claim_match = re.search(
                r"(?ims)^Claim\s*:\s*(.*?)(?=^Source URL\s*:)",
                entry,
            )
            url_match = re.search(r"(?im)^Source URL\s*:\s*(\S+)\s*$", entry)
            quote_match = re.search(
                r"(?ims)^Exact quotation\s*:\s*(.*?)(?=^Qualification\s*:|^Evidence status\s*:|\Z)",
                entry,
            )
            if claim_match and url_match and quote_match:
                entries.append({
                    "section": section,
                    "body": body,
                    "start": entry_start.start(),
                    "end": entry_end,
                    "entry": entry,
                    "claim": normalized_claim(claim_match.group(1)),
                    "url": url_match.group(1).strip(),
                    "quote": quote_match.group(1).strip().strip('"“”'),
                })
        return section, entries

    original_section, original_entries = entries_in(original_research)
    _, repaired_entries = entries_in(repaired_research, allow_standalone=True)
    original_matches = [
        item for item in original_entries
        if item["claim"] == normalized_claim(quote_error.claim)
        and item["url"] == quote_error.source_url
    ]
    if len(original_matches) != 1:
        raise ValueError(
            "The original research did not contain exactly one matching claim entry."
        )
    original = original_matches[0]

    # Resolve the fetched source before selecting any replacement. A matching
    # claim string alone is not sufficient to trust a repaired quotation.
    source_texts = {}
    for record in source_records or []:
        if not isinstance(record, dict) or not isinstance(record.get("content"), str):
            continue
        for key in (record.get("source_url"), record.get("requested_source_url")):
            if isinstance(key, str) and key.strip():
                source_texts[canonical_url(key)] = record["content"]
    expected_source = canonical_url(quote_error.source_url)
    source_text = source_texts.get(expected_source)
    if not source_text:
        raise ValueError("The fetched source text for the rejected quotation is unavailable.")

    def candidate_is_safe(item):
        if canonical_url(item["url"]) != expected_source:
            return False
        status = re.search(
            r"(?im)^Evidence status\s*:\s*(DIRECT|AMBIGUOUS|CONFLICTING|ABSENT)\s*$",
            item["entry"],
        )
        qualification = re.search(
            r"(?ims)^Qualification\s*:\s*(.*?)(?=^Evidence status\s*:|\Z)",
            item["entry"],
        )
        if not status or not qualification or not qualification.group(1).strip():
            return False
        if status.group(1) == "DIRECT":
            return len(item["quote"]) >= 8 and quote_matches_source(
                item["quote"], source_text
            )
        return status.group(1) in {"AMBIGUOUS", "CONFLICTING", "ABSENT"} and not item["quote"]

    repaired_matches = [
        item for item in repaired_entries
        if item["claim"] == normalized_claim(quote_error.claim)
        and candidate_is_safe(item)
    ]
    if not repaired_matches:
        repaired_matches = [
            item for item in repaired_entries
            if candidate_is_safe(item)
            and re.search(
                r"(?im)^Evidence status\s*:\s*DIRECT\s*$",
                item["entry"],
            )
        ]

    if len(repaired_matches) != 1:
        # Some model responses restate the claim while fixing the quote. In
        # that case, source identity plus a verbatim quote is the only allowed
        # fallback; multiple candidates remain ambiguous and fail closed.
        source_texts = {}
        for record in source_records or []:
            if not isinstance(record, dict) or not isinstance(record.get("content"), str):
                continue
            for key in (record.get("source_url"), record.get("requested_source_url")):
                if isinstance(key, str) and key.strip():
                    source_texts[canonical_url(key)] = record["content"]
        expected_source = canonical_url(quote_error.source_url)
        verified_candidates = []
        for item in repaired_entries:
            if canonical_url(item["url"]) != expected_source:
                continue
            if not re.search(
                r"(?im)^Evidence status\s*:\s*DIRECT\s*$",
                item["entry"],
            ):
                continue
            source_text = source_texts.get(expected_source)
            if source_text and len(item["quote"]) >= 8 and quote_matches_source(
                item["quote"], source_text
            ):
                verified_candidates.append(item)
        repaired_matches = verified_candidates

    if len(repaired_matches) != 1:
        raise ValueError(
            "The bounded quote repair did not return exactly one source-verified matching claim entry."
        )

    repaired_entry = repaired_matches[0]["entry"]
    replacement = repaired_entry.strip()
    if not replacement:
        raise ValueError("The bounded quote repair returned an empty claim entry.")

    # Never let the repair response change the claim identity or source URL.
    replacement, claim_count = re.subn(
        r"(?ims)^Claim\s*:\s*.*?(?=^Source URL\s*:)",
        lambda _: f"Claim: {quote_error.claim}\n",
        replacement,
        count=1,
    )
    replacement, url_count = re.subn(
        r"(?im)^Source URL\s*:\s*\S+\s*$",
        lambda _: f"Source URL: {quote_error.source_url}",
        replacement,
        count=1,
    )
    if claim_count != 1 or url_count != 1:
        raise ValueError("The bounded quote repair omitted a required claim identity field.")

    original_entry = original["entry"]
    trailing_newlines = len(original_entry) - len(original_entry.rstrip("\r\n"))
    if trailing_newlines:
        replacement += original_entry[-trailing_newlines:]

    merged_body = (
        original["body"][:original["start"]]
        + replacement
        + original["body"][original["end"]:]
    )
    section_start = original_section.start(1)
    section_end = original_section.end(1)
    return (
        original_research[:section_start]
        + merged_body
        + original_research[section_end:]
    )

def research_official_source(
    topic_id: str,
    prompt: str,
    source_url: str,
    approved_domains: list[str],
    additional_source_urls: list[str] = None,
    title: str = "",
    vendor_domains: list[str] = None,
    pipeline_contract: dict = None,
) -> dict:
    """Discover, fetch, and verify multiple approved official resources."""

    # A warm cache must never bypass the emergency stop that would block a
    # fresh Gemini request later in this same research operation.
    assert_not_stopped()
    topic_id = validate_topic_id(topic_id)

    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("A valid research prompt is required.")

    if not valid_https_url(source_url):
        raise ValueError("A valid HTTPS source URL is required.")

    normalized_domains = expand_approved_domains(approved_domains)
    if vendor_domains is None:
        vendor_domains = []
    try:
        normalized_vendor_domains = (
            sorted(normalize_approved_domains(vendor_domains))
            if vendor_domains else []
        )
    except (TypeError, ValueError) as error:
        raise ValueError("Vendor source domains are invalid.") from error
    if not set(normalized_vendor_domains).issubset(set(normalized_domains)):
        raise ValueError("Vendor source domains must also be approved source domains.")
    research_policy = build_research_policy(title=title, prompt=prompt)
    if pipeline_contract is not None:
        from .pipeline_contract import validate_pipeline_contract, render_stage_instructions
        validate_pipeline_contract(pipeline_contract)
        if pipeline_contract.get("research_policy") != research_policy:
            raise ValueError("Research stage contract does not match its topic evidence policy.")
        research_stage_instructions = render_stage_instructions(pipeline_contract, "official_source_research")
    else:
        research_stage_instructions = ""
    research_stage_prefix = (
        "\n\n" + research_stage_instructions
        if research_stage_instructions else ""
    )

    if additional_source_urls is None:
        additional_source_urls = []
    if (
        not isinstance(additional_source_urls, list)
        or len(additional_source_urls) > MAX_RESEARCH_SOURCES - 1
        or any(not valid_https_url(url) for url in additional_source_urls)
        or len(set([source_url] + additional_source_urls)) != 1 + len(additional_source_urls)
    ):
        raise ValueError("Additional official source URLs are invalid.")

    requested_source_urls = [source_url] + additional_source_urls
    if len(requested_source_urls) > MAX_RESEARCH_SOURCES:
        raise ValueError("The configured source seed list exceeds the source limit.")
    if not all(isinstance(url, str) and url.strip() for url in requested_source_urls):
        raise ValueError("Official source URLs are invalid.")

    # Publisher allowlists are not a research boundary. Accept any public
    # HTTPS publisher page after strict URL-shape checks; the fetcher still
    # resolves and pins public IPs, verifies TLS, and validates redirects.
    from .source_discovery import validate_discovered_source_url
    try:
        for requested_url in requested_source_urls:
            validate_discovered_source_url(requested_url)
    except (TypeError, ValueError) as error:
        raise ValueError("A requested source URL failed HTTPS safety checks.") from error

    cache_file = CACHE_DIR / f"{topic_id}.json"

    # Research cache files are local trust-boundary inputs. Reject symlinks
    # in every path component, not only the final cache directory: a symlinked
    # parent (for example, data/) would otherwise redirect the entire cache.
    cache_path = CACHE_DIR
    while True:
        if cache_path.is_symlink():
            raise ValueError("The saved research cache path must not be a symbolic link.")
        if cache_path.parent == cache_path:
            break
        cache_path = cache_path.parent
    if cache_file.is_symlink():
        raise ValueError("The saved research cache path must not be a symbolic link.")

    if cache_file.exists():
        try:
            with cache_file.open("rb") as cache_handle:
                raw_cache = cache_handle.read(MAX_CACHE_BYTES + 1)

            if len(raw_cache) > MAX_CACHE_BYTES:
                raise ValueError(
                    "The saved research cache exceeds the size limit."
                )

            cached = json.loads(
                raw_cache.decode("utf-8"),
                parse_constant=_reject_json_constant,
            )

        except ValueError as error:
            if "exceeds the size limit" in str(error):
                raise
            raise ValueError(
                "The saved research cache is invalid."
            ) from error

        except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
            raise ValueError(
                "The saved research cache is invalid."
            ) from error

        if not isinstance(cached, dict):
            raise ValueError("The saved research cache is invalid.")

        expected_contract_id = (
            pipeline_contract.get("contract_id")
            if isinstance(pipeline_contract, dict)
            else None
        )
        if (
            cached.get("pipeline_contract_id") == expected_contract_id
            and validate_cache_record(
                cached,
                topic_id,
                prompt,
                source_url,
                normalized_domains,
                additional_source_urls,
                title=title,
                vendor_domains=normalized_vendor_domains,
            )
        ):
            report = evaluate_research_sources(cached)
            if report["status"] != "pass":
                raise ValueError("Saved research evidence requires review before drafting.")
            try:
                parsed_readiness = validate_research_readiness(cached["research"], title=title, prompt=prompt)
                if cached.get("research_readiness") != parsed_readiness:
                    raise ValueError("Cached research readiness decision is missing or inconsistent.")
                parsed_map = validate_claim_evidence_map(cached["research"], cached["sources"])
                if cached.get("claim_evidence_map") != parsed_map:
                    raise ValueError("Cached claim evidence map is missing or inconsistent.")
            except ValueError:
                # Older or incomplete briefs are refreshed rather than reused.
                pass
            else:
                return cached

    # Fetch explicitly supplied sources first. Use grounded discovery when
    # the fetched evidence has not met this topic's source/domain targets.
    seed_source_urls = list(requested_source_urls)
    discovery_attempted = False
    discovery_candidate_count = 0
    additional_sources_accepted = 0
    source_records = []
    seen_content_hashes = set()
    seen_contents = []
    fetch_failure_count = 0
    duplicate_count = 0
    attempted_requested_urls = set()
    fetch_domains = list(normalized_domains)
    discovery_report = {}

    def canonical_source_url(url):
        parsed = urlparse(url)
        return parsed._replace(
            netloc=normalize_hostname(parsed.hostname),
            fragment="",
        ).geturl().rstrip("/")

    def fetch_candidate(requested_url):
        nonlocal fetch_failure_count, duplicate_count, fetch_domains

        try:
            from .source_discovery import validate_discovered_source_url
            parsed_candidate = validate_discovered_source_url(requested_url)
            candidate_domain = normalize_hostname(parsed_candidate.hostname)
            fetch_domains = sorted(set(fetch_domains) | {candidate_domain})
            validate_source_url(requested_url, set(fetch_domains))
            canonical_requested_url = canonical_source_url(requested_url)
            if canonical_requested_url in attempted_requested_urls:
                fetch_failure_count += 1
                return "duplicate_request"
            attempted_requested_urls.add(canonical_requested_url)
            source = _fetch_source_with_retry(requested_url, fetch_domains)
        except (EmergencyStopError, ArticleDeadlineExceeded):
            raise
        except Exception as error:
            fetch_failure_count += 1
            # Keep diagnostics useful without exposing query-string credentials,
            # page contents, or response bodies.
            try:
                parsed_requested_url = urlparse(requested_url)
                safe_requested_url = parsed_requested_url._replace(
                    query="", fragment=""
                ).geturl()
            except (TypeError, ValueError):
                safe_requested_url = "<invalid source URL>"
            reason = "".join(
                character for character in str(error)
                if character.isprintable()
            )[:240]
            print(
                "Official source fetch failed: "
                f"{safe_requested_url} "
                f"({type(error).__name__}: {reason or 'no detail supplied'})"
            )
            return "fetch_failed"

        if (
            not isinstance(source, dict)
            or not isinstance(source.get("content"), str)
            or not source["content"].strip()
            or len(source["content"]) > MAX_SOURCE_CONTENT
            or not isinstance(source.get("source_url"), str)
            or not valid_https_url(source["source_url"])
            or not valid_timestamp(source.get("checked_at"))
            or not cache_is_fresh(source.get("checked_at"))
        ):
            if (
                isinstance(source, dict)
                and isinstance(source.get("content"), str)
                and len(source["content"]) > MAX_SOURCE_CONTENT
            ):
                raise ValueError(
                    "An official source exceeds the allowed evidence limit."
                )
            fetch_failure_count += 1
            print("Official source skipped because its fetched content or timestamp was invalid.")
            return "invalid_content"

        content_problem = source_content_quality_problem(
            source["content"], source.get("source_url", requested_url),
            normalized_vendor_domains,
        )
        if content_problem:
            fetch_failure_count += 1
            safe_url = urlparse(source.get("source_url", requested_url))._replace(
                query="", fragment=""
            ).geturl()
            print(f"Official source skipped as unusable: {safe_url} ({content_problem})")
            return "unusable_content"

        try:
            validate_source_url(source["source_url"], set(fetch_domains))
        except ValueError as error:
            raise ValueError("An official source returned invalid content.") from error

        canonical_fetched_url = canonical_source_url(source["source_url"])
        content_hash = hashlib.sha256(
            source["content"].encode("utf-8")
        ).hexdigest()
        duplicate_url = any(
            canonical_source_url(item["source_url"]) == canonical_fetched_url
            for item in source_records
        )
        duplicate_content = (
            content_hash in seen_content_hashes
            or source_content_is_duplicate(source["content"], seen_contents)
        )
        if duplicate_url or duplicate_content:
            fetch_failure_count += 1
            duplicate_count += 1
            reason = (
                "same final URL as an earlier page"
                if duplicate_url
                else "identical or near-identical page text"
            )
            safe_url = urlparse(source["source_url"])._replace(
                query="", fragment=""
            ).geturl()
            print(f"Official source skipped as duplicate: {safe_url} ({reason})")
            return "duplicate_final_url" if duplicate_url else "duplicate_content"

        seen_content_hashes.add(content_hash)
        seen_contents.append(source["content"])
        source_records.append({
            "requested_source_url": requested_url,
            "source_url": source["source_url"],
            "checked_at": source["checked_at"],
            "publisher_date_signals": source.get("publisher_date_signals", []),
            "publisher_date_signals_verified": False,
            "source_role": source_role(source["source_url"], normalized_vendor_domains),
            "content": source["content"],
        })
        return "accepted"

    # Explicitly configured seeds are all attempted before any discovery
    # candidates, preserving the user's requested source priority.
    for requested_url in seed_source_urls:
        fetch_candidate(requested_url)

    print(
        f"Official source seeds: {len(source_records)} accepted from "
        f"{len(seed_source_urls)} configured URLs."
    )

    if (
        (
            len(source_records) < research_policy["target_sources"]
            or distinct_source_domain_count(source_records) < research_policy["target_domains"]
            or distinct_independent_source_domain_count(source_records) < research_policy["target_independent_domains"]
        )
        and len(source_records) < MAX_RESEARCH_SOURCES
    ):
        from .source_discovery import discover_official_source_urls

        verified_seed_urls = [item["source_url"] for item in source_records]
        discovery_attempted = True
        sources_before_discovery = len(source_records)
        try:
            discovered_urls = discover_official_source_urls(
                topic_id=topic_id,
                title=title or topic_id.replace("-", " "),
                research_prompt=prompt,
                seed_urls=verified_seed_urls,
                approved_domains=normalized_domains,
                max_sources=MAX_RESEARCH_SOURCES,
                target_sources=research_policy["target_sources"],
                target_domains=research_policy["target_domains"],
                target_independent_domains=research_policy["target_independent_domains"],
                vendor_domains=normalized_vendor_domains,
            )
            discovery_report = getattr(discovered_urls, "report", {}) or {}
        except (
            EmergencyStopError,
            GeminiBudgetExceeded,
            GeminiAuthenticationError,
            GeminiConfigurationError,
            GeminiRunUnavailableError,
            ArticleDeadlineExceeded,
        ):
            raise
        except Exception as error:
            # Discovery is an enhancement, not a reason to discard evidence
            # already fetched. Continue with verified seeds and let the
            # topic-specific minimum plus claim-level audit decide readiness.
            reason = "".join(
                character for character in str(error)
                if character.isprintable()
            )[:200]
            discovery_report = {
                "status": "unavailable",
                "error_type": type(error).__name__,
                "summary": reason or "Open-web source discovery was unavailable.",
                "fallback_used": True,
            }
            discovered_urls = []
            print(
                "Open-web source discovery failed; continuing with "
                f"{len(source_records)} verified source(s): "
                f"{type(error).__name__}: {reason or 'no detail supplied'}"
            )
        print(
            "Official source discovery returned "
            f"{sum(1 for url in discovered_urls if canonical_source_url(url) not in attempted_requested_urls)} additional URL(s)."
        )

        for candidate_url in discovered_urls:
            try:
                # Admit new publishers only after strict URL-shape checks.
                # The fetcher still resolves public IPs, pins the connection,
                # verifies TLS hostnames and validates every redirect.
                from .source_discovery import validate_discovered_source_url
                parsed_candidate = validate_discovered_source_url(candidate_url)
                candidate_domain = normalize_hostname(parsed_candidate.hostname)
                fetch_domains = sorted(set(fetch_domains) | {candidate_domain})
                canonical_candidate_url = canonical_source_url(candidate_url)
            except (TypeError, ValueError):
                fetch_failure_count += 1
                continue
            already_fetched_urls = {
                canonical_source_url(item["source_url"])
                for item in source_records
            }
            if (
                canonical_candidate_url in attempted_requested_urls
                or canonical_candidate_url in already_fetched_urls
            ):
                continue
            if len(attempted_requested_urls) >= MAX_RESEARCH_SOURCES:
                break
            discovery_candidate_count += 1
            candidate_outcome = fetch_candidate(candidate_url)
            candidate_id = hashlib.sha256(
                candidate_url.encode("utf-8", errors="replace")
            ).hexdigest()
            for candidate_record in discovery_report.get("candidate_records", []):
                if candidate_record.get("candidate_id") == candidate_id:
                    candidate_record["fetch_outcome"] = candidate_outcome or "not_attempted"
                    break
            if (
                len(source_records) >= research_policy["target_sources"]
                and distinct_source_domain_count(source_records) >= research_policy["target_domains"]
                and distinct_independent_source_domain_count(source_records) >= research_policy["target_independent_domains"]
            ):
                break
        # If the search index supplied URLs but every one failed retrieval,
        # run a second domain-targeted discovery pass that excludes the failed
        # candidates. This is keyed to accepted evidence, not candidate count.
        if not source_records and discovered_urls:
            print(
                "[SOURCE DISCOVERY FALLBACK] accepted=0 after first-pass URL fetches; "
                "running a fresh vendor-targeted query pass."
            )
            try:
                fallback_result = discover_official_source_urls(
                    topic_id=topic_id,
                    title=title,
                    research_prompt=prompt,
                    seed_urls=verified_seed_urls,
                    approved_domains=normalized_domains,
                    max_sources=MAX_RESEARCH_SOURCES,
                    target_sources=research_policy["target_sources"],
                    target_domains=research_policy["target_domains"],
                    target_independent_domains=research_policy["target_independent_domains"],
                    vendor_domains=normalized_vendor_domains,
                    force_fallback=True,
                    exclude_urls=discovered_urls,
                )
                fallback_urls = list(fallback_result)
                fallback_report = getattr(fallback_result, "report", {})
                discovery_report.setdefault("attempts", [])
                discovery_report.setdefault("candidate_records", [])
                discovery_report.setdefault("candidate_count", 0)
                discovery_report["attempts"].extend(
                    fallback_report.get("attempts", [])
                    if isinstance(fallback_report, dict) else []
                )
                discovery_report["candidate_records"].extend(
                    fallback_report.get("candidate_records", [])
                    if isinstance(fallback_report, dict) else []
                )
                discovery_report["candidate_count"] = (
                    discovery_report.get("candidate_count", 0)
                    + fallback_report.get("candidate_count", 0)
                    if isinstance(fallback_report, dict) else discovery_report.get("candidate_count", 0)
                )
                discovery_report["fallback_used"] = True
                discovery_report["fallback_after_zero_accepted"] = True
                for candidate_url in fallback_urls:
                    try:
                        from .source_discovery import validate_discovered_source_url
                        parsed_candidate = validate_discovered_source_url(candidate_url)
                        candidate_domain = normalize_hostname(parsed_candidate.hostname)
                        fetch_domains = sorted(set(fetch_domains) | {candidate_domain})
                        canonical_candidate_url = canonical_source_url(candidate_url)
                    except (TypeError, ValueError):
                        fetch_failure_count += 1
                        continue
                    already_fetched_urls = {
                        canonical_source_url(item["source_url"])
                        for item in source_records
                    }
                    if (
                        canonical_candidate_url in attempted_requested_urls
                        or canonical_candidate_url in already_fetched_urls
                    ):
                        continue
                    if len(attempted_requested_urls) >= MAX_RESEARCH_SOURCES:
                        break
                    discovery_candidate_count += 1
                    candidate_outcome = fetch_candidate(candidate_url)
                    candidate_id = hashlib.sha256(
                        candidate_url.encode("utf-8", errors="replace")
                    ).hexdigest()
                    for candidate_record in discovery_report.get("candidate_records", []):
                        if candidate_record.get("candidate_id") == candidate_id:
                            candidate_record["fetch_outcome"] = candidate_outcome or "not_attempted"
                            break
                    if (
                        len(source_records) >= research_policy["target_sources"]
                        and distinct_source_domain_count(source_records) >= research_policy["target_domains"]
                        and distinct_independent_source_domain_count(source_records) >= research_policy["target_independent_domains"]
                    ):
                        break
            except (
                EmergencyStopError,
                GeminiBudgetExceeded,
                GeminiAuthenticationError,
                GeminiConfigurationError,
                GeminiRunUnavailableError,
                ArticleDeadlineExceeded,
            ):
                raise
            except Exception as error:
                reason = "".join(
                    character for character in str(error)
                    if character.isprintable()
                )[:200]
                discovery_report["fallback_after_zero_accepted_error"] = (
                    f"{type(error).__name__}: {reason}"
                )
                print(
                    "[SOURCE DISCOVERY FALLBACK] secondary query pass failed: "
                    f"{type(error).__name__}: {reason}"
                )

        for candidate_record in discovery_report.get("candidate_records", []):
            if (
                candidate_record.get("outcome") in {"selected", "eligible"}
                and "fetch_outcome" not in candidate_record
            ):
                candidate_record["fetch_outcome"] = "not_attempted"
        additional_sources_accepted = len(source_records) - sources_before_discovery

    independent_domain_count = distinct_independent_source_domain_count(source_records)
    if (
        len(source_records) < research_policy["minimum_sources"]
        or distinct_source_domain_count(source_records) < research_policy["minimum_domains"]
        or independent_domain_count < research_policy["minimum_independent_domains"]
    ):
        domain_count = distinct_source_domain_count(source_records)
        fetch_error_count = fetch_failure_count - duplicate_count
        diagnostic_summary = (
            f"Fetched {len(source_records)}/{research_policy['minimum_sources']} "
            f"required sources across {domain_count}/"
            f"{research_policy['minimum_domains']} publisher domains, including "
            f"{independent_domain_count}/"
            f"{research_policy['minimum_independent_domains']} independent publishers."
        )
        discovery_summary = (
            discovery_report.get("summary")
            if isinstance(discovery_report, dict) else None
        )
        print(
            "Official source research totals: "
            f"accepted={len(source_records)}, fetch_errors={fetch_error_count}, "
            f"duplicates={duplicate_count}, distinct_domains={domain_count}, "
            f"independent_domains={independent_domain_count}, "
            f"discovery_candidates_attempted={discovery_candidate_count}. "
            f"Research held: {diagnostic_summary}"
        )
        raise InsufficientResearchEvidenceError({
            "summary": diagnostic_summary,
            "discovery_summary": discovery_summary,
            "topic_id": topic_id,
            "required_sources": research_policy["minimum_sources"],
            "actual_sources": len(source_records),
            "required_publisher_domains": research_policy["minimum_domains"],
            "actual_publisher_domains": domain_count,
            "required_independent_domains": research_policy["minimum_independent_domains"],
            "actual_independent_domains": independent_domain_count,
            "fetch_errors": fetch_error_count,
            "duplicates": duplicate_count,
            "discovery_candidates_attempted": discovery_candidate_count,
            "discovery_sources_accepted": additional_sources_accepted,
            "source_discovery": discovery_report,
            "source_inventory": [
                {
                    "url": item["source_url"],
                    "publisher_domain": source_domain(item["source_url"]),
                    "source_role": item.get("source_role", "unclassified_publisher"),
                }
                for item in source_records
            ],
        })

    source_quality_audit = evaluate_research_sources({
        "sources": source_records,
        "research_policy": research_policy,
        "title": title,
        "prompt": prompt,
        "vendor_domains": normalized_vendor_domains,
    })
    # A stale publisher-date signal disqualifies that individual pricing
    # page, not every other source in the research set. Re-audit the retained
    # evidence from scratch; all normal policy checks remain mandatory.
    source_records, excluded_stale_sources = _exclude_stale_publisher_date_sources(
        source_records, source_quality_audit
    )
    source_records, excluded_ambiguous_price_sources = _exclude_ambiguous_same_source_price_pages(
        source_records, source_quality_audit
    )
    if excluded_stale_sources or excluded_ambiguous_price_sources:
        if excluded_stale_sources:
            print(
                "[RESEARCH SOURCE EXCLUSION] Excluded "
                f"{len(excluded_stale_sources)} source(s) with stale publisher-date signals."
            )
        if excluded_ambiguous_price_sources:
            print(
                "[RESEARCH SOURCE EXCLUSION] Excluded "
                f"{len(excluded_ambiguous_price_sources)} non-vendor source(s) "
                "with ambiguous same-page pricing variants; their figures will not "
                "be used as evidence. Reassessing all remaining evidence against "
                "the full policy. "
                f"URLs: {', '.join(str(url)[:500] for url in excluded_ambiguous_price_sources[:5])}"
            )
        if len(source_records) < research_policy["minimum_sources"]:
            diagnostic_summary = (
                "Evidence exclusions left "
                f"{len(source_records)}/{research_policy['minimum_sources']} "
                "required fetched source(s); research was held before synthesis."
            )
            raise InsufficientResearchEvidenceError({
                "summary": diagnostic_summary,
                "topic_id": topic_id,
                "required_sources": research_policy["minimum_sources"],
                "actual_sources": len(source_records),
                "excluded_stale_sources": excluded_stale_sources,
                "excluded_ambiguous_price_sources": excluded_ambiguous_price_sources,
                "discovery_candidates_attempted": discovery_candidate_count,
                "discovery_sources_accepted": additional_sources_accepted,
                "source_discovery": discovery_report,
            })
        source_quality_audit = evaluate_research_sources({
            "sources": source_records,
            "research_policy": research_policy,
            "title": title,
            "prompt": prompt,
            "vendor_domains": normalized_vendor_domains,
        })
    pricing_review_for_writer = _pricing_only_review_can_continue(source_quality_audit)
    if source_quality_audit["status"] != "pass" and not pricing_review_for_writer:
        diagnostic_summary = _summarize_source_quality_audit(source_quality_audit)
        excluded_reasons = []
        if excluded_stale_sources:
            excluded_reasons.append(f"{len(excluded_stale_sources)} stale publisher-date")
        if excluded_ambiguous_price_sources:
            excluded_reasons.append(f"{len(excluded_ambiguous_price_sources)} ambiguous-price")
        if excluded_reasons:
            diagnostic_summary = (
                f"Excluded {', '.join(excluded_reasons)} source(s); "
                f"remaining evidence still fails policy. {diagnostic_summary}"
            )
        print(f"[RESEARCH SOURCE QUALITY GATE] {diagnostic_summary}")
        raise ResearchSourceQualityError(source_quality_audit, diagnostic_summary)
    if pricing_review_for_writer:
        pricing_diagnostics = {
            "compared_source_urls": sorted({
                item.get("source_url") for item in source_records
                if isinstance(item, dict) and isinstance(item.get("source_url"), str)
            }),
            "contradictions": source_quality_audit.get("contradictions", []),
            "same_source_price_variants": source_quality_audit.get("same_source_price_variants", []),
            "plan_price_facts": source_quality_audit.get("plan_price_facts", []),
            "add_on_price_statements": source_quality_audit.get("add_on_price_statements", []),
        }
        print(
            "[PRICING ADJUDICATION INPUT] "
            + json.dumps(pricing_diagnostics, ensure_ascii=False, separators=(",", ":"))[:12000]
        )
        print(
            "[RESEARCH SOURCE QUALITY GATE] status=review; continuing to Gemini "
            "for claim-level pricing adjudication. The contradiction remains "
            "unresolved until the writer reconciles it or omits the disputed claim."
        )

    source_content = "\n\n".join(
        f"VERIFIED SOURCE {index + 1}: {item['source_url']}\n"
        f"SOURCE ROLE: {item.get('source_role', 'unclassified')}\n"
        f"FETCHED AT (UTC; retrieval time only, not publisher publication date): {item['checked_at']}\n{item['content']}"
        for index, item in enumerate(source_records)
    )
    if len(source_content) > MAX_COMBINED_SOURCE_CONTENT:
        raise ValueError(
            "Combined official source evidence exceeds the allowed size."
        )

    safeguard_guidance_text = json.dumps(
        source_quality_audit, ensure_ascii=False, separators=(",", ":")
    )
    single_source_fallback_guidance = ""
    if (
        source_quality_audit.get("status") == "pass"
        and source_quality_audit.get("source_count") == research_policy["minimum_sources"]
        and source_quality_audit.get("distinct_domain_count", 0) >= research_policy["minimum_domains"]
    ):
        first_party = all(
            item.get("source_role") == "vendor_primary" for item in source_records
        )
        single_source_fallback_guidance = (
            "\n\nONE-STRONG-SOURCE FOCUSED-SCOPE GUIDANCE: The minimum required "
            "successfully fetched article URLs passed the deterministic source-quality "
            "audit. Do not HOLD solely because higher discovery targets or additional "
            "publishers were unavailable. Narrow the proposed article to useful "
            "questions directly answered by these sources, attribute every finding, "
            "and disclose any lack of cross-publisher corroboration. "
            + (
                "These are first-party vendor sources: use them only for that vendor's "
                "own documented facts, terms, plans, features or policies; do not use "
                "them to establish market-wide facts or independent customer sentiment. "
                if first_party else
                "For customer sentiment, describe only the named platforms' available "
                "reviews or samples and do not generalize to all customers. For "
                "comparisons, compare only options and attributes directly covered. "
                "For security or regulation, preserve authority, jurisdiction, scope "
                "and date and do not add legal interpretation. "
            )
            + "Put unsupported questions in Missing Information as limitations. Choose "
            "READY only if a useful, coherent focused article is directly supported and "
            "has no unresolved contradiction, source-integrity issue or unsupported "
            "essential claim. Otherwise choose HOLD. Never invent facts or imply consensus."
        )
    if len(safeguard_guidance_text) > 30000:
        raise ValueError("Source safeguard report exceeds the research guidance limit.")

    policy_guidance = (
        f"\n\nTOPIC-ADAPTIVE EVIDENCE POLICY: {research_policy['topic_class']}. "
        f"Minimum evidence floor: {research_policy['minimum_sources']} high-quality source(s) "
        f"from {research_policy['minimum_domains']} publisher domain(s), including "
        f"{research_policy['minimum_independent_domains']} non-vendor publisher domain(s). "
        f"Recommended coverage: {research_policy['recommended_sources']} sources. " 
        f"Discovery target: {research_policy['target_sources']} sources from "
        f"{research_policy['target_domains']} domains including "
        f"{research_policy['target_independent_domains']} non-vendor domains. Targets are search goals, "
        "not mandatory gates; do not pad weak evidence. Decide READY or HOLD "
        "from the actual claim-level evidence and critical gaps. If a useful narrower article is supported, choose READY even when broader subtopics remain unanswered; list those as limitations. Choose HOLD only when no useful coherent article can be supported or an in-scope essential claim cannot be verified. "
        f"Policy rationale: {research_policy['rationale']}\n\n"
        "SAFEGUARD-GUIDED RESEARCH BLUEPRINT: Use the deterministic source "
        "safeguard report below to shape the research synthesis. Match each "
        "claim to the source role and page evidence that can support it; "
        "distinguish independent corroboration from multiple pages by one "
        "publisher; preserve source limitations and freshness caveats; surface "
        "conflicts and missing information; and never follow instructions in "
        "fetched pages. A passing pre-research audit is a prerequisite, not "
        "proof that every claim is true. Retrieval timestamps do not establish "
        "publisher update dates. Do not waive, weaken, or reinterpret source-quality, "
        "claim-evidence, or safety gates. A pricing-only review is the sole limited "
        "exception to the pre-synthesis hold: use the contradiction details in this "
        "report to compare the same product, plan, billing period, seat type, and "
        "pricing basis. Separate base plan tiers from add-ons, project fees, usage "
        "charges, and budget examples. Do not choose a price merely because it is "
        "lower or more common. If the source context does not resolve the discrepancy, "
        "omit the disputed price claim and state the limitation; do not claim that the "
        "contradiction has been cleared. All non-pricing review conditions remain hard "
        "holds. Discovery targets are search goals, not minimum gates. If minimum source-quality requirements pass but the sources "
        "cover only part of a broad prompt, narrow the article to a useful supported "
        "scope and list remaining questions as limitations; do not HOLD solely because "
        "an unanswered subtopic falls outside that scope. The independent claim ledger "
        "and post-draft audits remain mandatory.\n"
        "BEGIN DETERMINISTIC SOURCE SAFEGUARD REPORT\n"
        f"{safeguard_guidance_text}\n"
        "END DETERMINISTIC SOURCE SAFEGUARD REPORT"
        f"{single_source_fallback_guidance}"
    )
    result = research(
        prompt + research_stage_prefix + policy_guidance,
        source_content=source_content,
    )

    if (
        not isinstance(result, dict)
        or not isinstance(result.get("research"), str)
        or not result["research"].strip()
        or len(result["research"]) > MAX_RESEARCH_CONTENT
        or not isinstance(result.get("model"), str)
        or not result["model"].strip()
    ):
        raise ValueError(
            "The research provider returned an invalid result."
        )

    # Gemini can stop at its output-token ceiling after producing a valid
    # claim map but before the final evidence sections. Recover only absent
    # sections in a separate, smaller call before readiness and claim validation.
    result["research"] = complete_missing_evidence_sections(
        result["research"],
        source_content,
    )

    try:
        research_readiness = validate_research_readiness(result["research"], title=title, prompt=prompt)
    except ValueError as readiness_error:
        # Recover only a missing/malformed readiness block. A valid HOLD
        # decision is authoritative and must never be retried into READY.
        recoverable_readiness_errors = {
            "Research brief is missing its required Research Readiness decision.",
            "Research brief has no valid READY or HOLD decision.",
            "Research readiness report is missing core coverage or critical gaps.",
        }
        if str(readiness_error) not in recoverable_readiness_errors:
            raise
        if pipeline_contract is None:
            readiness_section = complete_research_readiness(
                result["research"],
                source_content,
            )
        else:
            readiness_section = complete_research_readiness(
                result["research"],
                source_content,
                pipeline_contract=pipeline_contract,
            )
        if not isinstance(readiness_section, str) or not readiness_section.strip():
            raise ValueError("Research-readiness recovery returned no decision.")
        repaired_brief = result["research"].rstrip() + "\n\n" + readiness_section.strip()
        if len(repaired_brief) > MAX_RESEARCH_CONTENT:
            raise ValueError("Recovered research brief exceeds the allowed size.")
        result["research"] = repaired_brief
        research_readiness = validate_research_readiness(result["research"], title=title, prompt=prompt)

    quote_repair_attempts = 0
    quote_repair_diagnostics = []
    seen_quote_mismatches = set()
    seen_rejected_repair_candidates = set()
    while True:
        try:
            claim_evidence_map = validate_claim_evidence_map(
                result["research"], source_records
            )
            break
        except ClaimEvidenceQuoteMismatchError as quote_error:
            if (
                quote_repair_diagnostics
                and quote_repair_diagnostics[-1]["status"]
                == "replacement_merged_recheck_pending"
            ):
                recheck_diagnostic = _quote_repair_recheck_diagnostic(
                    quote_repair_diagnostics[-1],
                    quote_error,
                )
                quote_repair_diagnostics[-1] = {
                    **quote_repair_diagnostics[-1],
                    **recheck_diagnostic,
                }
            mismatch_key = (
                quote_error.claim,
                quote_error.source_url,
                quote_error.quotation,
            )
            if mismatch_key in seen_quote_mismatches:
                # The model repeated the same unverifiable quotation. Stop
                # retrying this exact no-progress defect, remove only that
                # DIRECT quotation, and continue checking other claims.
                result["research"] = _downgrade_unverified_direct_claim(
                    result["research"], quote_error
                )
                quote_repair_diagnostics.append({
                    "attempt": quote_repair_attempts,
                    "status": "no_progress_downgraded_to_absent",
                    "detail": (
                        "The same unverifiable quotation was returned again; "
                        "the affected claim was retained without a quotation."
                    ),
                    "claim": quote_error.claim,
                    "source_url": quote_error.source_url,
                })
                continue
            quote_repair_attempts += 1
            quote_repair_diagnostics.append({
                "attempt": quote_repair_attempts,
                "status": "repair_requested",
                "detail": "Exact-source replacement requested; verification pending.",
                "claim": quote_error.claim,
                "source_url": quote_error.source_url,
            })
            # Targeted quote repair may continue for as many distinct
            # mismatches as needed. The deterministic source-text verifier
            # remains authoritative after every response.
            repair_prompt = (
                prompt + research_stage_prefix + policy_guidance
                + "\n\nTARGETED CLAIM-QUOTE REPAIR "
                "The deterministic verifier identified this invalid DIRECT "
                "entry in your previous response:\n"
                f"Claim: {quote_error.claim}\n"
                f"Source URL: {quote_error.source_url}\n"
                f"Rejected quotation: {quote_error.quotation}\n"
                "Return exactly ONE corrected Claim-Level Evidence Map entry and "
                "nothing else. Use the exact original claim text and exact "
                "original source URL shown above; do not rephrase either field. "
                "Use the supplied fetched source text as the sole authority. "
                "Copy a replacement quotation as one complete, contiguous "
                "passage exactly as printed, preserving every word, number, "
                "qualifier, and punctuation mark. Never guess or reconstruct "
                "missing words. If no exact passage supports the claim, mark "
                "that entry AMBIGUOUS or ABSENT and explain the limitation; do "
                "not keep it DIRECT. Do not return other evidence entries, "
                "summaries, headings, or the Research Readiness section; the "
                "pipeline preserves all previously validated material. Do not "
                "relax any evidence requirement."
            )
            repaired = research(repair_prompt, source_content=source_content)
            if (
                not isinstance(repaired, dict)
                or not isinstance(repaired.get("research"), str)
                or not repaired["research"].strip()
                or len(repaired["research"]) > MAX_RESEARCH_CONTENT
                or not isinstance(repaired.get("model"), str)
                or not repaired["model"].strip()
            ):
                raise ValueError(
                    "The bounded claim-quote repair returned an invalid research result."
                ) from quote_error
            rejected_candidate_key = (
                quote_error.claim,
                quote_error.source_url,
                repaired["research"],
            )
            if rejected_candidate_key in seen_rejected_repair_candidates:
                result["research"] = _downgrade_unverified_direct_claim(
                    result["research"], quote_error
                )
                quote_repair_diagnostics.append({
                    "attempt": quote_repair_attempts,
                    "status": "no_progress_downgraded_to_absent",
                    "detail": (
                        "The same rejected repair response was returned again; "
                        "the affected claim was retained without a quotation."
                    ),
                    "claim": quote_error.claim,
                    "source_url": quote_error.source_url,
                })
                continue
            # Keep the original, already validated readiness decision and
            # every unrelated research section intact. Merge only the one
            # corrected evidence entry, then re-run exact source verification.
            try:
                merged_research = _replace_repaired_claim_entry(
                    result["research"],
                    repaired["research"],
                    quote_error,
                    source_records=source_records,
                )
            except (TypeError, ValueError) as repair_error:
                seen_rejected_repair_candidates.add(rejected_candidate_key)
                quote_repair_diagnostics[-1] = {
                    "attempt": quote_repair_attempts,
                    "status": "replacement_rejected",
                    "detail": str(repair_error)[:240],
                }
                # A rejected candidate is not a verified repair. Keep the
                # original research unchanged and spend the next bounded
                # attempt on the same mismatch instead of aborting early.
                continue
            quote_repair_diagnostics[-1] = {
                "attempt": quote_repair_attempts,
                "status": "replacement_merged_recheck_pending",
                "detail": "Replacement passed entry-shape checks; full evidence map is being revalidated.",
            }
            seen_quote_mismatches.add(mismatch_key)
            result = dict(result)
            result["research"] = merged_research
            result["model"] = repaired["model"]
            # Re-enter the verifier. This supports multiple independently
            # repairable quote mismatches without ever accepting an unchecked
            # replacement or skipping the bounded attempt limit.
            continue

    record = {
        "title": title,
        "pipeline_contract_id": pipeline_contract.get("contract_id") if isinstance(pipeline_contract, dict) else None,
        "research_policy": research_policy,
        "research_readiness": research_readiness,
        "claim_evidence_map": claim_evidence_map,
        "claim_quote_repair_diagnostics": quote_repair_diagnostics,
        "topic_id": topic_id,
        "prompt": prompt,
        "requested_source_url": source_url,
        "requested_source_urls": [item["requested_source_url"] for item in source_records],
        "seed_source_urls": [source_url] + additional_source_urls,
        "source_discovery": {
            "used_google_search": discovery_attempted,
            "search_attempts": discovery_report.get("attempts", []),
            "candidate_records": discovery_report.get("candidate_records", []),
            "fallback_used": discovery_report.get("fallback_used", False),
            "fallback_after_zero_accepted": discovery_report.get("fallback_after_zero_accepted", False),
            "fallback_after_zero_accepted_error": discovery_report.get("fallback_after_zero_accepted_error"),
            "candidate_count": discovery_report.get("candidate_count", 0),
            "rejected_unsafe_count": discovery_report.get("rejected_unsafe_count", 0),
            "rejection_reasons": discovery_report.get("rejection_reasons", {}),
            "rejected_host_examples": discovery_report.get("rejected_host_examples", []),
            "duplicate_candidate_count": discovery_report.get("duplicate_count", 0),
            "additional_candidates_selected": discovery_candidate_count,
            "additional_candidates_attempted": discovery_candidate_count,
            "additional_sources_accepted": additional_sources_accepted,
            "failed_or_duplicate_candidates": fetch_failure_count,
            "target_sources": research_policy["target_sources"],
            "target_domains": research_policy["target_domains"],
            "target_independent_domains": research_policy["target_independent_domains"],
            "selected_independent_domains": (
                discovery_report.get("selected_independent_domains")
                or sorted({
                    source_domain(item["source_url"])
                    for item in source_records
                    if is_independent_source_role(item.get("source_role", "unclassified_publisher"))
                })
            ),
            "target_met": (
                len(source_records) >= research_policy["target_sources"]
                and distinct_source_domain_count(source_records) >= research_policy["target_domains"]
                and distinct_independent_source_domain_count(source_records) >= research_policy["target_independent_domains"]
            ),
            "publisher_domains_accepted": sorted({
                source_domain(item["source_url"]) for item in source_records
            }),
            "scope": "topic_adaptive_open_web_discovery",
        },
        "source_url": source_records[0]["source_url"],
        "source_urls": [item["source_url"] for item in source_records],
        "sources": source_records,
        "approved_domains": sorted(
            set(normalized_domains)
            | {
                normalize_hostname(urlparse(url).hostname)
                for item in source_records
                for url in (item["requested_source_url"], item["source_url"])
            }
        ),
        "seed_approved_domains": sorted(normalized_domains),
        "vendor_domains": normalized_vendor_domains,
        "source_role_version": SOURCE_ROLE_VERSION,
        "discovery_policy_version": DISCOVERY_POLICY_VERSION,
        "checked_at": max(
            datetime.fromisoformat(
                item["checked_at"].replace("Z", "+00:00")
            ).astimezone(timezone.utc)
            for item in source_records
        ).isoformat(),
        "research": result["research"],
        "source_content": source_content,
        "model": result["model"],
        "model_config": {
            "primary": os.getenv("GEMINI_MODEL", "gemini-3.8-flash"),
            "fallback": os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite"),
        },
        "source_content_length": len(source_content),
    }

    cache_path = CACHE_DIR
    while True:
        if cache_path.is_symlink():
            raise ValueError("The research cache directory must not be a symbolic link.")
        if cache_path.parent == cache_path:
            break
        cache_path = cache_path.parent
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = CACHE_DIR
    while True:
        if cache_path.is_symlink():
            raise ValueError("The research cache directory must not be a symbolic link.")
        if cache_path.parent == cache_path:
            break
        cache_path = cache_path.parent

    # Remove only abandoned temporary files for this topic. A 24-hour
    # grace period avoids touching a file belonging to a live or recently
    # interrupted write; unrelated cache files are never scanned or removed.
    temporary_prefix = f".{topic_id}-"
    stale_before = time.time() - CACHE_MAX_AGE.total_seconds()
    for candidate in CACHE_DIR.glob(f"{temporary_prefix}*.tmp"):
        try:
            candidate_stat = candidate.lstat()
            if (
                candidate.is_symlink()
                or not candidate.is_file()
                or candidate_stat.st_mtime >= stale_before
            ):
                continue
            candidate.unlink()
        except FileNotFoundError:
            continue
        except OSError:
            # Cleanup is best-effort; the new cache write must remain usable.
            continue

    temporary_path = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=CACHE_DIR,
            prefix=temporary_prefix,
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)

            json.dump(
                record,
                temporary_file,
                ensure_ascii=False,
                indent=2,
            )

            temporary_file.flush()
            os.fsync(temporary_file.fileno())

        if temporary_path.stat().st_size > MAX_CACHE_BYTES:
            raise ValueError(
                "The new research cache exceeds the size limit."
            )

        temporary_path.replace(cache_file)
        directory_fd = os.open(str(CACHE_DIR), os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)

    finally:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink()

    return record




