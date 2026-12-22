"""Read-only production inventory audit for AdSense-only and legal-page readiness.

The live entry point uses unauthenticated WordPress GET requests only. It never
creates, edits, publishes, deletes, or authenticates to WordPress.
"""
from __future__ import annotations

import json
import ssl
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .legal_page_audit import audit_legal_pages
from .official_sources import PinnedHTTPSHandler, validate_source_url
from .seo_audit import MAX_ROBOTS_BYTES, MAX_SITEMAP_BYTES, validate_robots_txt, validate_sitemap_xml
from .seo_page_audit import MAX_HTML_BYTES, audit_page_indexability
from .wordpress_inventory import WordPressPublicInventory
from .wordpress_publisher import _is_affiliate_or_tracking_url

PRODUCTION_SITE_URL = "https://saaspricinglab.com"
STAGING_HOST = "staging.saaspricinglab.com"
MAX_INVENTORY_ITEMS = 4000
MAX_SITEMAP_CANDIDATES = 5
MAX_SITEMAP_CHILDREN = 20
MAX_SITEMAP_FETCHES = 25
MAX_TOTAL_SITEMAP_ENTRIES = 100_000
MAX_PAGE_SAMPLES = 10
MAX_CONTENT_TEXT_LENGTH = 100_000
OWNER_REVIEW_MARKERS = (
    "staging draft — owner review required before publication",
    "owner review required — planning draft only",
    "owner publication checklist",
    "[owner input required:",
    "[owner review required:",
)
SEO_REQUEST_TIMEOUT_SECONDS = 15
SEO_USER_AGENT = "SaaSPricingLabReadOnlySEOAudit/1.0"


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, request, file_pointer, code, message, headers, new_url):
        return None


def _canonical_production_url(url):
    if not isinstance(url, str) or len(url) > 2048:
        return False
    try:
        parsed = urlsplit(url)
        return (
            parsed.scheme == "https"
            and parsed.hostname == "saaspricinglab.com"
            and parsed.port in (None, 443)
            and parsed.username is None
            and parsed.password is None
            and not parsed.query
            and not parsed.fragment
        )
    except ValueError:
        return False


def _fetch_public_resource(url, max_bytes, allowed_media_types):
    """Fetch one fixed-host public resource over pinned HTTPS; never follow redirects."""
    if not _canonical_production_url(url):
        return {
            "status": None,
            "headers": {},
            "media_type": "",
            "body": b"",
            "error": "Resource URL is not a canonical production HTTPS URL.",
        }
    try:
        validate_source_url(url, {"saaspricinglab.com"})
        request = Request(
            url,
            headers={
                "Accept": ", ".join(sorted(allowed_media_types)),
                "User-Agent": SEO_USER_AGENT,
            },
        )
        opener = build_opener(
            ProxyHandler({}),
            PinnedHTTPSHandler(context=ssl.create_default_context()),
            _NoRedirectHandler(),
        )
        try:
            with opener.open(request, timeout=SEO_REQUEST_TIMEOUT_SECONDS) as response:
                status = response.status
                headers = dict(response.headers.items())
                final_url = response.geturl()
                body = response.read(max_bytes + 1)
        except HTTPError as error:
            status = error.code
            headers = dict(error.headers.items()) if error.headers else {}
            final_url = url
            body = error.read(max_bytes + 1)
        if final_url != url:
            return {
                "status": status,
                "headers": headers,
                "media_type": "",
                "body": b"",
                "error": "Public resource redirected; redirects are not followed by this audit.",
            }
        if len(body) > max_bytes:
            return {
                "status": status,
                "headers": headers,
                "media_type": "",
                "body": b"",
                "error": "Public resource exceeded the configured response-size limit.",
            }
        media_type = ""
        for name, value in headers.items():
            if name.casefold() == "content-type" and isinstance(value, str):
                media_type = value.split(";", 1)[0].strip().casefold()
                break
        return {
            "status": status,
            "headers": headers,
            "media_type": media_type,
            "body": body,
            "error": None,
        }
    except (OSError, URLError, TimeoutError, ValueError) as error:
        return {
            "status": None,
            "headers": {},
            "media_type": "",
            "body": b"",
            "error": f"Public resource fetch failed: {type(error).__name__}.",
        }


