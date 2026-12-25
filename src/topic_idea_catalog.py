"""Bounded persistent store for article ideas (not runnable article jobs).

Ideas remain inert until a separate source-validation step converts them into
the existing article-job schema. This module performs no network or model calls.
"""
import ipaddress
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlsplit


DEFAULT_CATALOG_PATH = Path("data/topic_ideas.json")
MAX_CATALOG_BYTES = 1_000_000
MAX_IDEAS = 5_000
MAX_TEXT_LENGTH = 500
MAX_SOURCE_URLS = 10
CATALOG_VERSION = 1
IDEA_STATUSES = {
    "proposed", "needs_sources", "validated", "queued",
    "completed", "rejected", "held",
}
REQUIRED_FIELDS = {
    "idea_id", "title", "primary_keyword", "category",
    "discovered_at", "status",
}
OPTIONAL_FIELDS = {
    "candidate_source_urls", "official_source_urls", "status_reason",
}


def _reject_json_constant(value):
    raise ValueError(f"Invalid JSON constant: {value}")


def _canonical_url(value):
    parsed = urlsplit(value)
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return parsed._replace(
        scheme="https",
        netloc=host,
        fragment="",
    ).geturl().rstrip("/")


def _validate_source_urls(value, field):
    if not isinstance(value, list) or len(value) > MAX_SOURCE_URLS:
        raise ValueError(f"Idea {field} must be a bounded list.")
    normalized = []
    for url in value:
        if not isinstance(url, str) or not url.strip() or len(url) > 2048:
            raise ValueError(f"Idea {field} contains an invalid URL.")
        parsed = urlsplit(url)
        if (
            parsed.scheme.lower() != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.port not in (None, 443)
            or any(ord(ch) < 32 or ch.isspace() for ch in url)
            or chr(92) in url
        ):
            raise ValueError(f"Idea {field} contains an unsafe URL.")
        hostname = parsed.hostname.lower().rstrip(".")
        try:
            address = ipaddress.ip_address(hostname)
        except ValueError:
            if (
                hostname == "localhost"
                or hostname.endswith((".localhost", ".local", ".internal"))
            ):
                raise ValueError(f"Idea {field} contains an unsafe URL.")
        else:
            if not address.is_global:
                raise ValueError(f"Idea {field} contains an unsafe URL.")
        normalized.append(url.strip())
    if len({_canonical_url(url) for url in normalized}) != len(normalized):
        raise ValueError(f"Idea {field} contains duplicate URLs.")
    return normalized


def validate_idea(idea):
    """Validate one inert idea record; never treat it as a runnable job."""
    if not isinstance(idea, dict):
        raise ValueError("An idea record must be an object.")
    keys = set(idea)
    if not REQUIRED_FIELDS.issubset(keys) or keys - REQUIRED_FIELDS - OPTIONAL_FIELDS:
        raise ValueError("An idea record has missing or unsupported fields.")

    text_fields = ("idea_id", "title", "primary_keyword", "category", "discovered_at")
    for field in text_fields:
        value = idea.get(field)
        if (
            not isinstance(value, str)
            or not value.strip()
            or len(value) > MAX_TEXT_LENGTH
            or any(ord(ch) < 32 for ch in value)
        ):
            raise ValueError(f"Idea {field} is invalid.")

    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,99}", idea["idea_id"]):
        raise ValueError("Idea ID must be a stable lowercase slug.")
    if idea["status"] not in IDEA_STATUSES:
        raise ValueError("Idea status is invalid.")

    reason = idea.get("status_reason", "")
    if not isinstance(reason, str) or len(reason) > MAX_TEXT_LENGTH:
        raise ValueError("Idea status reason is invalid.")

    return {
        "idea_id": idea["idea_id"],
        "title": idea["title"].strip(),
        "primary_keyword": idea["primary_keyword"].strip(),
        "category": idea["category"].strip(),
        "discovered_at": idea["discovered_at"].strip(),
        "status": idea["status"],
        "candidate_source_urls": _validate_source_urls(
            idea.get("candidate_source_urls", []), "candidate_source_urls"
        ),
        "official_source_urls": _validate_source_urls(
            idea.get("official_source_urls", []), "official_source_urls"
        ),
        "status_reason": reason.strip(),
    }


