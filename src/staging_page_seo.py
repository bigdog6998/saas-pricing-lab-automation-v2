"""One-time, fail-closed Yoast metadata update for existing staging pages.

Only SEO title, meta description, and focus keyphrase post meta are changed.
Page body content, publication status, URLs, and production are untouched.
"""
from __future__ import annotations

import os
import re
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .wordpress_client import WordPressDraftClient


STAGING_URL = "https://staging.saaspricinglab.com"



class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, new_url):
        return None


class _RobotsParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.noindex = False

    def handle_starttag(self, tag, attrs):
        if tag.casefold() != "meta":
            return
        values = {name.casefold(): value for name, value in attrs if name}
        name = (values.get("name") or "").casefold()
        content = (values.get("content") or "").casefold()
        if name in {"robots", "googlebot", "bingbot"} and re.search(
            r"(?:^|[,\\s;])(?:noindex|none)(?:$|[,\\s;])", content
        ):
            self.noindex = True


def verify_staging_noindex():
    """Require a public staging noindex signal before any metadata write."""
    request = Request(
        STAGING_URL + "/",
        headers={"User-Agent": "SaaSPricingLabSEOSetup/1.0"},
        method="GET",
    )
    try:
        opener = build_opener(_NoRedirectHandler())
        with opener.open(request, timeout=20) as response:
            if response.status != 200 or response.geturl() != STAGING_URL + "/":
                raise PermissionError("Staging homepage response did not match the expected HTTPS URL.")
            raw = response.read(2 * 1024 * 1024 + 1)
            headers = response.headers
    except (HTTPError, URLError, TimeoutError, OSError) as error:
        raise RuntimeError("Could not verify staging noindex before SEO metadata changes.") from error
    if len(raw) > 2 * 1024 * 1024:
        raise RuntimeError("Staging homepage exceeded the safe noindex verification size limit.")
    parser = _RobotsParser()
    parser.feed(raw.decode("utf-8", errors="replace"))
    x_robots = headers.get("X-Robots-Tag", "")
    if not parser.noindex and not re.search(
        r"(?:^|[,\\s;])(?:noindex|none)(?:$|[,\\s;])",
        str(x_robots).casefold(),
    ):
        raise PermissionError(
            "Staging noindex could not be verified; no page SEO metadata was changed."
        )


