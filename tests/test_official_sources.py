import pytest
from urllib.request import Request

from src.official_sources import (
    ApprovedRedirectHandler,
    fetch_official_page,
)


def test_rejects_http_pages():
    with pytest.raises(ValueError, match="HTTPS"):
        fetch_official_page(
            "http://example.com/pricing",
            ["example.com"],
        )


def test_rejects_unapproved_domains():
    with pytest.raises(ValueError, match="not on the approved"):
        fetch_official_page(
            "https://example.com/pricing",
            ["hubspot.com"],
        )


def test_rejects_urls_without_a_hostname():
    with pytest.raises(ValueError):
        fetch_official_page(
            "https:///pricing",
            ["example.com"],
        )


def test_rejects_unapproved_redirects_before_following():
    handler = ApprovedRedirectHandler({"hubspot.com"})
    request = Request("https://hubspot.com/pricing")

    with pytest.raises(ValueError, match="not on the approved"):
        handler.redirect_request(
            request,
            None,
            302,
            "Found",
            {},
            "https://unapproved.example/pricing",
        )


def test_allows_redirects_to_approved_domains():
    handler = ApprovedRedirectHandler({"hubspot.com"})
    request = Request("https://hubspot.com/pricing")

    redirected = handler.redirect_request(
        request,
        None,
        302,
        "Found",
        {},
        "https://www.hubspot.com/pricing",
    )

    assert redirected is not None
    assert redirected.full_url == "https://www.hubspot.com/pricing"
