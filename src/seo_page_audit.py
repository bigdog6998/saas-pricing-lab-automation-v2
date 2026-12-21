"""Offline page-level SEO/indexability checks for captured HTTP responses.

No network requests are made. Callers must obtain response status, headers,
and HTML through an explicitly approved read-only mechanism.
"""
from __future__ import annotations

from html.parser import HTMLParser
import re

from .seo_audit import CANONICAL_HOST, _canonical_url, _text

MAX_HTML_BYTES = 5 * 1024 * 1024


class _PageMetadataParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.canonical_hrefs = []
        self.robots_directives = []
        self.meta_refresh_count = 0
        self.titles = []
        self.h1_count = 0
        self._in_title = False
        self._title_parts = []

    def handle_starttag(self, tag, attrs):
        values = {name.casefold(): value for name, value in attrs if name}
        tag = tag.casefold()
        if tag == "link":
            rel = (values.get("rel") or "").casefold().split()
            href = values.get("href")
            if "canonical" in rel and isinstance(href, str):
                self.canonical_hrefs.append(href.strip())
        elif tag == "meta":
            name = (values.get("name") or "").casefold().strip()
            content = values.get("content")
            if name in {"robots", "googlebot", "bingbot"} and isinstance(content, str):
                self.robots_directives.append(content.casefold())
            http_equiv = (values.get("http-equiv") or "").casefold().strip()
            if http_equiv == "refresh":
                self.meta_refresh_count += 1
        elif tag == "title":
            self._in_title = True
            self._title_parts = []
        elif tag == "h1":
            self.h1_count += 1

    def handle_endtag(self, tag):
        if tag.casefold() == "title" and self._in_title:
            self.titles.append(" ".join("".join(self._title_parts).split()))
            self._in_title = False
            self._title_parts = []

    def handle_data(self, data):
        if self._in_title:
            self._title_parts.append(data)


def _contains_noindex(value):
    if not isinstance(value, str):
        return False
    return re.search(
        r"(?:^|[,\s;:])(?:noindex|none)(?:$|[,\s;:])",
        value,
        flags=re.IGNORECASE,
    ) is not None


def audit_page_indexability(
    html_content,
    *,
    requested_url,
    response_status=200,
    response_headers=None,
):
    """Check status, canonical tags, and crawler noindex directives.

    A valid result means the captured response has no obvious technical
    indexability blocker. It does not prove that search engines will index it.
    """
    if not isinstance(requested_url, str) or not _canonical_url(requested_url):
        raise ValueError(
            f"Requested URL must be canonical HTTPS on {CANONICAL_HOST}."
        )
    raw = _text(html_content, MAX_HTML_BYTES)
    if isinstance(response_status, bool) or not isinstance(response_status, int):
        raise ValueError("HTTP response status must be an integer.")
    if response_headers is None:
        response_headers = {}
    if not isinstance(response_headers, dict):
        raise ValueError("HTTP response headers must be a mapping.")

    errors = []
    warnings = []
    parser = _PageMetadataParser()
    try:
        parser.feed(raw)
        parser.close()
    except (ValueError, AssertionError) as error:
        raise ValueError("HTML response could not be parsed.") from error

    if response_status != 200:
        errors.append(f"Page response status is {response_status}, not 200.")

    if len(parser.canonical_hrefs) != 1:
        errors.append(
            "Page must contain exactly one canonical link element."
        )
    elif not _canonical_url(parser.canonical_hrefs[0]):
        errors.append("Canonical link is not a production HTTPS URL.")
    elif parser.canonical_hrefs[0] != requested_url:
        errors.append("Canonical link does not match the requested page URL.")

    for directive in parser.robots_directives:
        if _contains_noindex(directive):
            errors.append("HTML robots metadata contains a noindex directive.")
            break

    if parser.meta_refresh_count:
        errors.append("HTML contains a meta refresh directive that can redirect visitors away from the requested page.")

    x_robots = ""
    for name, value in response_headers.items():
        if isinstance(name, str) and name.casefold() == "x-robots-tag":
            if isinstance(value, str):
                x_robots += "," + value
            elif isinstance(value, (list, tuple)):
                x_robots += "," + ",".join(
                    item for item in value if isinstance(item, str)
                )
    if _contains_noindex(x_robots):
        errors.append("X-Robots-Tag response header contains noindex.")

    if not any(title.strip() for title in parser.titles):
        warnings.append("Page has no non-empty title element.")
    if parser.h1_count == 0:
        warnings.append("Page has no H1 heading.")
    elif parser.h1_count > 1:
        warnings.append("Page contains multiple H1 headings.")

    return {
        "valid": not errors,
        "indexable_signals_present": not errors,
        "requested_url": requested_url,
        "canonical_urls": parser.canonical_hrefs,
        "title_count": len([title for title in parser.titles if title.strip()]),
        "h1_count": parser.h1_count,
        "errors": errors,
        "warnings": warnings,
    }
