from src.site_readonly_audit import (
    PRODUCTION_SITE_URL,
    _fetch_public_resource,
    audit_live_seo_resources,
)


ROBOTS = """User-agent: *
Allow: /
Sitemap: https://saaspricinglab.com/sitemap_index.xml
"""

SITEMAP_INDEX = """<?xml version="1.0" encoding="UTF-8"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <sitemap><loc>https://saaspricinglab.com/post-sitemap.xml</loc></sitemap>
</sitemapindex>
"""

URLSET = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url>
    <loc>https://saaspricinglab.com/crm-pricing/</loc>
    <lastmod>2026-12-10</lastmod>
  </url>
</urlset>
"""

PAGE = """<!doctype html><html><head>
<title>CRM Pricing Guide</title>
<link rel="canonical" href="https://saaspricinglab.com/crm-pricing/">
<meta name="robots" content="index,follow">
</head><body><h1>CRM Pricing Guide</h1></body></html>
"""


def make_fetcher(page_html=PAGE, page_status=200, robots=ROBOTS, sitemap=SITEMAP_INDEX, child=URLSET):
    responses = {
        f"{PRODUCTION_SITE_URL}/robots.txt": {
            "status": 200, "media_type": "text/plain", "headers": {},
            "body": robots.encode("utf-8"), "error": None,
        },
        f"{PRODUCTION_SITE_URL}/sitemap_index.xml": {
            "status": 200, "media_type": "application/xml", "headers": {},
            "body": sitemap.encode("utf-8"), "error": None,
        },
        f"{PRODUCTION_SITE_URL}/post-sitemap.xml": {
            "status": 200, "media_type": "application/xml", "headers": {},
            "body": child.encode("utf-8"), "error": None,
        },
        f"{PRODUCTION_SITE_URL}/crm-pricing/": {
            "status": page_status, "media_type": "text/html", "headers": {},
            "body": page_html.encode("utf-8"), "error": None,
        },
        f"{PRODUCTION_SITE_URL}/wp-sitemap.xml": {
            "status": 404, "media_type": "text/html", "headers": {},
            "body": b"not found", "error": None,
        },
    }

    def fetch(url, max_bytes, allowed_media_types):
        return responses.get(url, {
            "status": 404, "media_type": "text/html", "headers": {},
            "body": b"not found", "error": None,
        })

    return fetch


def test_live_seo_audit_validates_robots_sitemap_and_page_sample():
    report = audit_live_seo_resources(fetcher=make_fetcher())
    assert report["valid"] is True
    assert report["robots"]["valid"] is True
    assert report["sitemap_page_url_count"] == 1
    assert report["page_sample_count"] == 1
    assert report["indexable_page_sample_count"] == 1
    assert report["automatic_changes_allowed"] is False
    assert report["indexing_guaranteed"] is False

def test_live_seo_audit_accepts_declared_wordpress_core_sitemap_without_false_warning():
    robots = """User-agent: *
Allow: /
Sitemap: https://saaspricinglab.com/wp-sitemap.xml
"""
    base = make_fetcher(robots=robots)

    def fetch(url, max_bytes, allowed_media_types):
        if url.endswith("/wp-sitemap.xml"):
            return {
                "status": 200, "media_type": "application/xml", "headers": {},
                "body": URLSET.encode("utf-8"), "error": None,
            }
        return base(url, max_bytes, allowed_media_types)

    report = audit_live_seo_resources(fetcher=fetch)
    assert report["valid"] is True
    assert report["robots"]["valid"] is True
    assert report["robots"]["sitemaps"] == ["https://saaspricinglab.com/wp-sitemap.xml"]
    assert not any("expected production sitemap" in item for item in report["warnings"])


def test_live_seo_audit_flags_noindex_page_metadata():
    noindex_page = PAGE.replace(
        'content="index,follow"',
        'content="noindex,follow"',
    )
    report = audit_live_seo_resources(fetcher=make_fetcher(page_html=noindex_page))
    assert report["valid"] is False
    assert any("noindex" in item.casefold() for item in report["errors"])


def test_live_seo_audit_flags_global_robots_block():
    blocked_robots = """User-agent: *
Disallow: /
Sitemap: https://saaspricinglab.com/sitemap_index.xml
"""
    report = audit_live_seo_resources(fetcher=make_fetcher(robots=blocked_robots))
    assert report["valid"] is False
    assert any("disallows the entire site" in item for item in report["errors"])


def test_live_seo_audit_flags_non_200_page_sample():
    report = audit_live_seo_resources(fetcher=make_fetcher(page_status=404))
    assert report["valid"] is False
    assert any("HTTP status 404" in item for item in report["errors"])


def test_live_seo_audit_rejects_staging_urls_in_sitemap():
    staging_urlset = URLSET.replace(
        "https://saaspricinglab.com/crm-pricing/",
        "https://staging.saaspricinglab.com/crm-pricing/",
    )
    report = audit_live_seo_resources(
        fetcher=make_fetcher(sitemap=staging_urlset)
    )
    assert report["valid"] is False
    assert any("canonical production HTTPS" in item for item in report["errors"])


def test_live_seo_audit_reports_missing_robots_and_falls_back_to_common_sitemaps():
    fetch = make_fetcher()

    def missing_robots(url, max_bytes, allowed_media_types):
        if url.endswith("/robots.txt"):
            return {
                "status": 404, "media_type": "text/plain", "headers": {},
                "body": b"", "error": None,
            }
        return fetch(url, max_bytes, allowed_media_types)

    report = audit_live_seo_resources(fetcher=missing_robots)
    assert report["valid"] is False
    assert any("robots.txt" in item for item in report["errors"])
    assert report["sitemap_page_url_count"] == 1


def test_resource_fetcher_rejects_noncanonical_host_without_network_access():
    result = _fetch_public_resource(
        "https://staging.saaspricinglab.com/robots.txt",
        1024,
        {"text/plain"},
    )
    assert result["status"] is None
    assert "canonical production" in result["error"]


def test_live_seo_audit_uses_wordpress_sitemap_when_plugin_index_is_missing():
    no_declared_sitemap = "User-agent: *\\nAllow: /\\n"
    base = make_fetcher(robots=no_declared_sitemap)

    def fetch(url, max_bytes, allowed_media_types):
        if url.endswith("/sitemap_index.xml"):
            return {
                "status": 404, "media_type": "text/html", "headers": {},
                "body": b"not found", "error": None,
            }
        if url.endswith("/wp-sitemap.xml"):
            return {
                "status": 200, "media_type": "application/xml", "headers": {},
                "body": URLSET.encode("utf-8"), "error": None,
            }
        return base(url, max_bytes, allowed_media_types)

    report = audit_live_seo_resources(fetcher=fetch)
    assert report["valid"] is True
    assert report["sitemap_page_url_count"] == 1
    assert any("robots.txt" in item for item in report["warnings"])
