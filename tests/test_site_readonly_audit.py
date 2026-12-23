import json

import pytest

from src.legal_page_audit import REQUIRED_LEGAL_PAGES
from src import site_readonly_audit


def page(index, title, slug, links=None):
    return {
        "id": index,
        "type": "page",
        "status": "publish",
        "title": title,
        "slug": slug,
        "date": "2026-12-10T00:00:00",
        "content_text": "Public page content.",
        "links": links or [],
    }


def all_legal_pages():
    return [
        page(index, item["title"], item["slug"])
        for index, item in enumerate(REQUIRED_LEGAL_PAGES, start=1)
    ]


def test_audit_reports_all_required_legal_pages_when_published():
    report = site_readonly_audit.audit_public_inventory(all_legal_pages())
    assert report["published_pages"] == 7
    assert report["legal_pages"]["published_count"] == 7
    assert report["legal_pages"]["missing_count"] == 0
    assert report["automatic_changes_allowed"] is False


def test_audit_flags_affiliate_tracking_http_staging_and_unsafe_links():
    inventory = all_legal_pages()
    inventory[0]["links"] = [
        "https://vendor.example/pricing?ref=partner123",
        "http://vendor.example/pricing",
        "https://staging.saaspricinglab.com/preview/",
        "javascript:alert(1)",
    ]
    report = site_readonly_audit.audit_public_inventory(inventory)
    assert report["affiliate_or_tracking_link_count"] == 1
    assert report["insecure_http_link_count"] == 1
    assert report["staging_link_count"] == 1
    assert report["unsafe_scheme_link_count"] == 1
    assert report["automatic_changes_allowed"] is False


def test_audit_accepts_clean_internal_and_official_links():
    inventory = all_legal_pages()
    inventory[0]["links"] = [
        "/privacy-policy/",
        "https://vendor.example/pricing",
        "mailto:contact@saaspricinglab.com",
    ]
    report = site_readonly_audit.audit_public_inventory(inventory)
    assert report["affiliate_or_tracking_link_count"] == 0
    assert report["insecure_http_link_count"] == 0
    assert report["staging_link_count"] == 0
    assert report["unsafe_scheme_link_count"] == 0


def test_audit_accepts_missing_links_field_as_empty():
    report = site_readonly_audit.audit_public_inventory([
        {
            "id": 1,
            "type": "page",
            "status": "publish",
            "title": "About",
            "slug": "about",
        }
    ])
    assert report["total_links"] == 0


@pytest.mark.parametrize("inventory", [None, {}, "invalid", [None]])
def test_audit_rejects_malformed_public_inventory(inventory):
    with pytest.raises(ValueError):
        site_readonly_audit.audit_public_inventory(inventory)


def test_audit_rejects_oversized_link_list():
    inventory = all_legal_pages()
    inventory[0]["links"] = ["/page/"] * 501
    with pytest.raises(ValueError, match="link list"):
        site_readonly_audit.audit_public_inventory(inventory)


def test_live_audit_uses_fixed_production_public_endpoint(monkeypatch):
    inventory = all_legal_pages()
    observed = {}

    def fake_fetch(self):
        observed["api_root"] = self.api_root
        return inventory

    monkeypatch.setattr(
        site_readonly_audit.WordPressPublicInventory,
        "fetch",
        fake_fetch,
    )
    monkeypatch.setattr(
        site_readonly_audit,
        "audit_live_seo_resources",
        lambda: {"valid": True, "page_sample_count": 1},
    )
    report = site_readonly_audit.audit_live_production_site()
    assert observed["api_root"] == "https://saaspricinglab.com/wp-json/wp/v2"
    assert report["site_url"] == "https://saaspricinglab.com"
    assert report["legal_pages"]["published_count"] == 7
    assert report["technical_seo"]["valid"] is True


def test_audit_rejects_non_published_inventory_records():
    inventory = all_legal_pages()
    inventory[0]["status"] = "draft"
    with pytest.raises(ValueError, match="invalid or non-public"):
        site_readonly_audit.audit_public_inventory(inventory)



