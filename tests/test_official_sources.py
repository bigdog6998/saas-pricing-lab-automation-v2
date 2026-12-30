import socket
import ssl
from io import BytesIO

import pytest

from urllib.request import Request

from src import official_sources
from src.official_sources import (
    ApprovedRedirectHandler,
    PinnedHTTPSConnection,
    PinnedHTTPSHandler,
    fetch_official_page,
    normalize_approved_domains,
    resolve_public_ip,
    validate_source_url,
)


def test_pinned_https_handler_uses_verified_ssl_context(monkeypatch):
    context = ssl.create_default_context()
    handler = PinnedHTTPSHandler(context=context)
    calls = {}

    def fake_do_open(connection_class, request, **kwargs):
        calls["connection_class"] = connection_class
        calls["context"] = kwargs.get("context")
        return "opened"

    monkeypatch.setattr(handler, "do_open", fake_do_open)

    result = handler.https_open(Request("https://example.com/pricing"))

    assert result == "opened"
    assert calls["connection_class"] is PinnedHTTPSConnection
    assert calls["context"] is context
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True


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


def test_rejects_login_credentials_in_url():
    with pytest.raises(ValueError, match="credentials"):
        validate_source_url(
            "https://user:password@example.com/pricing",
            {"example.com"},
        )


def test_rejects_nonstandard_ports():
    with pytest.raises(ValueError, match="port"):
        validate_source_url(
            "https://example.com:8443/pricing",
            {"example.com"},
        )


def test_rejects_invalid_ports():
    with pytest.raises(ValueError, match="invalid port"):
        validate_source_url(
            "https://example.com:invalid/pricing",
            {"example.com"},
        )


def test_approved_publisher_root_allows_its_subdomains():
    parsed = validate_source_url(
        "https://docs.example.com/pricing",
        {"example.com"},
    )

    assert parsed.hostname == "docs.example.com"


def test_rejects_a_lookalike_domain_outside_approved_publisher_root():
    with pytest.raises(ValueError, match="not on the approved"):
        validate_source_url(
            "https://fakeexample.com/pricing",
            {"example.com"},
        )


def test_allows_explicitly_approved_nested_publisher_host():
    parsed = validate_source_url(
        "https://onlinelibrary.wiley.com/doi/example",
        {"wiley.com"},
    )

    assert parsed.hostname == "onlinelibrary.wiley.com"


def test_normalizes_approved_domains():
    approved = normalize_approved_domains(
        ["www.HubSpot.com", "example.com"]
    )

    assert approved == {"hubspot.com", "example.com"}


def test_rejects_invalid_approved_domain_list():
    with pytest.raises(ValueError):
        normalize_approved_domains("example.com")


def test_rejects_domain_entries_containing_paths():
    with pytest.raises(ValueError):
        normalize_approved_domains(["example.com/pricing"])


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.1",
        "192.168.1.1",
        "169.254.1.1",
        "::1",
        "fc00::1",
        "fe80::1",
    ],
)
def test_rejects_non_public_ip_addresses(monkeypatch, address):
    def fake_getaddrinfo(*args, **kwargs):
        family = socket.AF_INET6 if ":" in address else socket.AF_INET
        return [
            (
                family,
                socket.SOCK_STREAM,
                6,
                "",
                (address, 443),
            )
        ]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)

    with pytest.raises(ValueError, match="non-public"):
        resolve_public_ip("example.com", 443)


def test_rejects_hostname_with_mixed_public_and_private_addresses(
    monkeypatch,
):
    def fake_getaddrinfo(*args, **kwargs):
        return [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                6,
                "",
                ("93.184.216.34", 443),
            ),
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                6,
                "",
                ("127.0.0.1", 443),
            ),
        ]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)

    with pytest.raises(ValueError, match="non-public"):
        resolve_public_ip("example.com", 443)


