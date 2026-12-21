import json

import pytest

from src.site_registry import SiteRegistryError, enabled_sites, load_sites


def write_registry(tmp_path, sites):
    path = tmp_path / "sites.json"
    path.write_text(json.dumps({"schema_version": 1, "sites": sites}), encoding="utf-8")
    return path


def valid_site(site_id="site-one", domain="one.example"):
    return {
        "site_id": site_id,
        "display_name": site_id.title(),
        "public_url": f"https://{domain}",
        "staging_url": f"https://staging.{domain}",
        "gemini_site_id": site_id,
        "enabled": False,
        "automation_enabled": False,
        "publishing_enabled": False,
    }


def test_default_registry_has_one_disabled_site():
    sites = load_sites()
    assert len(sites) == 1
    assert sites[0]["site_id"] == "saas-pricing-lab"
    assert sites[0]["enabled"] is False
    assert sites[0]["automation_enabled"] is False
    assert sites[0]["publishing_enabled"] is False
    assert enabled_sites() == []


def test_registry_accepts_multiple_distinct_disabled_sites(tmp_path):
    path = write_registry(tmp_path, [
        valid_site("site-one", "one.example"),
        valid_site("site-two", "two.example"),
    ])
    assert [site["site_id"] for site in load_sites(path)] == ["site-one", "site-two"]


def test_registry_rejects_duplicate_site_ids(tmp_path):
    path = write_registry(tmp_path, [
        valid_site("same", "one.example"),
        valid_site("same", "two.example"),
    ])
    with pytest.raises(SiteRegistryError, match="Duplicate site_id"):
        load_sites(path)


def test_registry_rejects_duplicate_public_domains(tmp_path):
    path = write_registry(tmp_path, [
        valid_site("one", "same.example"),
        valid_site("two", "same.example"),
    ])
    with pytest.raises(SiteRegistryError, match="Duplicate public domain"):
        load_sites(path)


@pytest.mark.parametrize("url", [
    "http://one.example",
    "https://user:pass@one.example",
    "https://one.example/path?token=x",
    "https://one.example/#fragment",
])
def test_registry_rejects_unsafe_public_urls(tmp_path, url):
    site = valid_site()
    site["public_url"] = url
    with pytest.raises(SiteRegistryError, match="clean HTTPS URL"):
        load_sites(write_registry(tmp_path, [site]))



@pytest.mark.parametrize("url", [
    "https://one.example:bad",
    "https://one.example:99999",
    "https://one.example:0",
    "https://one.example/path with spaces",
    "https://one.example\\\\@evil.example",
    "https://one.example/\\\\evil.example",
])
def test_registry_rejects_malformed_ports_and_whitespace(tmp_path, url):
    site = valid_site()
    site["public_url"] = url
    with pytest.raises(SiteRegistryError, match="clean HTTPS URL"):
        load_sites(write_registry(tmp_path, [site]))


def test_registry_rejects_public_domains_with_equivalent_trailing_dot(tmp_path):
    path = write_registry(tmp_path, [
        valid_site("one", "same.example"),
        valid_site("two", "same.example."),
    ])
    with pytest.raises(SiteRegistryError, match="Duplicate public domain"):
        load_sites(path)



def test_registry_rejects_www_and_apex_as_duplicate_domains(tmp_path):
    path = write_registry(tmp_path, [
        valid_site("one", "www.same.example"),
        valid_site("two", "same.example"),
    ])
    with pytest.raises(SiteRegistryError, match="Duplicate public domain"):
        load_sites(path)


def test_registry_rejects_staging_on_public_host(tmp_path):
    site = valid_site()
    site["staging_url"] = site["public_url"]
    with pytest.raises(SiteRegistryError, match="Staging URL"):
        load_sites(write_registry(tmp_path, [site]))


def test_disabled_site_cannot_enable_publishing_or_automation(tmp_path):
    site = valid_site()
    site["publishing_enabled"] = True
    with pytest.raises(SiteRegistryError, match="cannot enable"):
        load_sites(write_registry(tmp_path, [site]))


def test_registry_requires_explicit_boolean_permissions(tmp_path):
    site = valid_site()
    site["enabled"] = "yes"
    with pytest.raises(SiteRegistryError, match="explicit booleans"):
        load_sites(write_registry(tmp_path, [site]))


def test_registry_rejects_boolean_schema_version(tmp_path):
    path = tmp_path / "sites.json"
    path.write_text(
        json.dumps({"schema_version": True, "sites": [valid_site()]}),
        encoding="utf-8",
    )
    with pytest.raises(SiteRegistryError, match="schema is unsupported"):
        load_sites(path)


def test_registry_rejects_oversized_file_before_json_parsing(tmp_path):
    from src.site_registry import MAX_REGISTRY_BYTES

    path = tmp_path / "sites.json"
    path.write_bytes(b" " * (MAX_REGISTRY_BYTES + 1))
    with pytest.raises(SiteRegistryError, match="exceeds its allowed size"):
        load_sites(path)



def test_registry_rejects_symlinked_registry_file(tmp_path):
    target = write_registry(tmp_path, [valid_site()])
    link = tmp_path / "linked-sites.json"
    link.symlink_to(target)
    with pytest.raises(SiteRegistryError, match="symbolic link"):
        load_sites(link)


def test_registry_rejects_symlinked_parent_directory(tmp_path):
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    write_registry(real_dir, [valid_site()])
    link_dir = tmp_path / "linked"
    link_dir.symlink_to(real_dir, target_is_directory=True)
    with pytest.raises(SiteRegistryError, match="symbolic link"):
        load_sites(link_dir / "sites.json")
