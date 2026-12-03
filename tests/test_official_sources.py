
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

    class FakeResponse:
        headers = {"Content-Type": "text/html"}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def geturl(self):
            return "https://unapproved.example/pricing"

    monkeypatch.setattr(
        official_sources,
        "urlopen",
        lambda *args, **kwargs: FakeResponse(),
    )

    with pytest.raises(ValueError, match="redirected to an unapproved"):
        fetch_official_page(
            "https://hubspot.com/pricing",
            ["hubspot.com"],
        )