def test_rejects_hostname_that_cannot_be_resolved(monkeypatch):
    def fake_getaddrinfo(*args, **kwargs):
        raise socket.gaierror("Name resolution failed")

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)

    with pytest.raises(ValueError, match="could not be resolved"):
        resolve_public_ip("example.com", 443)


def test_returns_public_ip_address(monkeypatch):
    def fake_getaddrinfo(*args, **kwargs):
        return [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                6,
                "",
                ("93.184.216.34", 443),
            )
        ]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)

    assert resolve_public_ip("example.com", 443) == "93.184.216.34"


def test_pinned_connection_connects_to_resolved_ip(monkeypatch):
    calls = {}

    class FakeSocket:
        def close(self):
            calls["closed"] = True

    class FakeContext:
        def wrap_socket(self, raw_socket, server_hostname):
            calls["server_hostname"] = server_hostname
            return "secure-socket"

    def fake_resolve(hostname, port):
        calls["hostname"] = hostname
        calls["port"] = port
        return "93.184.216.34"

    def fake_create_connection(address, timeout, source_address):
        calls["address"] = address
        calls["timeout"] = timeout
        return FakeSocket()

    monkeypatch.setattr(
        "src.official_sources.resolve_public_ip",
        fake_resolve,
    )
    monkeypatch.setattr(
        socket,
        "create_connection",
        fake_create_connection,
    )

    connection = PinnedHTTPSConnection(
        "example.com",
        context=FakeContext(),
    )
    connection.connect()

    assert calls["hostname"] == "example.com"
    assert calls["port"] == 443
    assert calls["address"] == ("93.184.216.34", 443)
    assert calls["server_hostname"] == "example.com"
    assert connection.sock == "secure-socket"


def test_closes_socket_if_tls_wrapping_fails(monkeypatch):
    raw_socket = type(
        "FakeSocket",
        (),
        {
            "closed": False,
            "close": lambda self: setattr(self, "closed", True),
        },
    )()

    class FakeContext:
        def wrap_socket(self, raw_socket, server_hostname):
            raise ssl.SSLError("Certificate verification failed")

    monkeypatch.setattr(
        "src.official_sources.resolve_public_ip",
        lambda hostname, port: "93.184.216.34",
    )
    monkeypatch.setattr(
        socket,
        "create_connection",
        lambda *args, **kwargs: raw_socket,
    )

    connection = PinnedHTTPSConnection(
        "example.com",
        context=FakeContext(),
    )

    with pytest.raises(ssl.SSLError):
        connection.connect()

    assert raw_socket.closed is True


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


class FakeHeaders:
    def __init__(self, content_type, last_modified=""):
        self.content_type = content_type
        self.last_modified = last_modified

    def get(self, name, default=""):
        if name == "Content-Type":
            return self.content_type
        if name == "Last-Modified":
            return self.last_modified or default
        return default


class FakeResponse:
    def __init__(self, body, content_type="text/html", last_modified=""):
        self.body = body
        self.headers = FakeHeaders(content_type, last_modified)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def geturl(self):
        return "https://example.com/pricing"

    def read(self, size=-1):
        return self.body[:size]


def install_fake_fetch(monkeypatch, body, content_type="text/html", last_modified=""):
    monkeypatch.setattr(
        official_sources,
        "build_opener",
        lambda *args: type(
            "FakeOpener",
            (),
            {
                "open": lambda self, request, timeout: FakeResponse(
                    body,
                    content_type,
                    last_modified,
                )
            },
        )(),
    )


def test_accepts_octet_stream_when_body_is_valid_html(monkeypatch):
    install_fake_fetch(
        monkeypatch,
        b"<!doctype html><html><body><h1>Plans</h1><p>Pricing details.</p></body></html>",
        "application/octet-stream",
    )

    result = fetch_official_page(
        "https://example.com/pricing",
        ["example.com"],
    )

    assert "Pricing details." in result["content"]