def test_live_audit_returns_partial_report_when_public_inventory_is_unavailable(monkeypatch):
    def unavailable(self):
        raise ConnectionError("public REST endpoint unavailable")

    monkeypatch.setattr(
        site_readonly_audit.WordPressPublicInventory,
        "fetch",
        unavailable,
    )
    monkeypatch.setattr(
        site_readonly_audit,
        "audit_live_seo_resources",
        lambda: {"valid": False, "page_sample_count": 0},
    )

    report = site_readonly_audit.audit_live_production_site()

    assert report["inventory_available"] is False
    assert report["published_posts"] is None
    assert report["legal_pages"]["available"] is False
    assert report["legal_pages"]["published_count"] is None
    assert "ConnectionError" in report["error"]
    assert report["technical_seo"]["valid"] is False
    assert report["automatic_changes_allowed"] is False


def test_main_writes_partial_report_when_inventory_is_unavailable(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        site_readonly_audit,
        "audit_live_production_site",
        lambda: {
            "inventory_available": False,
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
            },
            "technical_seo": {
                "valid": False,
                "robots": {"valid": False},
                "indexable_page_sample_count": 0,
                "page_sample_count": 0,
            },
            "automatic_changes_allowed": False,
        },
    )

    with pytest.raises(SystemExit, match="Audit incomplete"):
        site_readonly_audit.main()

    output = tmp_path / "site-readonly-audit-report.json"
    report = json.loads(output.read_text(encoding="utf-8"))
    captured = capsys.readouterr()
    assert report["inventory_available"] is False
    assert "Legal pages published: unavailable" in captured.out
    assert "Report file:" in captured.out
    assert "WordPress writes: 0" in captured.out


def test_live_audit_preserves_technical_report_when_inventory_fails(monkeypatch):
    def fail_fetch(self):
        raise RuntimeError("Public WordPress inventory request failed.")

    monkeypatch.setattr(
        site_readonly_audit.WordPressPublicInventory,
        "fetch",
        fail_fetch,
    )
    technical_report = {"valid": True, "page_sample_count": 2}
    monkeypatch.setattr(
        site_readonly_audit,
        "audit_live_seo_resources",
        lambda: technical_report,
    )

    report = site_readonly_audit.audit_live_production_site()

    assert report["inventory_status"] == "unavailable"
    assert "Public WordPress inventory failed: RuntimeError" in report["error"]
    assert report["technical_seo"] == technical_report
    assert report["legal_pages"]["available"] is False
    assert report["legal_pages"]["published_count"] is None
    assert report["automatic_changes_allowed"] is False


def test_main_writes_partial_report_without_crashing_when_inventory_fails(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        site_readonly_audit,
        "audit_live_production_site",
        lambda: {
            "inventory_status": "unavailable",
            "site_url": site_readonly_audit.PRODUCTION_SITE_URL,
            "error": "Public WordPress inventory failed: WordPressInventoryError.",
            "automatic_changes_allowed": False,
            "technical_seo": {
                "robots": {"valid": True},
                "valid": True,
                "indexable_page_sample_count": 2,
                "page_sample_count": 2,
            },
        },
    )

    site_readonly_audit.main()

    output = capsys.readouterr().out
    assert "Public posts: unavailable" in output
    assert "Legal pages published: unavailable" in output
    assert "Technical SEO audit valid: True" in output
    assert (tmp_path / "site-readonly-audit-report.json").is_file()


def test_live_seo_audit_bounds_sitemap_traversal(monkeypatch):
    monkeypatch.setattr(site_readonly_audit, "MAX_SITEMAP_FETCHES", 2)
    monkeypatch.setattr(site_readonly_audit, "MAX_TOTAL_SITEMAP_ENTRIES", 100)
    namespace = "http://www.sitemaps.org/schemas/sitemap/0.9"
    index = (
        f'<sitemapindex xmlns="{namespace}">'
        + "".join(
            f"<sitemap><loc>https://saaspricinglab.com/child-{number}.xml</loc></sitemap>"
            for number in range(1, 4)
        )
        + "</sitemapindex>"
    ).encode()
    child = (
        f'<urlset xmlns="{namespace}">'
        "<url><loc>https://saaspricinglab.com/sample-page/</loc></url>"
        "</urlset>"
    ).encode()
    page = (
        '<html><head><title>Sample</title>'
        '<link rel="canonical" href="https://saaspricinglab.com/sample-page/">'
        '</head><body><h1>Sample</h1></body></html>'
    ).encode()
    sitemap_calls = []

    def fetch(url, max_bytes, media_types):
        if url.endswith("/robots.txt"):
            return {"status": 200, "media_type": "text/plain", "body": b"User-agent: *\nSitemap: https://saaspricinglab.com/sitemap_index.xml\n", "headers": {}, "error": None}
        if url.endswith("/sitemap_index.xml"):
            sitemap_calls.append(url)
            return {"status": 200, "media_type": "application/xml", "body": index, "headers": {}, "error": None}
        if url.endswith(".xml"):
            sitemap_calls.append(url)
            return {"status": 200, "media_type": "application/xml", "body": child, "headers": {}, "error": None}
        return {"status": 200, "media_type": "text/html", "body": page, "headers": {}, "error": None}

    report = site_readonly_audit.audit_live_seo_resources(fetcher=fetch)
    assert len(sitemap_calls) == 2
    assert report["sitemap_fetch_count"] == 2
    assert report["sitemap_fetch_limit"] == 2
    assert any("2-fetch safety limit" in warning for warning in report["warnings"])