def _decode_resource(response, allowed_media_types):
    if not isinstance(response, dict):
        return None, "Resource fetcher returned an invalid response."
    if response.get("error"):
        return None, response["error"]
    if response.get("status") != 200:
        return None, f"Resource returned HTTP status {response.get('status')}."
    media_type = response.get("media_type", "")
    if media_type not in allowed_media_types:
        return None, f"Resource returned an unexpected media type: {media_type or 'missing'}."
    body = response.get("body")
    if isinstance(body, bytes):
        try:
            return body.decode("utf-8-sig"), None
        except UnicodeDecodeError:
            return None, "Resource body is not valid UTF-8."
    if isinstance(body, str):
        return body, None
    return None, "Resource body is missing or has an invalid type."


def audit_live_seo_resources(fetcher=None):
    """Read-only audit of robots, sitemap files, and a bounded page sample."""
    fetch = fetcher or _fetch_public_resource
    errors = []
    warnings = []
    robots_url = f"{PRODUCTION_SITE_URL}/robots.txt"
    robots_response = fetch(
        robots_url,
        MAX_ROBOTS_BYTES,
        {"text/plain", "application/octet-stream"},
    )
    robots_text, robots_error = _decode_resource(
        robots_response, {"text/plain", "application/octet-stream"}
    )
    if robots_error:
        errors.append(f"robots.txt: {robots_error}")
        robots_report = {
            "valid": False,
            "sitemaps": [],
            "errors": [robots_error],
            "warnings": [],
        }
    else:
        robots_report = validate_robots_txt(robots_text)
        errors.extend(f"robots.txt: {item}" for item in robots_report["errors"])
        warnings.extend(f"robots.txt: {item}" for item in robots_report["warnings"])

    sitemap_candidates = [
        url for url in robots_report.get("sitemaps", [])
        if _canonical_production_url(url)
    ]
    using_fallback_sitemaps = not sitemap_candidates
    if using_fallback_sitemaps:
        sitemap_candidates = [
            f"{PRODUCTION_SITE_URL}/sitemap_index.xml",
            f"{PRODUCTION_SITE_URL}/wp-sitemap.xml",
        ]
    sitemap_candidates = list(dict.fromkeys(sitemap_candidates))[:MAX_SITEMAP_CANDIDATES]

    sitemap_reports = []
    page_urls = []
    valid_sitemap_count = 0
    sitemap_fetch_count = 0
    sitemap_entry_count = 0
    sitemap_fetch_limit_reported = False
    sitemap_entry_limit_reported = False

    def note_safety_limits():
        nonlocal sitemap_fetch_limit_reported, sitemap_entry_limit_reported
        if sitemap_fetch_count >= MAX_SITEMAP_FETCHES and not sitemap_fetch_limit_reported:
            warnings.append(
                f"Sitemap inspection stopped at the {MAX_SITEMAP_FETCHES}-fetch safety limit."
            )
            sitemap_fetch_limit_reported = True
        if sitemap_entry_count >= MAX_TOTAL_SITEMAP_ENTRIES and not sitemap_entry_limit_reported:
            warnings.append(
                f"Sitemap inspection reached the {MAX_TOTAL_SITEMAP_ENTRIES}-entry safety limit."
            )
            sitemap_entry_limit_reported = True

    def inspect_sitemap(url, is_child=False, optional_fallback=False):
        nonlocal valid_sitemap_count, sitemap_fetch_count
        nonlocal sitemap_entry_count, sitemap_fetch_limit_reported
        nonlocal sitemap_entry_limit_reported
        if sitemap_fetch_count >= MAX_SITEMAP_FETCHES:
            note_safety_limits()
            return
        sitemap_fetch_count += 1
        response = fetch(url, MAX_SITEMAP_BYTES, {"application/xml", "text/xml"})
        xml_text, fetch_error = _decode_resource(
            response, {"application/xml", "text/xml"}
        )
        if fetch_error:
            sitemap_reports.append({
                "url": url,
                "valid": False,
                "errors": [fetch_error],
                "warnings": [],
            })
            message = f"Sitemap {url}: {fetch_error}"
            (warnings if optional_fallback else errors).append(message)
            return

        try:
            report = validate_sitemap_xml(xml_text)
        except ValueError as error:
            message = str(error)
            sitemap_reports.append({
                "url": url,
                "valid": False,
                "errors": [message],
                "warnings": [],
            })
            detail = f"Sitemap {url}: {message}"
            (warnings if optional_fallback else errors).append(detail)
            return

        sitemap_reports.append({"url": url, **report})
        remaining_entries = max(0, MAX_TOTAL_SITEMAP_ENTRIES - sitemap_entry_count)
        sitemap_entry_count += report["entry_count"]
        if report["entry_count"] > remaining_entries or sitemap_entry_count >= MAX_TOTAL_SITEMAP_ENTRIES:
            note_safety_limits()
        if not report["valid"]:
            target = warnings if optional_fallback else errors
            target.extend(f"Sitemap {url}: {item}" for item in report["errors"])
            return
        if is_child and report["kind"] != "urlset":
            errors.append(f"Child sitemap {url} unexpectedly contains another sitemap index.")
            return

        valid_sitemap_count += 1
        warnings.extend(f"Sitemap {url}: {item}" for item in report["warnings"])
        if report["kind"] == "urlset":
            page_urls.extend(report["accepted_urls"][:remaining_entries])
            return

        if remaining_entries <= 0:
            return
        child_urls = report["accepted_urls"]
        if len(child_urls) > MAX_SITEMAP_CHILDREN:
            warnings.append(
                f"Sitemap index {url} has {len(child_urls)} children; only the first {MAX_SITEMAP_CHILDREN} were checked."
            )
        for child_url in child_urls[:MAX_SITEMAP_CHILDREN]:
            if sitemap_fetch_count >= MAX_SITEMAP_FETCHES or sitemap_entry_count >= MAX_TOTAL_SITEMAP_ENTRIES:
                note_safety_limits()
                break
            inspect_sitemap(child_url, is_child=True)

    for sitemap_url in sitemap_candidates:
        if sitemap_fetch_count >= MAX_SITEMAP_FETCHES or sitemap_entry_count >= MAX_TOTAL_SITEMAP_ENTRIES:
            note_safety_limits()
            break
        page_count_before = len(page_urls)
        inspect_sitemap(
            sitemap_url,
            optional_fallback=using_fallback_sitemaps,
        )
        if using_fallback_sitemaps and len(page_urls) > page_count_before:
            break

    if valid_sitemap_count == 0:
        errors.append("No valid production sitemap could be found.")

    unique_page_urls = list(dict.fromkeys(page_urls))
    if not unique_page_urls:
        warnings.append("No canonical page URLs were found in the checked sitemap files.")

    page_results = []
    for page_url in unique_page_urls[:MAX_PAGE_SAMPLES]:
        response = fetch(page_url, MAX_HTML_BYTES, {"text/html", "application/xhtml+xml"})
        html_text, fetch_error = _decode_resource(
            response, {"text/html", "application/xhtml+xml"}
        )
        if fetch_error:
            page_results.append({
                "url": page_url,
                "valid": False,
                "errors": [fetch_error],
                "warnings": [],
            })
            errors.append(f"Page {page_url}: {fetch_error}")
            continue
        try:
            result = audit_page_indexability(
                html_text,
                requested_url=page_url,
                response_status=response["status"],
                response_headers=response.get("headers", {}),
            )
        except ValueError as error:
            result = {
                "valid": False,
                "errors": [str(error)],
                "warnings": [],
            }
        page_results.append({"url": page_url, **result})
        errors.extend(
            f"Page {page_url}: {item}" for item in result.get("errors", [])
        )
        warnings.extend(
            f"Page {page_url}: {item}" for item in result.get("warnings", [])
        )

    if len(unique_page_urls) > MAX_PAGE_SAMPLES:
        warnings.append(
            f"Only the first {MAX_PAGE_SAMPLES} of {len(unique_page_urls)} sitemap pages were sampled."
        )

    valid_page_count = sum(item.get("valid") is True for item in page_results)
    return {
        "valid": (
            robots_report.get("valid") is True
            and valid_sitemap_count > 0
            and bool(page_results)
            and valid_page_count == len(page_results)
            and not errors
        ),
        "robots": robots_report,
        "sitemaps": sitemap_reports,
        "sitemap_page_url_count": len(unique_page_urls),
        "sitemap_fetch_count": sitemap_fetch_count,
        "sitemap_fetch_limit": MAX_SITEMAP_FETCHES,
        "sitemap_entry_count": sitemap_entry_count,
        "sitemap_entry_limit": MAX_TOTAL_SITEMAP_ENTRIES,
        "page_sample_limit": MAX_PAGE_SAMPLES,
        "page_sample_count": len(page_results),
        "indexable_page_sample_count": valid_page_count,
        "page_samples": page_results,
        "errors": errors,
        "warnings": warnings,
        "automatic_changes_allowed": False,
        "indexing_guaranteed": False,
    }