def test_accepts_plain_text_content_type_when_body_is_valid_html(monkeypatch):
    install_fake_fetch(
        monkeypatch,
        b"<html><body><h1>Plans</h1><p>Pricing details.</p></body></html>",
        "text/plain; charset=utf-8",
    )

    result = fetch_official_page(
        "https://example.com/pricing",
        ["example.com"],
    )

    assert "Pricing details." in result["content"]


def test_rejects_non_html_body_even_when_content_type_is_missing(monkeypatch):
    install_fake_fetch(
        monkeypatch,
        b"Not an HTML document",
        "",
    )

    with pytest.raises(ValueError, match="recognizable HTML"):
        fetch_official_page(
            "https://example.com/pricing",
            ["example.com"],
        )


def test_rejects_non_html_response(monkeypatch):
    install_fake_fetch(
        monkeypatch,
        b"Not HTML",
        "application/pdf",
    )

    with pytest.raises(ValueError, match="HTML"):
        fetch_official_page(
            "https://example.com/pricing",
            ["example.com"],
        )


def test_rejects_oversized_page(monkeypatch):
    install_fake_fetch(
        monkeypatch,
        b"x" * (official_sources.MAX_PAGE_SIZE + 1),
    )

    with pytest.raises(ValueError, match="larger"):
        fetch_official_page(
            "https://example.com/pricing",
            ["example.com"],
        )


def test_rejects_empty_page_content(monkeypatch):
    install_fake_fetch(
        monkeypatch,
        b"<html><body><script>hidden</script></body></html>",
    )

    with pytest.raises(ValueError, match="No readable page text"):
        fetch_official_page(
            "https://example.com/pricing",
            ["example.com"],
        )


def test_extracts_readable_page_text(monkeypatch):
    install_fake_fetch(
        monkeypatch,
        b"""
        <html>
          <head><title>Pricing</title></head>
          <body>
            <h1>Plans and Pricing</h1>
            <p>Starter plan costs $20 per month.</p>
            <script>secret_script_text</script>
            <style>hidden_style_text</style>
          </body>
        </html>
        """,
    )

    result = fetch_official_page(
        "https://example.com/pricing",
        ["example.com"],
    )

    assert result["source_url"] == "https://example.com/pricing"
    assert "Plans and Pricing" in result["content"]
    assert "Starter plan costs $20 per month." in result["content"]
    assert "secret_script_text" not in result["content"]
    assert "hidden_style_text" not in result["content"]
    assert result["checked_at"]
    
    from datetime import datetime

    checked_at = datetime.fromisoformat(result["checked_at"])

    assert checked_at.tzinfo is not None




def test_accepts_extracted_pricing_page_above_legacy_30k_limit(monkeypatch):
    main_text = "Pricing plan details and usage limits. " * 1100
    html = (
        "<html><body><nav>" + ("navigation boilerplate " * 3000)
        + "</nav><main><h1>Pricing</h1><p>" + main_text
        + "</p></main><footer>" + ("footer boilerplate " * 3000)
        + "</footer></body></html>"
    ).encode("utf-8")
    install_fake_fetch(monkeypatch, html)

    result = fetch_official_page("https://example.com/pricing", ["example.com"])

    assert len(result["content"]) > 30000
    assert len(result["content"]) <= official_sources.MAX_EXTRACTED_TEXT
    assert "navigation boilerplate" not in result["content"]
    assert "footer boilerplate" not in result["content"]



