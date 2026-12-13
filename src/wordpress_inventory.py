"""Read-only inventory of publicly published WordPress posts and pages.

This client deliberately uses unauthenticated GET requests only. It cannot
read private drafts and has no methods for creating or changing content.
"""
import html
import json
import re
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


ALLOWED_HOSTS = {
    "saaspricinglab.com",
    "www.saaspricinglab.com",
    "staging.saaspricinglab.com",
}
MAX_RESPONSE_BYTES = 1_000_000
MAX_PAGES = 100
PER_PAGE = 20
MAX_ITEMS = MAX_PAGES * PER_PAGE
MAX_CONTENT_TEXT = 100_000
MAX_LINKS_PER_ITEM = 500
MAX_LINK_URL_LENGTH = 2048


class WordPressInventoryError(RuntimeError):
    """A public WordPress inventory could not be read safely."""


class _NoRedirectHandler(HTTPRedirectHandler):
    """Do not follow redirects while inspecting a configured site."""

    def redirect_request(self, request, fp, code, message, headers, new_url):
        return None


def _default_transport(method, url, headers, timeout):
    request = Request(url, headers=headers, method=method)
    try:
        opener = build_opener(_NoRedirectHandler())
        with opener.open(request, timeout=timeout) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as error:
        # Keep diagnostics useful without exposing response bodies, cookies,
        # authorization data, or other potentially sensitive headers.
        if 300 <= error.code < 400:
            detail = f"WordPress redirected the read-only inventory request (HTTP {error.code})."
        elif error.code >= 500:
            detail = f"WordPress returned HTTP {error.code} during the read-only inventory check."
        else:
            detail = f"WordPress rejected the read-only inventory request (HTTP {error.code})."
        raise WordPressInventoryError(detail) from error
    except (URLError, TimeoutError, OSError) as error:
        raise WordPressInventoryError(
            "The read-only WordPress inventory request failed."
        ) from error

    if len(raw) > MAX_RESPONSE_BYTES:
        raise WordPressInventoryError(
            "A WordPress inventory response exceeded the safe size limit."
        )
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise WordPressInventoryError(
            "WordPress returned an unreadable inventory response."
        ) from error


class _HrefCollector(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hrefs = []

    def handle_starttag(self, tag, attrs):
        if tag.casefold() == "a":
            for name, value in attrs:
                if name and name.casefold() == "href" and isinstance(value, str):
                    self.hrefs.append(value.strip())


def _extract_links(value):
    if not isinstance(value, str):
        raise WordPressInventoryError(
            "WordPress returned content in an unexpected format."
        )
    collector = _HrefCollector()
    try:
        collector.feed(value)
        collector.close()
    except (ValueError, AssertionError) as error:
        raise WordPressInventoryError(
            "WordPress returned unreadable link markup."
        ) from error
    if len(collector.hrefs) > MAX_LINKS_PER_ITEM:
        raise WordPressInventoryError(
            "A WordPress item exceeded the safe link-count limit."
        )
    if any(len(href) > MAX_LINK_URL_LENGTH for href in collector.hrefs):
        raise WordPressInventoryError(
            "A WordPress item contains an oversized link URL."
        )
    return collector.hrefs


def _content_to_text(value):
    if not isinstance(value, str):
        raise WordPressInventoryError(
            "WordPress returned content in an unexpected format."
        )
    without_active_content = re.sub(
        r"(?is)<(script|style)\b.*?</\1\s*>",
        " ",
        value,
    )
    plain = re.sub(r"(?s)<[^>]*>", " ", without_active_content)
    return " ".join(html.unescape(plain).split())[:MAX_CONTENT_TEXT]


class WordPressPublicInventory:
    """Fetch published posts and pages using public, unauthenticated GETs."""

    def __init__(self, site_url, transport=None, timeout=15):
        if not isinstance(site_url, str) or not site_url.strip():
            raise ValueError("A WordPress site URL is required.")
        if (
            not isinstance(timeout, (int, float))
            or isinstance(timeout, bool)
            or not 1 <= timeout <= 60
        ):
            raise ValueError("WordPress inventory timeout must be 1 to 60 seconds.")

        parsed = urlsplit(site_url.strip())
        if (
            parsed.scheme != "https"
            or parsed.hostname not in ALLOWED_HOSTS
            or parsed.port not in (None, 443)
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("WordPress inventory URL is not an approved HTTPS site.")

        self.api_root = urlunsplit((
            "https",
            parsed.netloc,
            parsed.path.rstrip("/") + "/wp-json/wp/v2",
            "",
            "",
        ))
        self.transport = transport or _default_transport
        self.timeout = timeout

    def _fetch_collection(self, collection):
        records = []
        seen_ids = set()

        for page in range(1, MAX_PAGES + 1):
            query = urlencode({
                "per_page": PER_PAGE,
                "page": page,
                "_fields": "id,slug,date,status,type,title,content",
            })
            url = f"{self.api_root}/{collection}?{query}"
            try:
                result = self.transport(
                    "GET",
                    url,
                    {
                        "Accept": "application/json",
                        "User-Agent": "SaaS-Pricing-Lab-Public-Inventory/1.0",
                    },
                    self.timeout,
                )
            except WordPressInventoryError:
                raise
            except Exception as error:
                raise WordPressInventoryError(
                    "The read-only WordPress inventory request failed."
                ) from error

            if not isinstance(result, list):
                raise WordPressInventoryError(
                    "WordPress returned an invalid published-content list."
                )
            if len(result) > PER_PAGE:
                raise WordPressInventoryError(
                    "WordPress returned more records than the requested page size."
                )

            for item in result:
                if not isinstance(item, dict):
                    raise WordPressInventoryError(
                        "WordPress returned an invalid published-content record."
                    )
                item_id = item.get("id")
                status = item.get("status")
                title_data = item.get("title")
                content_data = item.get("content")
                title = (
                    title_data.get("rendered")
                    if isinstance(title_data, dict) else None
                )
                content = (
                    content_data.get("rendered")
                    if isinstance(content_data, dict) else None
                )
                if (
                    not isinstance(item_id, int)
                    or isinstance(item_id, bool)
                    or item_id <= 0
                    or status != "publish"
                    or not isinstance(title, str)
                    or not title.strip()
                    or not isinstance(item.get("slug"), str)
                    or not isinstance(item.get("date"), str)
                ):
                    raise WordPressInventoryError(
                        "WordPress returned an invalid or non-published content record."
                    )
                if item_id in seen_ids:
                    raise WordPressInventoryError(
                        "WordPress pagination returned a duplicate content record."
                    )
                seen_ids.add(item_id)
                records.append({
                    "id": item_id,
                    "type": collection[:-1],
                    "slug": item["slug"],
                    "date": item["date"],
                    "status": "publish",
                    "title": html.unescape(title).strip(),
                    "content_text": _content_to_text(content),
                    "links": _extract_links(content),
                })
                if len(records) > MAX_ITEMS:
                    raise WordPressInventoryError(
                        "The WordPress inventory exceeded the safe item limit."
                    )

            if len(result) < PER_PAGE:
                return records

        raise WordPressInventoryError(
            "The WordPress inventory exceeded the maximum safe page count."
        )

    def fetch(self):
        """Return all publicly published posts and pages, or fail closed."""
        posts = self._fetch_collection("posts")
        pages = self._fetch_collection("pages")
        combined = posts + pages
        combined.sort(key=lambda item: (item["type"], item["id"]))
        return combined