def audit_public_inventory(inventory):
    """Audit published content links and required legal pages without writes."""
    if not isinstance(inventory, list) or len(inventory) > MAX_INVENTORY_ITEMS:
        raise ValueError("Published site inventory is invalid or exceeds its safe limit.")

    affiliate_tracking_links = []
    insecure_http_links = []
    staging_links = []
    unsafe_scheme_links = []
    owner_review_required_content = []
    total_links = 0
    post_count = 0
    page_count = 0

    for item in inventory:
        if not isinstance(item, dict):
            raise ValueError("Published site inventory contains an invalid item.")
        item_id = item.get("id")
        if (
            not isinstance(item_id, int)
            or isinstance(item_id, bool)
            or item_id <= 0
            or item.get("status") != "publish"
            or not isinstance(item.get("title"), str)
            or not item.get("title", "").strip()
            or not isinstance(item.get("slug"), str)
        ):
            raise ValueError("Published site inventory contains an invalid or non-public record.")
        item_type = item.get("type")
        if item_type == "post":
            post_count += 1
        elif item_type == "page":
            page_count += 1
        else:
            raise ValueError("Published site inventory contains an unknown content type.")

        content_text = item.get("content_text", "")
        if (
            not isinstance(content_text, str)
            or len(content_text) > MAX_CONTENT_TEXT_LENGTH
        ):
            raise ValueError("Published content text is invalid or exceeds its safe limit.")
        normalized_content = content_text.casefold()
        found_markers = [
            marker for marker in OWNER_REVIEW_MARKERS
            if marker in normalized_content
        ]
        if found_markers:
            owner_review_required_content.append({
                "content_type": item_type,
                "content_id": item_id,
                "title": item["title"],
                "slug": item["slug"],
                "markers": found_markers,
            })

        links = item.get("links", [])
        if not isinstance(links, list) or len(links) > 500:
            raise ValueError("Published content contains an invalid link list.")
        total_links += len(links)

        for href in links:
            if not isinstance(href, str) or not href.strip() or len(href) > 2048:
                unsafe_scheme_links.append({
                    "content_type": item_type,
                    "content_id": item.get("id"),
                    "title": item.get("title"),
                    "href": "[invalid or oversized link]",
                })
                continue

            href = href.strip()
            reference = {
                "content_type": item_type,
                "content_id": item.get("id"),
                "title": item.get("title"),
                "href": href,
            }
            if _is_affiliate_or_tracking_url(href):
                affiliate_tracking_links.append(reference)

            try:
                parsed = urlsplit(href)
                host = (parsed.hostname or "").casefold().rstrip(".")
            except ValueError:
                unsafe_scheme_links.append(reference)
                continue

            if parsed.scheme.casefold() == "http":
                insecure_http_links.append(reference)
            if host == STAGING_HOST:
                staging_links.append(reference)
            if parsed.scheme and parsed.scheme.casefold() not in {"http", "https", "mailto"}:
                unsafe_scheme_links.append(reference)

    legal = audit_legal_pages(inventory)
    return {
        "mode": "read_only_public_inventory",
        "site_url": PRODUCTION_SITE_URL,
        "inventory_status": "available",
        "published_posts": post_count,
        "published_pages": page_count,
        "total_links": total_links,
        "affiliate_or_tracking_link_count": len(affiliate_tracking_links),
        "affiliate_or_tracking_links": affiliate_tracking_links,
        "insecure_http_link_count": len(insecure_http_links),
        "insecure_http_links": insecure_http_links,
        "staging_link_count": len(staging_links),
        "staging_links": staging_links,
        "unsafe_scheme_link_count": len(unsafe_scheme_links),
        "unsafe_scheme_links": unsafe_scheme_links,
        "owner_review_required_count": len(owner_review_required_content),
        "owner_review_required_content": owner_review_required_content,
        "legal_pages": legal,
        "automatic_changes_allowed": False,
        "limitations": [
            "Only publicly published WordPress posts and pages are visible.",
            "Private drafts are not included in the public inventory.",
            "This audit does not verify Google Search Console, AdSense approval, cookie consent, or actual search-engine indexing.",
            "A detected link is reported for owner review; this tool never edits or removes it.",
        ],
    }


