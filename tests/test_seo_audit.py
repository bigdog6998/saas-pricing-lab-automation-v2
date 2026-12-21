import pytest

from src.seo_audit import validate_robots_txt, validate_sitemap_xml


NS = "http://www.sitemaps.org/schemas/sitemap/0.9"


def test_valid_sitemap_urlset_accepts_only_canonical_urls():
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
    <urlset xmlns="{NS}">
      <url><loc>https://saaspricinglab.com/</loc><lastmod>2026-12-13</lastmod></url>
      <url><loc>https://saaspricinglab.com/crm-pricing/</loc>
        <lastmod>2026-12-13T12:30:00+00:00</lastmod></url>
    </urlset>"""
    result = validate_sitemap_xml(xml)
    assert result["valid"] is True
    assert result["kind"] == "urlset"
    assert result["entry_count"] == 2
    assert len(result["accepted_urls"]) == 2


@pytest.mark.parametrize(
    "url",
    [
        "http://saaspricinglab.com/post/",
        "https://staging.saaspricinglab.com/post/",
        "https://www.saaspricinglab.com/post/",
        "https://example.com/post/",
        "https://saaspricinglab.com/post/?preview=true",
        "https://saaspricinglab.com/post/#section",
        "https://user@saaspricinglab.com/post/",
        "https://saaspricinglab.com:8443/post/",
        "https://saaspricinglab.com/a/../post/",
        "https://saaspricinglab.com/a%2fpost/",
        "https://saaspricinglab.com//post/",
    ],
)
def test_sitemap_rejects_noncanonical_urls(url):
    xml = f'<urlset xmlns="{NS}"><url><loc>{url}</loc></url></urlset>'
    result = validate_sitemap_xml(xml)
    assert result["valid"] is False
    assert result["accepted_urls"] == []


def test_sitemap_rejects_duplicate_urls_and_bad_lastmod():
    xml = f"""<urlset xmlns="{NS}">
      <url><loc>https://saaspricinglab.com/a/</loc><lastmod>yesterday</lastmod></url>
      <url><loc>https://saaspricinglab.com/a/</loc></url>
    </urlset>"""
    result = validate_sitemap_xml(xml)
    assert result["valid"] is False
    assert any("invalid lastmod" in error for error in result["errors"])
    assert any("Duplicate" in error for error in result["errors"])


def test_sitemap_index_is_recognized_and_warns_about_child_validation():
    xml = f"""<sitemapindex xmlns="{NS}">
      <sitemap><loc>https://saaspricinglab.com/post-sitemap.xml</loc></sitemap>
    </sitemapindex>"""
    result = validate_sitemap_xml(xml)
    assert result["valid"] is True
    assert result["kind"] == "sitemap_index"
    assert any("child sitemap" in warning for warning in result["warnings"])


def test_sitemap_index_validates_optional_lastmod():
    xml = f"""<sitemapindex xmlns="{NS}">
      <sitemap>
        <loc>https://saaspricinglab.com/post-sitemap.xml</loc>
        <lastmod>not-a-date</lastmod>
      </sitemap>
    </sitemapindex>"""
    result = validate_sitemap_xml(xml)
    assert result["valid"] is False
    assert any("invalid lastmod" in error for error in result["errors"])


def test_sitemap_rejects_wrong_root_and_malformed_xml():
    with pytest.raises(ValueError, match="root"):
        validate_sitemap_xml("<rss/>")
    with pytest.raises(ValueError, match="malformed"):
        validate_sitemap_xml("<urlset>")


def test_sitemap_converts_parser_recursion_failure_to_safe_validation_error(monkeypatch):
    from src import seo_audit

    def deeply_nested(_raw):
        raise RecursionError("parser nesting limit")

    monkeypatch.setattr(seo_audit.ElementTree, "fromstring", deeply_nested)
    with pytest.raises(ValueError, match="nesting limits"):
        validate_sitemap_xml("<urlset/>")


def test_sitemap_rejects_dtd_and_entity_declarations():
    xml = f'<!DOCTYPE urlset [<!ENTITY x "expanded">]><urlset xmlns="{NS}"></urlset>'
    with pytest.raises(ValueError, match="DTD or entity"):
        validate_sitemap_xml(xml)


def test_sitemap_enforces_size_limit():
    with pytest.raises(ValueError, match="size limit"):
        validate_sitemap_xml(" " * (10 * 1024 * 1024 + 1))


def test_robots_txt_flags_global_site_block_and_noncanonical_sitemap():
    robots = """User-agent: *
Disallow: /
Sitemap: https://staging.saaspricinglab.com/sitemap.xml
"""
    result = validate_robots_txt(robots)
    assert result["valid"] is False
    assert any("disallows the entire site" in error for error in result["errors"])
    assert any("noncanonical" in error for error in result["errors"])


def test_robots_txt_accepts_common_wordpress_admin_rule():
    robots = """User-agent: *
Disallow: /wp-admin/
Allow: /wp-admin/admin-ajax.php
Sitemap: https://saaspricinglab.com/sitemap_index.xml
"""
    result = validate_robots_txt(robots)
    assert result["valid"] is True
    assert result["sitemaps"] == ["https://saaspricinglab.com/sitemap_index.xml"]


def test_robots_txt_warns_when_sitemap_missing():
    result = validate_robots_txt("User-agent: *\nDisallow: /wp-admin/")
    assert result["valid"] is True
    assert any("does not declare a Sitemap directive" in warning for warning in result["warnings"])

def test_robots_txt_accepts_wordpress_core_sitemap_without_plugin_specific_expectation():
    robots = """User-agent: *
Allow: /
Sitemap: https://saaspricinglab.com/wp-sitemap.xml
"""
    result = validate_robots_txt(robots)
    assert result["valid"] is True
    assert result["sitemaps"] == ["https://saaspricinglab.com/wp-sitemap.xml"]
    assert not any("expected production sitemap" in warning for warning in result["warnings"])


def test_robots_txt_still_checks_an_explicitly_expected_sitemap():
    robots = "Sitemap: https://saaspricinglab.com/wp-sitemap.xml"
    result = validate_robots_txt(
        robots,
        expected_sitemap_url="https://saaspricinglab.com/sitemap_index.xml",
    )
    assert result["valid"] is True
    assert any("expected production sitemap" in warning for warning in result["warnings"])


def test_robots_rejects_unsafe_expected_sitemap():
    with pytest.raises(ValueError, match="canonical"):
        validate_robots_txt("", expected_sitemap_url="https://staging.saaspricinglab.com/sitemap.xml")