def test_preserves_table_row_boundaries_in_readable_source_text(monkeypatch):
    install_fake_fetch(
        monkeypatch,
        b"""
        <html><body>
          <table>
            <tr><td>Core Seat</td><td>Professional subscriptions $50/month per seat.</td></tr>
            <tr><td>Sales Seat</td><td>Sales Hub Professional functionality $100/month per seat.</td></tr>
            <tr><td>Revenue Seat</td><td>Revenue Hub Professional functionality $95/month per seat.</td></tr>
          </table>
        </body></html>
        """,
    )

    result = fetch_official_page(
        "https://legal.hubspot.com/hubspot-product-and-services-catalog",
        ["legal.hubspot.com", "example.com"],
    )

    assert "Core Seat" in result["content"]
    assert "Sales Seat" in result["content"]
    assert "Revenue Seat" in result["content"]
    assert "Core Seat" in result["content"].splitlines()[0] or any(
        "Core Seat" in line and "Sales Seat" not in line
        for line in result["content"].splitlines()
    )
    assert any(
        "Sales Seat" in line and "Core Seat" not in line
        for line in result["content"].splitlines()
    )
    assert any(
        "Revenue Seat" in line and "Sales Seat" not in line
        for line in result["content"].splitlines()
    )


def test_rejects_readable_source_text_over_evidence_limit(monkeypatch):
    body = (
        "<html><body>"
        + ("pricing evidence " * ((official_sources.MAX_EXTRACTED_TEXT // 17) + 100))
        + "</body></html>"
    ).encode()
    install_fake_fetch(monkeypatch, body)

    with pytest.raises(ValueError, match="evidence limit"):
        fetch_official_page(
            "https://example.com/pricing",
            ["example.com"],
        )



def test_extracts_unverified_publisher_date_metadata_and_http_header(monkeypatch):
    install_fake_fetch(
        monkeypatch,
        b"""
        <html>
          <head>
            <meta property="article:modified_time" content="2026-11-20T10:00:00Z">
            <meta name="datePublished" content="2025-01-02">
            <meta name="description" content="not a date">
          </head>
          <body><h1>Pricing</h1><p>Plans and prices.</p></body>
        </html>
        """,
        last_modified="Wed, 19 Nov 2026 10:00:00 GMT",
    )

    result = fetch_official_page(
        "https://example.com/pricing",
        ["example.com"],
    )

    signals = result["publisher_date_signals"]
    assert {
        "signal_type": "page_modified_metadata",
        "value": "2026-11-20T10:00:00Z",
        "source": "html_meta:article:modified_time",
        "verification_status": "unverified",
    } in signals
    assert {
        "signal_type": "page_published_metadata",
        "value": "2025-01-02",
        "source": "html_meta:datepublished",
        "verification_status": "unverified",
    } in signals
    assert {
        "signal_type": "http_last_modified",
        "value": "Wed, 19 Nov 2026 10:00:00 GMT",
        "source": "http_header:Last-Modified",
        "verification_status": "unverified",
    } in signals
    assert result["publisher_date_signals_verified"] is False


def test_does_not_infer_publisher_dates_when_signals_are_absent(monkeypatch):
    install_fake_fetch(
        monkeypatch,
        b"<html><body><h1>Pricing</h1><p>Plans and prices.</p></body></html>",
    )

    result = fetch_official_page(
        "https://example.com/pricing",
        ["example.com"],
    )

    assert result["publisher_date_signals"] == []
    assert result["publisher_date_signals_verified"] is False

def test_excludes_shared_navigation_and_footer_from_source_text(monkeypatch):
    install_fake_fetch(
        monkeypatch,
        b"""
        <html><body>
          <header>Shared header text</header>
          <nav>Large global navigation menu</nav>
          <main>
            <h1>Pricing details</h1>
            <p>The Basic plan costs $10 per month.</p>
          </main>
          <aside>Related links and sidebar navigation</aside>
          <footer>Shared footer and legal links</footer>
        </body></html>
        """,
    )

    result = fetch_official_page(
        "https://example.com/pricing",
        ["example.com"],
    )

    assert "Pricing details" in result["content"]
    assert "The Basic plan costs $10 per month." in result["content"]
    assert "Shared header text" not in result["content"]
    assert "global navigation menu" not in result["content"]
    assert "sidebar navigation" not in result["content"]
    assert "Shared footer" not in result["content"]
