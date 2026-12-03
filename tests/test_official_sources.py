import pytest

from src.official_sources import fetch_official_page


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


def test_rejects_unapproved_redirects(monkeypatch):
    from src import official_sources

    def fake_urlopen(*args, **kwargs):
        raise AssertionError("Network request should not be made.")

    monkeypatch.setattr(official_sources, "urlopen", fake_urlopen)

    with pytest.raises(ValueError, match="not on the approved"):
        fetch_official_page(
            "https://hubspot.com/pricing",
            ["hubspot.com"],
        )
