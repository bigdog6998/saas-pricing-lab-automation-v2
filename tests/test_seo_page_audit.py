import pytest

from src.seo_page_audit import audit_page_indexability


URL = "https://saaspricinglab.com/crm-pricing/"


def test_page_with_matching_canonical_and_no_blockers_is_valid():
    html = """<!doctype html><html><head>
      <title>CRM Pricing Guide</title>
      <link rel="canonical" href="https://saaspricinglab.com/crm-pricing/">
      <meta name="robots" content="index,follow">
    </head><body><h1>CRM Pricing Guide</h1></body></html>"""
    result = audit_page_indexability(html, requested_url=URL)
    assert result["valid"] is True
    assert result["indexable_signals_present"] is True
    assert result["h1_count"] == 1


def test_page_without_canonical_is_rejected():
    result = audit_page_indexability(
        "<html><head><title>Guide</title></head><body><h1>Guide</h1></body></html>",
        requested_url=URL,
    )
    assert result["valid"] is False
    assert any("exactly one canonical" in item for item in result["errors"])


def test_duplicate_canonical_elements_are_rejected():
    html = (
        '<link rel="canonical" href="' + URL + '">'
        '<link rel="canonical" href="' + URL + '">'
    )
    result = audit_page_indexability(html, requested_url=URL)
    assert result["valid"] is False
    assert any("exactly one canonical" in item for item in result["errors"])


@pytest.mark.parametrize(
    "canonical",
    [
        "https://staging.saaspricinglab.com/crm-pricing/",
        "https://www.saaspricinglab.com/crm-pricing/",
        "https://example.com/crm-pricing/",
        "http://saaspricinglab.com/crm-pricing/",
        "https://saaspricinglab.com/crm-pricing/?preview=true",
    ],
)
def test_noncanonical_canonical_target_is_rejected(canonical):
    html = f'<link rel="canonical" href="{canonical}">'
    result = audit_page_indexability(html, requested_url=URL)
    assert result["valid"] is False


def test_canonical_must_match_requested_url():
    html = '<link rel="canonical" href="https://saaspricinglab.com/other/">'
    result = audit_page_indexability(html, requested_url=URL)
    assert result["valid"] is False
    assert any("does not match" in item for item in result["errors"])


@pytest.mark.parametrize(
    "meta",
    [
        '<meta name="robots" content="noindex,follow">',
        '<meta name="googlebot" content="noindex">',
        '<meta name="bingbot" content="none">',
    ],
)
def test_noindex_meta_directives_are_rejected(meta):
    html = f'<link rel="canonical" href="{URL}">{meta}'
    result = audit_page_indexability(html, requested_url=URL)
    assert result["valid"] is False
    assert any("robots metadata" in item for item in result["errors"])


def test_x_robots_tag_noindex_is_rejected_case_insensitively():
    html = f'<link rel="canonical" href="{URL}">'
    result = audit_page_indexability(
        html,
        requested_url=URL,
        response_headers={"x-RoBoTs-TaG": "noindex, nofollow"},
    )
    assert result["valid"] is False
    assert any("X-Robots-Tag" in item for item in result["errors"])


def test_multiple_x_robots_values_are_checked():
    html = f'<link rel="canonical" href="{URL}">'
    result = audit_page_indexability(
        html,
        requested_url=URL,
        response_headers={"X-Robots-Tag": ["index,follow", "noindex"]},
    )
    assert result["valid"] is False


def test_non_200_response_is_not_indexable():
    html = f'<link rel="canonical" href="{URL}">'
    result = audit_page_indexability(
        html, requested_url=URL, response_status=404
    )
    assert result["valid"] is False
    assert any("not 200" in item for item in result["errors"])


@pytest.mark.parametrize(
    "refresh",
    [
        '<meta http-equiv="refresh" content="0;url=/other/">',
        '<META HTTP-EQUIV="Refresh" content="5">',
    ],
)
def test_meta_refresh_redirect_is_not_reported_as_indexable(refresh):
    html = f'<link rel="canonical" href="{URL}">{refresh}'
    result = audit_page_indexability(html, requested_url=URL)
    assert result["valid"] is False
    assert any("meta refresh" in item for item in result["errors"])


def test_missing_title_and_h1_are_warnings_not_parser_crashes():
    html = f'<link rel="canonical" href="{URL}">'
    result = audit_page_indexability(html, requested_url=URL)
    assert result["valid"] is True
    assert any("no non-empty title" in item for item in result["warnings"])
    assert any("no H1" in item for item in result["warnings"])


def test_multiple_h1_elements_are_reported():
    html = (
        f'<link rel="canonical" href="{URL}">'
        "<h1>One</h1><h1>Two</h1>"
    )
    result = audit_page_indexability(html, requested_url=URL)
    assert result["valid"] is True
    assert result["h1_count"] == 2
    assert any("multiple H1" in item for item in result["warnings"])


@pytest.mark.parametrize(
    "requested",
    [
        "https://staging.saaspricinglab.com/crm-pricing/",
        "https://www.saaspricinglab.com/crm-pricing/",
        "https://example.com/crm-pricing/",
        "https://saaspricinglab.com/crm-pricing/?preview=true",
    ],
)
def test_requested_url_must_be_canonical_production_url(requested):
    with pytest.raises(ValueError, match="canonical HTTPS"):
        audit_page_indexability("<html/>", requested_url=requested)


def test_response_status_type_is_validated():
    with pytest.raises(ValueError, match="integer"):
        audit_page_indexability("<html/>", requested_url=URL, response_status=True)


def test_response_headers_type_is_validated():
    with pytest.raises(ValueError, match="mapping"):
        audit_page_indexability("<html/>", requested_url=URL, response_headers=[])


def test_x_robots_tag_search_engine_scoped_noindex_is_rejected():
    html = f'<link rel="canonical" href="{URL}">'
    result = audit_page_indexability(
        html,
        requested_url=URL,
        response_headers={"X-Robots-Tag": "googlebot: noindex, nofollow"},
    )
    assert result["valid"] is False
    assert any("X-Robots-Tag" in item for item in result["errors"])
