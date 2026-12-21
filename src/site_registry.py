"""Validated, secret-free registry for future multi-site operation."""
import json
import os
import re
from pathlib import Path
from urllib.parse import urlparse

from .official_sources import normalize_hostname

DEFAULT_REGISTRY = Path("config/sites.json")
SITE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
MAX_REGISTRY_BYTES = 1_000_000


def _reject_json_constant(value):
    raise ValueError(f"Invalid JSON constant: {value}")


class SiteRegistryError(ValueError):
    pass


def _https_url(value, field, site_id):
    if not isinstance(value, str) or not value:
        raise SiteRegistryError(f"{field} is required for site {site_id}.")
    if any(character.isspace() or ord(character) < 32 or ord(character) == 127 for character in value) or "\\" in value:
        raise SiteRegistryError(f"{field} must be a clean HTTPS URL for site {site_id}.")
    try:
        parsed = urlparse(value)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as error:
        raise SiteRegistryError(
            f"{field} must be a clean HTTPS URL for site {site_id}."
        ) from error
    if (
        parsed.scheme != "https"
        or not hostname
        or (port is not None and not 1 <= port <= 65535)
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise SiteRegistryError(f"{field} must be a clean HTTPS URL for site {site_id}.")
    return value.rstrip("/")


def _reject_symlinked_path_components(path):
    """Keep the configuration read confined to its explicitly named path."""
    absolute = Path(os.path.abspath(os.fspath(path)))
    current = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        current = current / part
        if current.is_symlink():
            raise SiteRegistryError("Site registry path must not contain a symbolic link.")
    return absolute


def load_sites(path=DEFAULT_REGISTRY):
    try:
        safe_path = _reject_symlinked_path_components(path)
        with safe_path.open("rb") as handle:
            raw = handle.read(MAX_REGISTRY_BYTES + 1)
        if len(raw) > MAX_REGISTRY_BYTES:
            raise SiteRegistryError("Site registry exceeds its allowed size.")
        data = json.loads(
            raw.decode("utf-8"),
            parse_constant=_reject_json_constant,
        )
    except FileNotFoundError as error:
        raise SiteRegistryError("Site registry is missing.") from error
    except SiteRegistryError:
        raise
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError) as error:
        raise SiteRegistryError("Site registry cannot be read or parsed.") from error

    if (
        not isinstance(data, dict)
        or isinstance(data.get("schema_version"), bool)
        or data.get("schema_version") != 1
    ):
        raise SiteRegistryError("Site registry schema is unsupported.")
    sites = data.get("sites")
    if not isinstance(sites, list) or not sites:
        raise SiteRegistryError("Site registry must contain at least one site.")

    normalized = []
    seen_ids = set()
    seen_domains = set()
    for item in sites:
        if not isinstance(item, dict):
            raise SiteRegistryError("Every site registry entry must be an object.")
        site_id = item.get("site_id")
        if not isinstance(site_id, str) or not SITE_ID_PATTERN.fullmatch(site_id):
            raise SiteRegistryError("Every site must have a valid lowercase site_id.")
        if site_id in seen_ids:
            raise SiteRegistryError(f"Duplicate site_id: {site_id}.")
        seen_ids.add(site_id)

        public_url = _https_url(item.get("public_url"), "public_url", site_id)
        public_domain = normalize_hostname(urlparse(public_url).hostname)
        if public_domain in seen_domains:
            raise SiteRegistryError(f"Duplicate public domain: {public_domain}.")
        seen_domains.add(public_domain)

        gemini_site_id = item.get("gemini_site_id", site_id)
        if not isinstance(gemini_site_id, str) or not SITE_ID_PATTERN.fullmatch(gemini_site_id):
            raise SiteRegistryError(f"Invalid gemini_site_id for site {site_id}.")
        enabled = item.get("enabled", False)
        automation_enabled = item.get("automation_enabled", False)
        publishing_enabled = item.get("publishing_enabled", False)
        if any(not isinstance(value, bool) for value in (enabled, automation_enabled, publishing_enabled)):
            raise SiteRegistryError(f"Site permissions must be explicit booleans for {site_id}.")
        if (automation_enabled or publishing_enabled) and not enabled:
            raise SiteRegistryError(f"Disabled site {site_id} cannot enable automation or publishing.")

        staging_url = item.get("staging_url")
        if staging_url is not None:
            staging_url = _https_url(staging_url, "staging_url", site_id)
            if normalize_hostname(urlparse(staging_url).hostname) == public_domain:
                raise SiteRegistryError(f"Staging URL must not use the public host for site {site_id}.")

        display_name = item.get("display_name")
        if not isinstance(display_name, str) or not display_name.strip():
            raise SiteRegistryError(f"display_name is required for site {site_id}.")

        normalized.append({
            "site_id": site_id,
            "display_name": display_name.strip(),
            "public_url": public_url,
            "staging_url": staging_url,
            "gemini_site_id": gemini_site_id,
            "enabled": enabled,
            "automation_enabled": automation_enabled,
            "publishing_enabled": publishing_enabled,
        })
    return normalized


def enabled_sites(path=DEFAULT_REGISTRY):
    """Return only sites explicitly enabled; this registry does not activate them."""
    return [site for site in load_sites(path) if site["enabled"]]


if __name__ == "__main__":
    print(json.dumps(load_sites(), indent=2))