def validate_catalog(catalog):
    if not isinstance(catalog, dict) or set(catalog) != {"version", "ideas"}:
        raise ValueError("Topic idea catalogue has an invalid structure.")
    if catalog["version"] != CATALOG_VERSION:
        raise ValueError("Topic idea catalogue version is unsupported.")
    ideas = catalog["ideas"]
    if not isinstance(ideas, list) or len(ideas) > MAX_IDEAS:
        raise ValueError("Topic idea catalogue exceeds its record limit.")

    validated = [validate_idea(item) for item in ideas]
    ids = [item["idea_id"] for item in validated]
    if len(ids) != len(set(ids)):
        raise ValueError("Topic idea catalogue contains duplicate IDs.")
    return {"version": CATALOG_VERSION, "ideas": validated}


def load_catalog(path=DEFAULT_CATALOG_PATH):
    """Load a catalogue, returning an empty versioned store if none exists."""
    target = Path(path)
    if not target.exists():
        return {"version": CATALOG_VERSION, "ideas": []}
    if target.is_symlink():
        raise ValueError("Topic idea catalogue path must not be a symbolic link.")
    raw = target.read_bytes()
    if len(raw) > MAX_CATALOG_BYTES:
        raise ValueError("Topic idea catalogue exceeds its file-size limit.")
    try:
        parsed = json.loads(
            raw.decode("utf-8"),
            parse_constant=_reject_json_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError, ValueError) as error:
        raise ValueError("Topic idea catalogue is invalid JSON.") from error
    return validate_catalog(parsed)


def _idea_fingerprints(idea):
    title = " ".join(re.findall(r"[a-z0-9]+", idea["title"].casefold()))
    keyword = " ".join(re.findall(r"[a-z0-9]+", idea["primary_keyword"].casefold()))
    urls = {_canonical_url(url) for url in (
        idea["candidate_source_urls"] + idea["official_source_urls"]
    )}
    return title, keyword, urls


def merge_ideas(catalog, incoming):
    """Append only genuinely new ideas; existing statuses and records are immutable."""
    current = validate_catalog(catalog)
    if not isinstance(incoming, list):
        raise ValueError("Incoming ideas must be a list.")
    if len(current["ideas"]) + len(incoming) > MAX_IDEAS:
        raise ValueError("Merged topic idea catalogue exceeds its record limit.")

    result = list(current["ideas"])
    known_ids = {item["idea_id"] for item in result}
    fingerprints = [_idea_fingerprints(item) for item in result]
    added = []

    for raw in incoming:
        idea = validate_idea(raw)
        title, keyword, urls = _idea_fingerprints(idea)
        if idea["idea_id"] in known_ids:
            continue
        if any(
            title == saved_title
            or keyword == saved_keyword
            or bool(urls & saved_urls)
            for saved_title, saved_keyword, saved_urls in fingerprints
        ):
            continue
        result.append(idea)
        added.append(idea["idea_id"])
        known_ids.add(idea["idea_id"])
        fingerprints.append((title, keyword, urls))

    return {"version": CATALOG_VERSION, "ideas": result}, added


def save_catalog(catalog, path=DEFAULT_CATALOG_PATH):
    """Atomically save a validated catalogue without following a symlink."""
    validated = validate_catalog(catalog)
    encoded = (json.dumps(validated, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    if len(encoded) > MAX_CATALOG_BYTES:
        raise ValueError("Topic idea catalogue exceeds its file-size limit.")

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink():
        raise ValueError("Topic idea catalogue path must not be a symbolic link.")

    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{target.name}.",
        suffix=".tmp",
        dir=str(target.parent),
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, target)
        directory_fd = os.open(str(target.parent), os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        if os.path.exists(temporary_name):
            os.unlink(temporary_name)
    return target