def audit_live_production_site():
    report = audit_live_seo_resources()
    try:
        inventory = WordPressPublicInventory(PRODUCTION_SITE_URL).fetch()
        inventory_report = audit_public_inventory(inventory)
    except Exception as error:
        # Preserve a machine-readable partial report when the public WordPress
        # REST endpoint is unavailable. A failed inventory must never crash the
        # report printer or be mistaken for an empty/clean site.
        failure = (
            f"Public WordPress inventory failed: {type(error).__name__}: "
            f"{str(error) or 'No additional error detail.'}"
        )
        inventory_report = {
            "mode": "read_only_public_inventory",
            "site_url": PRODUCTION_SITE_URL,
            "inventory_available": False,
            "inventory_status": "unavailable",
            "error": failure,
            "published_posts": None,
            "published_pages": None,
            "total_links": None,
            "affiliate_or_tracking_link_count": None,
            "insecure_http_link_count": None,
            "staging_link_count": None,
            "unsafe_scheme_link_count": None,
            "legal_pages": {
                "available": False,
                "published_count": None,
                "missing_count": None,
                "error": failure,
            },
            "automatic_changes_allowed": False,
        }
    else:
        inventory_report["inventory_available"] = True
    inventory_report["technical_seo"] = report
    return inventory_report