PAGE_SEO = (
    {
        "page_id": 93,
        "expected_title": "Understand SaaS Pricing. Make Smarter Software Decisions.",
        "seo": {
            "title": "SaaS Pricing Lab | Understand SaaS Pricing",
            "description": "SaaS Pricing Lab explains software pricing, compares plans, and highlights differences to help you make informed software decisions.",
            "focus_keyword": "SaaS pricing",
        },
    },
    {
        "page_id": 97,
        "expected_title": "About SaaS Pricing Lab",
        "seo": {
            "title": "About SaaS Pricing Lab | Our Mission",
            "description": "Learn about SaaS Pricing Lab's mission to make software pricing easier to understand through clear explanations, research, and practical comparisons.",
            "focus_keyword": "SaaS Pricing Lab",
        },
    },
    {
        "page_id": 101,
        "expected_title": "Contact SaaS Pricing Lab",
        "seo": {
            "title": "Contact SaaS Pricing Lab",
            "description": "Contact SaaS Pricing Lab with questions, feedback, topic suggestions, or reports about information that may need correction.",
            "focus_keyword": "Contact SaaS Pricing Lab",
        },
    },
    {
        "page_id": 99,
        "expected_title": "Privacy Policy",
        "seo": {
            "title": "Privacy Policy | SaaS Pricing Lab",
            "description": "SaaS Pricing Lab's privacy policy explains what information may be collected when you visit the site, how it may be used, and the choices available to you.",
            "focus_keyword": "SaaS Pricing Lab privacy policy",
        },
    },
    {
        "page_id": 103,
        "expected_title": "Terms of Use",
        "seo": {
            "title": "Terms of Use | SaaS Pricing Lab",
            "description": "Read the Terms of Use for SaaS Pricing Lab, covering informational purpose, accuracy, acceptable use, intellectual property, and liability limitations.",
            "focus_keyword": "SaaS Pricing Lab terms of use",
        },
    },
    {
        "page_id": 105,
        "expected_title": "General Disclaimer",
        "seo": {
            "title": "General Disclaimer | SaaS Pricing Lab",
            "description": "SaaS Pricing Lab's general disclaimer explains that content is for informational purposes, prices can change, and readers should verify details with providers.",
            "focus_keyword": "SaaS Pricing Lab disclaimer",
        },
    },
    {
        "page_id": 107,
        "expected_title": "Editorial Policy",
        "seo": {
            "title": "Editorial Policy | SaaS Pricing Lab",
            "description": "SaaS Pricing Lab's editorial policy covers research standards, pricing verification, comparison methodology, independence, and use of AI in content creation.",
            "focus_keyword": "SaaS Pricing Lab editorial policy",
        },
    },
    {
        "page_id": 109,
        "expected_title": "Corrections Policy",
        "seo": {
            "title": "Corrections Policy | SaaS Pricing Lab",
            "description": "SaaS Pricing Lab's corrections policy explains how to report errors, how correction requests are reviewed, and how confirmed errors are addressed.",
            "focus_keyword": "SaaS Pricing Lab corrections policy",
        },
    },
    {
        "page_id": 158,
        "expected_title": "Articles & Research",
        "seo": {
            "title": "SaaS Pricing Guides & Research | SaaS Pricing Lab",
            "description": "Browse practical guides, pricing analyses, and research from SaaS Pricing Lab to help you understand software pricing and make informed buying decisions.",
            "focus_keyword": "SaaS pricing research",
        },
    },
)


def update_existing_staging_pages(client=None):
    """Update and verify SEO-only metadata on the nine known staging pages."""
    if os.getenv("CONFIRM_STAGING_PAGE_SEO_UPDATE", "").strip().lower() != "true":
        raise PermissionError("A separate staging page SEO update approval is required.")
    site_url = os.getenv("WP_URL", STAGING_URL).strip()
    if site_url != STAGING_URL:
        raise PermissionError("Page SEO updates are restricted to staging.saaspricinglab.com.")
    if client is None:
        username = os.getenv("WP_USER", "").strip()
        application_password = os.getenv("WP_APP_PASSWORD", "").strip()
        if not username or not application_password:
            raise ValueError("Staging WordPress credentials must be configured as protected secrets.")
        client = WordPressDraftClient(site_url, username, application_password)

    api_root = getattr(client, "api_root", "")
    if not api_root.startswith(STAGING_URL + "/wp-json/wp/v2"):
        raise PermissionError("The WordPress client is not connected to the approved staging API.")
    identity = client.verify_current_user()
    if (
        not isinstance(identity, dict)
        or identity.get("read_only") is not True
        or identity.get("username") != "saas_automation"
        or identity.get("roles") != ["saas_automation"]
    ):
        raise PermissionError("The dedicated SaaS Automation WordPress account is required.")

    verify_staging_noindex()
    results = []
    for page in PAGE_SEO:
        result = client.update_page_seo_metadata(
            page["page_id"], page["expected_title"], page["seo"]
        )
        if (
            not isinstance(result, dict)
            or result.get("page_id") != page["page_id"]
            or result.get("verified") is not True
        ):
            raise RuntimeError("A staging page SEO update did not pass exact verification.")
        results.append(result)
        print(
            f"Verified page {page['page_id']}: "
            f"{'updated' if result.get('updated') else 'already current'}"
        )
    print(f"Verified SEO metadata on {len(results)} staging pages.")
    print("Page content and publication status were not changed.")
    print("Production was not accessed.")
    return results


def main():
    update_existing_staging_pages()


if __name__ == "__main__":
    main()
