import http.client
import ipaddress
import re
import socket
import ssl

from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse
from .run_deadline import remaining_timeout_seconds

from urllib.request import (
    HTTPRedirectHandler,
    HTTPSHandler,
    ProxyHandler,
    Request,
    build_opener,
)


MAX_PAGE_SIZE = 8 * 1024 * 1024
MAX_EXTRACTED_TEXT = 60000
TIMEOUT_SECONDS = 20
MAX_DOMAIN_LENGTH = 253
SKIPPED_HTML_TAGS = {
    "script", "style", "noscript", "svg",
    # Exclude shared site chrome so large publisher menus and footers do not
    # consume the per-source evidence budget or dominate similarity checks.
    "header", "nav", "footer", "aside",
}


class PageTextExtractor(HTMLParser):
    DATE_META_KEYS = {
        "datemodified": "page_modified_metadata",
        "article:modified_time": "page_modified_metadata",
        "datepublished": "page_published_metadata",
        "article:published_time": "page_published_metadata",
        "pubdate": "page_published_metadata",
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip_stack = []
        self.date_signals = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        # Preserve HTML table-row boundaries so downstream pricing checks do
        # not carry a seat/plan label from one catalog row into the next.
        if not self.skip_stack and tag in {
            "tr", "br", "p", "div", "li",
            "h1", "h2", "h3", "h4", "h5", "h6",
        }:
            self.parts.append("\n")
        elif not self.skip_stack and tag in {"td", "th"}:
            self.parts.append(" | ")
        attributes = {
            str(key).lower(): str(value).strip()
            for key, value in attrs
            if key and value is not None
        }

        if tag == "meta":
            meta_key = (
                attributes.get("property", "").lower()
                or attributes.get("name", "").lower()
                or attributes.get("itemprop", "").lower()
            )
            signal_type = self.DATE_META_KEYS.get(meta_key)
            value = attributes.get("content", "")[:128]

            if signal_type and value:
                signal = {
                    "signal_type": signal_type,
                    "value": value,
                    "source": f"html_meta:{meta_key}",
                    "verification_status": "unverified",
                }
                if signal not in self.date_signals:
                    self.date_signals.append(signal)

        if tag in SKIPPED_HTML_TAGS:
            self.skip_stack.append(tag)

    def handle_endtag(self, tag):
        tag = tag.lower()

        if not self.skip_stack and tag in {
            "tr", "p", "div", "li",
            "h1", "h2", "h3", "h4", "h5", "h6",
        }:
            self.parts.append("\n")
        elif not self.skip_stack and tag in {"td", "th"}:
            self.parts.append(" | ")

        if tag in self.skip_stack:
            index = len(self.skip_stack) - 1 - self.skip_stack[::-1].index(tag)
            del self.skip_stack[index:]

    def handle_data(self, data):
        if not self.skip_stack:
            text = " ".join(data.split())

            if text:
                self.parts.append(text)


def normalize_hostname(hostname):
    if not isinstance(hostname, str) or not hostname.strip():
        raise ValueError("A valid hostname is required.")

    hostname = hostname.strip().lower().removeprefix("www.")
    hostname = hostname.rstrip(".")

    if not hostname or len(hostname) > MAX_DOMAIN_LENGTH:
        raise ValueError("The hostname is invalid.")

    if any(character.isspace() for character in hostname):
        raise ValueError("The hostname contains whitespace.")

    if any(character in hostname for character in "/:@\\"):
        raise ValueError("The hostname contains invalid characters.")

    try:
        hostname = hostname.encode("idna").decode("ascii").lower()
    except UnicodeError as error:
        raise ValueError("The hostname is invalid.") from error

    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        raise ValueError("IP addresses cannot be approved as source domains.")

    labels = hostname.split(".")

    if len(labels) < 2:
        raise ValueError("The hostname must be a fully qualified domain.")

    for label in labels:
        if (
            not label
            or len(label) > 63
            or not re.fullmatch(
                r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?",
                label,
            )
        ):
            raise ValueError("The hostname contains an invalid domain label.")

    return hostname


def normalize_approved_domains(approved_domains):
    if not isinstance(approved_domains, (list, tuple, set)):
        raise ValueError("Approved domains must be a list.")

    approved = set()

    for domain in approved_domains:
        approved.add(normalize_hostname(domain))

    if not approved:
        raise ValueError("At least one approved domain is required.")

    return approved


def validate_source_url(url, approved_domains):
    if not isinstance(url, str) or not url:
        raise ValueError("The source URL must be valid text.")

    if any(ord(character) < 32 or ord(character) == 127 for character in url):
        raise ValueError("The source URL contains invalid control characters.")

    if any(character.isspace() for character in url):
        raise ValueError("The source URL cannot contain whitespace.")

    if "\\" in url:
        raise ValueError("The source URL contains an invalid character.")

    try:
        parsed = urlparse(url)
    except ValueError as error:
        raise ValueError("The source URL is malformed.") from error

    if parsed.scheme.lower() != "https":
        raise ValueError("Only HTTPS pages are allowed.")

    if not parsed.hostname:
        raise ValueError("The URL must contain a hostname.")

    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URLs containing login credentials are not allowed.")

    try:
        port = parsed.port
    except ValueError as error:
        raise ValueError("The URL contains an invalid port.") from error

    if port not in (None, 443):
        raise ValueError("Only the standard HTTPS port is allowed.")

    hostname = normalize_hostname(parsed.hostname)

    if not any(
        hostname == domain or hostname.endswith("." + domain)
        for domain in approved_domains
    ):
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
    """Connect to a resolved public IP while verifying the original hostname."""

    def connect(self):
        hostname = self.host

        ip_address = resolve_public_ip(hostname, self.port)

        raw_socket = socket.create_connection(
            (ip_address, self.port),
            self.timeout,
            self.source_address,
        )

        try:
            self.sock = self._context.wrap_socket(
                raw_socket,
                server_hostname=hostname,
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
        )


class ApprovedRedirectHandler(HTTPRedirectHandler):
    def __init__(self, approved_domains):
        super().__init__()
        self.approved_domains = normalize_approved_domains(
            list(approved_domains)
        )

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
        headers={
            "User-Agent": (
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )

    opener = build_opener(
        ProxyHandler({}),
        PinnedHTTPSHandler(context=ssl.create_default_context()),
        ApprovedRedirectHandler(approved),
    )

    with opener.open(
        request, timeout=remaining_timeout_seconds(TIMEOUT_SECONDS)
    ) as response:
        final_url = response.geturl()
        last_modified = response.headers.get("Last-Modified", "").strip()[:128]

        validate_source_url(final_url, approved)

        content_type = response.headers.get("Content-Type", "").lower()
        media_type = content_type.split(";", 1)[0].strip()
        html_media_types = {
            "", "text/html", "application/xhtml+xml",
            "text/plain", "application/octet-stream",
        }
        if media_type not in html_media_types:
            raise ValueError("The source did not return a supported HTML response.")

        content_length = response.headers.get("Content-Length")

        if content_length and content_length.strip():
            try:
                declared_size = int(content_length)
            except (TypeError, ValueError) as error:
                raise ValueError(
                    "The source returned an invalid content length."
                ) from error

            if declared_size < 0:
                raise ValueError("The source returned an invalid content length.")

        # Bound network memory at 8 MiB. Large Next.js pages commonly include
        # hydration JSON, scripts, styles, and inline SVG; PageTextExtractor
        # discards those before the smaller evidence-text limit is applied.
        html = response.read(MAX_PAGE_SIZE + 1)

    if len(html) > MAX_PAGE_SIZE:
        raise ValueError("The page is larger than the allowed download size.")

    html_prefix = html[:8192].lstrip().lower()
    if not (
        b"<!doctype html" in html_prefix
        or b"<html" in html_prefix
        or b"<head" in html_prefix
    ):
        raise ValueError("The source response body does not contain recognizable HTML markup.")

    page = PageTextExtractor()
    page.feed(html.decode("utf-8", errors="replace"))
    page.close()

    text = re.sub(r"[ \t]*\n[ \t]*", "\n", " ".join(page.parts))

    date_signals = list(page.date_signals)
    if last_modified:
        date_signals.append({
            "signal_type": "http_last_modified",
            "value": last_modified,
            "source": "http_header:Last-Modified",
            "verification_status": "unverified",
        })

    if not text:
        raise ValueError("No readable page text was found.")

    if len(text) > MAX_EXTRACTED_TEXT:
        raise ValueError(
            f"The readable source text exceeds the {MAX_EXTRACTED_TEXT}-character evidence limit."
        )

    return {
        "source_url": final_url,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "publisher_date_signals": date_signals,
        "publisher_date_signals_verified": False,
        "content": text,
    }