def main():
    report = audit_live_production_site()
    output = Path("site-readonly-audit-report.json")
    output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Public posts: {report.get('published_posts', 'unavailable')}")
    print(f"Public pages: {report.get('published_pages', 'unavailable')}")
    print(f"Links inspected: {report.get('total_links', 'unavailable')}")
    print(f"Affiliate/tracking links flagged: {report.get('affiliate_or_tracking_link_count', 'unavailable')}")
    print(f"Insecure HTTP links flagged: {report.get('insecure_http_link_count', 'unavailable')}")
    print(f"Staging links flagged: {report.get('staging_link_count', 'unavailable')}")
    print(f"Unsafe-scheme links flagged: {report.get('unsafe_scheme_link_count', 'unavailable')}")
    print(
        "Published content with unresolved owner-review markers: "
        f"{report.get('owner_review_required_count', 'unavailable')}"
    )
    legal_pages = report.get("legal_pages")
    if isinstance(legal_pages, dict) and isinstance(legal_pages.get("published_count"), int):
        print(f"Legal pages published: {legal_pages['published_count']}/7")
        print(f"Legal pages missing review: {legal_pages.get('missing_count', 'unavailable')}")
    else:
        print("Legal pages published: unavailable (public inventory could not be read)")
    technical = report.get("technical_seo", {})
    print(f"robots.txt valid: {technical.get('robots', {}).get('valid', False)}")
    print(f"Technical SEO audit valid: {technical.get('valid', False)}")
    print(f"Canonical/noindex pages sampled: {technical.get('indexable_page_sample_count', 0)}/{technical.get('page_sample_count', 0)}")
    print("WordPress writes: 0")
    print("Public publishing: 0")
    print("Automatic changes allowed: false")
    print(f"Report file: {output}")
    if report.get("inventory_available") is False:
        print(f"Public inventory error: {report.get('error', 'unknown error')}")
        raise SystemExit("Audit incomplete: public WordPress inventory was unavailable; partial report was saved.")
    if isinstance(technical, dict) and technical.get("valid") is False:
        raise SystemExit(
            "Technical SEO audit found one or more indexability errors; "
            "the JSON report was saved for review."
        )


if __name__ == "__main__":
    main()
