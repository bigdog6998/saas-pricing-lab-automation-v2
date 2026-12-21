"""Offline validators for production robots.txt and XML sitemaps.

These helpers validate downloaded content only. They do not fetch URLs, edit
WordPress, submit sitemaps, or notify search engines.
"""
from __future__ import annotations

from datetime import date, datetime
import re
from urllib.parse import urlsplit
from xml.etree import ElementTree

CANONICAL_HOST = "saaspricinglab.com"
MAX_ROBOTS_BYTES = 256 * 1024
MAX_SITEMAP_BYTES = 10 * 1024 * 1024
MAX_SITEMAP_ENTRIES = 50_000
MAX_URL_LENGTH = 2_048

_URLSET = "{http://www.sitemaps.org/schemas/sitemap/0.9}urlset"
_SITEMAP_INDEX = "{http://www.sitemaps.org/schemas/sitemap/0.9}sitemapindex"
_URL = "{http://www.sitemaps.org/schemas/sitemap/0.9}url"
_SITEMAP = "{http://www.sitemaps.org/schemas/sitemap/0.9}sitemap"
_LOC = "{http://www.sitemaps.org/schemas/sitemap/0.9}loc"
_LASTMOD = "{http://www.sitemaps.org/schemas/sitemap/0.9}lastmod"


def _text(value, maximum):
    if isinstance(value, bytes):
        if len(value) > maximum:
            raise ValueError("Input exceeds the allowed size limit.")
        try:
            return value.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise ValueError("Input must be valid UTF-8.") from error
    if not isinstance(value, str):
        raise ValueError("Input must be text or UTF-8 bytes.")
    if len(value.encode("utf-8")) > maximum:
        raise ValueError("Input exceeds the allowed size limit.")
    return value


def _canonical_url(value):
    if not isinstance(value, str) or not value or len(value) > MAX_URL_LENGTH:
        return False
    if any(character.isspace() or ord(character) < 32 for character in value):
        return False
    try:
        parsed = urlsplit(value)
        return (
            parsed.scheme == "https"
            and parsed.hostname == CANONICAL_HOST
            and parsed.port in (None, 443)
            and parsed.username is None
            and parsed.password is None
            and parsed.query == ""
            and parsed.fragment == ""
            and parsed.path.startswith("/")
            and parsed.netloc.lower() == CANONICAL_HOST
            and "\\" not in parsed.path
            and "//" not in parsed.path
            and not re.search(r"%(?:2e|2f|5c)", parsed.path, flags=re.IGNORECASE)
            and all(part not in {".", ".."} for part in parsed.path.split("/"))
        )
    except ValueError:
        return False


def _valid_lastmod(value):
    if not isinstance(value, str) or not value.strip():
        return False
    candidate = value.strip()
    try:
        date.fromisoformat(candidate)
        return True
    except ValueError:
        pass
    try:
        parsed = datetime.fromisoformat(candidate.replace("Z", "+00:00"))
        return parsed.tzinfo is not None and parsed.utcoffset() is not None
    except (ValueError, OverflowError):
        return False


def validate_sitemap_xml(xml_content, *, canonical_host=CANONICAL_HOST):
    """Validate a sitemap or sitemap index without making network requests.

    The canonical host is fixed to the production site to prevent accidental
    staging or third-party URL acceptance.
    """
    if canonical_host != CANONICAL_HOST:
        raise ValueError("Only the configured production canonical host is supported.")
    raw = _text(xml_content, MAX_SITEMAP_BYTES)
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", raw, flags=re.IGNORECASE):
        raise ValueError("Sitemap XML must not contain a DTD or entity declaration.")
    try:
        root = ElementTree.fromstring(raw)
    except (ElementTree.ParseError, RecursionError) as error:
        raise ValueError("Sitemap XML is malformed or exceeds parser nesting limits.") from error

    if root.tag not in (_URLSET, _SITEMAP_INDEX):
        raise ValueError("XML root must be a standard sitemap urlset or sitemapindex.")

    is_index = root.tag == _SITEMAP_INDEX
    expected_entry_tag = _SITEMAP if is_index else _URL
    entries = list(root)
    if len(entries) > MAX_SITEMAP_ENTRIES:
        raise ValueError("Sitemap contains too many entries.")

    errors = []
    warnings = []
    locations = []
    seen = set()
    for index, entry in enumerate(entries):
        if entry.tag != expected_entry_tag:
            errors.append(f"Entry {index + 1} has an invalid sitemap element.")
            continue
        loc_nodes = entry.findall(_LOC)
        if len(loc_nodes) != 1 or not (loc_nodes[0].text or "").strip():
            errors.append(f"Entry {index + 1} must contain exactly one non-empty loc.")
            continue
        location = loc_nodes[0].text.strip()
        if not _canonical_url(location):
            errors.append(f"Entry {index + 1} is not a canonical production HTTPS URL.")
            continue
        if location in seen:
            errors.append(f"Duplicate sitemap URL at entry {index + 1}.")
            continue
        seen.add(location)
        locations.append(location)

        lastmods = entry.findall(_LASTMOD)
        if len(lastmods) > 1:
            errors.append(f"Entry {index + 1} has multiple lastmod values.")
        elif lastmods and not _valid_lastmod(lastmods[0].text):
            errors.append(f"Entry {index + 1} has an invalid lastmod value.")

    if not entries:
        warnings.append("Sitemap contains no entries.")
    if is_index:
        warnings.append(
            "This is a sitemap index; each child sitemap must be fetched and validated separately."
        )
    warnings.append(
        "Syntactically valid lastmod values are not proof that modification dates are truthful."
    )
    return {
        "valid": not errors,
        "kind": "sitemap_index" if is_index else "urlset",
        "entry_count": len(entries),
        "accepted_urls": locations,
        "errors": errors,
        "warnings": warnings,
    }


def validate_robots_txt(content, *, expected_sitemap_url=None):
    """Inspect robots directives and sitemap declarations for common blockers."""
    text = _text(content, MAX_ROBOTS_BYTES)
    # WordPress core and SEO plugins use different valid sitemap paths.
    # Only enforce a specific path when the caller explicitly supplies one.
    expected = expected_sitemap_url
    if expected is not None and not _canonical_url(expected):
        raise ValueError("Expected sitemap URL must be a canonical production HTTPS URL.")

    errors = []
    warnings = []
    sitemaps = []
    current_agents = []
    group_has_directive = False

    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        name, value = (part.strip() for part in line.split(":", 1))
        name = name.casefold()
        if name == "user-agent":
            if group_has_directive:
                current_agents = []
                group_has_directive = False
            if value:
                current_agents.append(value.casefold())
        elif name == "sitemap":
            sitemaps.append(value)
        elif name in {"allow", "disallow", "crawl-delay"}:
            group_has_directive = True
            if name == "disallow" and value == "/" and "*" in current_agents:
                errors.append("A global User-agent: * group disallows the entire site.")

    for sitemap in sitemaps:
        if not _canonical_url(sitemap):
            errors.append("robots.txt declares a noncanonical or unsafe sitemap URL.")
    if expected is not None and expected not in sitemaps:
        warnings.append("The expected production sitemap URL is not declared in robots.txt.")
    if not sitemaps:
        warnings.append("robots.txt does not declare a Sitemap directive.")

    return {
        "valid": not errors,
        "sitemaps": sitemaps,
        "expected_sitemap_url": expected,
        "errors": errors,
        "warnings": warnings,
    }
