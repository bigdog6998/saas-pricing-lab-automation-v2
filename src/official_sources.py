import http.client
import ipaddress
import socket
import ssl

from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse
from urllib.request import (
    HTTPRedirectHandler,
    HTTPSHandler,
    ProxyHandler,
    Request,
    build_opener,
)


MAX_PAGE_SIZE = 1_000_000
TIMEOUT_SECONDS = 20


class PageTextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag.lower() in ("script", "style", "noscript", "svg"):
            self.skip_depth += 1

    def handle_endtag(self, tag):
        if tag.lower() in ("script", "style", "noscript", "svg"):
            self.skip_depth = max(0, self.skip_depth - 1)

    def handle_data(self, data):
        if not self.skip_depth:
            text = " ".join(data.split())
            if text:
                self.parts.append(text)


def normalize_approved_domains(approved_domains):
    if not isinstance(approved_domains, (list, tuple, set)):
        raise ValueError("Approved domains must be a list.")

    approved = set()

    for domain in approved_domains:
        if not isinstance(domain, str) or not domain.strip():
            raise ValueError("Every approved domain must be valid text.")

        normalized = domain.strip().lower().removeprefix("www.")

        if "/" in normalized or ":" in normalized or "@" in normalized:
            raise ValueError("Approved domains must contain hostnames only.")

        approved.add(normalized)

    return approved


def validate_source_url(url, approved_domains):
    parsed = urlparse(url)

    if parsed.scheme.lower() != "https":
        raise ValueError("Only HTTPS pages are allowed.")

    if not parsed.hostname:
        raise ValueError("The URL must contain a hostname.")

    if parsed.username or parsed.password:
        raise ValueError("URLs containing login credentials are not allowed.")

    try:
        port = parsed.port
    except ValueError as error:
        raise ValueError("The URL contains an invalid port.") from error

    if port not in (None, 443):
        raise ValueError("Only the standard HTTPS port is allowed.")

    hostname = parsed.hostname.lower().removeprefix("www.")

    if hostname not in approved_domains:
        raise ValueError("This website is not on the approved source list.")

    return parsed


def resolve_public_ip(hostname, port):
    """Resolve a hostname and reject non-public destination addresses."""

    try:
        results = socket.getaddrinfo(
            hostname,
            port,
            type=socket.SOCK_STREAM,
        )
    except OSError as error:
        raise ValueError("The website hostname could not be resolved.") from error

    addresses = set()

    for result in results:
        address = result[4][0]

        try:
            ip = ipaddress.ip_address(address)
        except ValueError as error:
            raise ValueError("The website returned an invalid IP address.") from error

        if not ip.is_global:
            raise ValueError(
                "The website resolves to a non-public network address."
            )

        addresses.add(str(ip))

    if not addresses:
        raise ValueError("The website did not resolve to a usable IP address.")

    return sorted(addresses)[0]


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    """Connect to a previously resolved public IP while verifying the hostname."""

    def connect(self):
        ip_address = resolve_public_ip(self.host, self.port)

        raw_socket = socket.create_connection(
            (ip_address, self.port),
            self.timeout,
            self.source_address,
        )

        try:
            self.sock = self._context.wrap_socket(
                raw_socket,
                server_hostname=self.host,
            )
        except Exception:
            raw_socket.close()
            raise


class PinnedHTTPSHandler(HTTPSHandler):
    def https_open(self, request):
        return self.do_open(
            PinnedHTTPSConnection,
            request,
            context=self._context,
            check_hostname=self._check_hostname,
        )


class ApprovedRedirectHandler(HTTPRedirectHandler):
    def __init__(self, approved_domains):
        super().__init__()
        self.approved_domains = approved_domains

    def redirect_request(
        self,
        request,
        file_pointer,
        code,
        message,
        headers,
        new_url,
    ):
        destination = urljoin(request.full_url, new_url)

        validate_source_url(destination, self.approved_domains)

        return super().redirect_request(
            request,
            file_pointer,
            code,
            message,
            headers,
            destination,
        )


def fetch_official_page(url: str, approved_domains: list[str]) -> dict:
    """Fetch an approved HTTPS page using a pinned public IP connection."""

    approved = normalize_approved_domains(approved_domains)

    validate_source_url(url, approved)

    request = Request(
        url,
        headers={"User-Agent": "SaaSPricingLabResearch/1.0"},
    )

    opener = build_opener(
        ProxyHandler({}),
        PinnedHTTPSHandler(context=ssl.create_default_context()),
        ApprovedRedirectHandler(approved),
    )

    with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
        final_url = response.geturl()

        validate_source_url(final_url, approved)

        content_type = response.headers.get("Content-Type", "").lower()

        if "text/html" not in content_type:
            raise ValueError("The source did not return an HTML page.")

        html = response.read(MAX_PAGE_SIZE + 1)

    if len(html) > MAX_PAGE_SIZE:
        raise ValueError("The page is larger than the allowed download size.")

    page = PageTextExtractor()
    page.feed(html.decode("utf-8", errors="replace"))

    text = " ".join(page.parts)

    if not text:
        raise ValueError("No readable page text was found.")

    return {
        "source_url": final_url,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "content": text[:30000],
    }
