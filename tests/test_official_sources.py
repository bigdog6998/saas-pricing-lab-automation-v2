import socket
import ssl

import pytest

from urllib.request import Request

from src.official_sources import (
    ApprovedRedirectHandler,
    PinnedHTTPSConnection,
    fetch_official_page,
    normalize_approved_domains,
    resolve_public_ip,
    validate_source_url,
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


def test_rejects_unapproved_subdomains():
    with pytest.raises(ValueError, match="not on the approved"):
        validate_source_url(
            "https://fake.example.com/pricing",
            {"example.com"},
        )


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
        {"closed": False, "close": lambda self: setattr(self, "closed", True)},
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
