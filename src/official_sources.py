from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urlparse
from urllib.request import Request, urlopen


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


def fetch_official_page(url: str, approved_domains: list[str]) -> dict:
    """Fetch a public HTTPS page from an explicitly approved domain."""

    parsed = urlparse(url)

    if parsed.scheme != "https":
        raise ValueError("Only HTTPS pages are allowed.")

    if not parsed.hostname:
        raise ValueError("The URL must contain a hostname.")

    hostname = parsed.hostname.lower()

    approved = {
        domain.lower().removeprefix("www.")
        for domain in approved_domains
    }

    if hostname.removeprefix("www.") not in approved:
        raise ValueError("This website is not on the approved source list.")

    request = Request(
        url,
        headers={"User-Agent": "SaaSPricingLabResearch/1.0"}
    )

    with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        final_url = response.geturl()
        final_host = urlparse(final_url).hostname or ""

        if (
            urlparse(final_url).scheme != "https"
            or final_host.lower().removeprefix("www.") not in approved
        ):
            raise ValueError("The page redirected to an unapproved address.")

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