def test_public_inventory_flags_unresolved_owner_review_markers():
    report = site_readonly_audit.audit_public_inventory([
        {
            "id": 99,
            "type": "page",
            "status": "publish",
            "title": "Privacy Policy",
            "slug": "privacy-policy",
            "links": [],
            "content_text": (
                "STAGING DRAFT — OWNER REVIEW REQUIRED BEFORE PUBLICATION. "
                "[OWNER INPUT REQUIRED: children_privacy]"
            ),
        }
    ])

    assert report["owner_review_required_count"] == 1
    flagged = report["owner_review_required_content"][0]
    assert flagged["content_id"] == 99
    assert flagged["slug"] == "privacy-policy"
    assert len(flagged["markers"]) == 2


def test_public_inventory_rejects_unbounded_or_nontext_content():
    base = {
        "id": 100,
        "type": "page",
        "status": "publish",
        "title": "About",
        "slug": "about",
        "links": [],
    }
    with pytest.raises(ValueError, match="content text"):
        site_readonly_audit.audit_public_inventory([
            {**base, "content_text": ["not", "text"]}
        ])
    with pytest.raises(ValueError, match="content text"):
        site_readonly_audit.audit_public_inventory([
            {**base, "content_text": "x" * (site_readonly_audit.MAX_CONTENT_TEXT_LENGTH + 1)}
        ])


def test_main_prints_unresolved_owner_review_marker_count(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        site_readonly_audit,
        "audit_live_production_site",
        lambda: {
            "inventory_available": True,
            "published_posts": 3,
            "published_pages": 7,
            "total_links": 12,
            "affiliate_or_tracking_link_count": 0,
            "insecure_http_link_count": 0,
            "staging_link_count": 0,
            "unsafe_scheme_link_count": 0,
            "owner_review_required_count": 2,
            "legal_pages": {
                "available": True,
                "published_count": 7,
                "missing_count": 0,
            },
            "technical_seo": {
                "valid": True,
                "robots": {"valid": True},
                "indexable_page_sample_count": 5,
                "page_sample_count": 5,
            },
        },
    )

    site_readonly_audit.main()

    assert "Published content with unresolved owner-review markers: 2" in (
        capsys.readouterr().out
    )





def test_main_fails_when_technical_seo_has_indexability_errors(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        site_readonly_audit,
        "audit_live_production_site",
        lambda: {
            "inventory_available": True,
            "published_posts": 1,
            "published_pages": 1,
            "total_links": 0,
            "affiliate_or_tracking_link_count": 0,
            "insecure_http_link_count": 0,
            "staging_link_count": 0,
            "unsafe_scheme_link_count": 0,
            "owner_review_required_count": 0,
            "legal_pages": {"published_count": 0, "missing_count": 7},
            "technical_seo": {
                "valid": False,
                "robots": {"valid": True},
                "indexable_page_sample_count": 0,
                "page_sample_count": 1,
                "errors": ["Page is missing a canonical link."],
            },
            "automatic_changes_allowed": False,
        },
    )

    with pytest.raises(SystemExit, match="Technical SEO audit found"):
        site_readonly_audit.main()

    report = json.loads(
        (tmp_path / "site-readonly-audit-report.json").read_text(encoding="utf-8")
    )
    assert report["technical_seo"]["valid"] is False
    assert "Technical SEO audit valid: False" in capsys.readouterr().out
