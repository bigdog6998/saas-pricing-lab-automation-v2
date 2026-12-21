"""Idempotent, staging-only WordPress page builder.

Creates or updates a fixed set of informational pages as drafts. It never
publishes, schedules, deletes, or edits pages outside its allowlisted slugs.
"""
from __future__ import annotations

import base64
from html import escape
import json
import os
import re
import time
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


STAGING_HOST = "staging.saaspricinglab.com"
EXPECTED_USERNAME = "saas_automation"
CONTACT_EMAIL = os.getenv("SITE_CONTACT_EMAIL", "SITE_CONTACT_EMAIL_REQUIRED").strip()
CONTACT_EMAIL_CONFIGURED = bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", CONTACT_EMAIL))
MAX_RESPONSE_BYTES = 1_000_000
MAX_CONTENT_LENGTH = 100_000
MAX_TITLE_LENGTH = 200
MANAGED_PAGE_MARKER = "<p>STAGING DRAFT — OWNER REVIEW REQUIRED BEFORE PUBLICATION.</p>"
VERIFY_ATTEMPTS = 5
VERIFY_DELAY_SECONDS = 0.5
LOOKUP_STATUSES = ("draft", "private", "publish", "pending", "future", "trash")
ALLOWED_SLUGS = {
    "home", "about", "contact", "privacy-policy", "terms-of-use",
    "general-disclaimer", "editorial-policy", "corrections-policy",
}


class PageBuilderError(RuntimeError):
    """Base error for safe page-builder failures."""


class PageBuilderTransportError(PageBuilderError):
    """Network/server failure; request outcome may be uncertain."""


class PageBuilderResponseError(PageBuilderError):
    """WordPress rejected a request."""


class PageBuilderConflictError(PageBuilderError):
    """A page exists but cannot safely be changed."""


class PageBuilderUncertainError(PageBuilderError):
    """A write may have succeeded but exact verification was unavailable."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, new_url):
        return None


def _transport(method, url, payload, headers, timeout):
    body = None if payload is None else json.dumps(
        payload, ensure_ascii=False
    ).encode("utf-8")
    request = Request(url, data=body, headers=headers, method=method)
    try:
        with build_opener(_NoRedirect()).open(request, timeout=timeout) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as error:
        if 300 <= error.code < 400:
            # Redirects are not definite failures: WordPress or an upstream
            # proxy may have processed a write before returning the redirect.
            # Treat the result as uncertain so callers verify by GET only.
            raise PageBuilderTransportError(
                "WordPress redirected the request; write outcome may be uncertain."
            ) from error
        if error.code >= 500:
            raise PageBuilderTransportError(
                "WordPress server error; write outcome may be uncertain."
            ) from error
        # Surface only WordPress's short REST error code/message. Never log
        # request headers, credentials, or the response body verbatim.
        try:
            error_payload = json.loads(error.read(MAX_RESPONSE_BYTES + 1).decode("utf-8"))
            wp_code = error_payload.get("code") if isinstance(error_payload, dict) else None
            wp_message = error_payload.get("message") if isinstance(error_payload, dict) else None
            error_data = error_payload.get("data") if isinstance(error_payload, dict) else None
            error_params = error_data.get("params") if isinstance(error_data, dict) else None
            status_detail = error_params.get("status") if isinstance(error_params, dict) else None
        except (UnicodeDecodeError, json.JSONDecodeError, OSError):
            wp_code, wp_message, status_detail = None, None, None
        details = []
        if isinstance(wp_code, str) and re.fullmatch(r"[a-zA-Z0-9_\\-]{1,80}", wp_code):
            details.append(f"code={wp_code}")
        def safe_diagnostic_text(value):
            if not isinstance(value, str):
                return None
            redacted = re.sub(
                r"(?i)\b(?:token|password|secret|authorization|api[_ -]?key|key)\s*[:=]\s*(?:bearer\s+)?\S+",
                "[redacted]",
                value,
            )
            redacted = re.sub(r"(?i)\bbearer\s+\S+", "[redacted]", redacted)
            filtered = re.sub(r"[^A-Za-z0-9_ .,;:()\[\]/-]", "", redacted)
            filtered = " ".join(filtered.split())[:240]
            return filtered or None

        # Both server-controlled text fields are filtered before they can
        # appear in logs. Never print the response body or headers.
        safe_message = safe_diagnostic_text(wp_message)
        if safe_message:
            details.append(f"message={safe_message}")
        safe_status_detail = safe_diagnostic_text(status_detail)
        if safe_status_detail:
            details.append(f"status_detail={safe_status_detail}")
        suffix = "; " + "; ".join(details) if details else ""
        raise PageBuilderResponseError(
            f"WordPress rejected the request (HTTP {error.code}{suffix})."
        ) from error
    except (URLError, TimeoutError, OSError) as error:
        raise PageBuilderTransportError(
            "WordPress connection failed; sensitive details were withheld."
        ) from error
    if len(raw) > MAX_RESPONSE_BYTES:
        raise PageBuilderTransportError("WordPress response exceeded the size limit.")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise PageBuilderTransportError("WordPress returned invalid JSON.") from error


@dataclass(frozen=True)
class PageSpec:
    slug: str
    title: str
    content: str


def _page(slug: str, title: str, sections: list[tuple[str | None, str]]) -> PageSpec:
    # Every managed page is created as a staging draft. Keep a visible review
    # marker so boilerplate is not mistaken for owner-approved publication copy.
    blocks = [MANAGED_PAGE_MARKER]
    for heading, paragraph in sections:
        if heading:
            blocks.append(f"<h2>{escape(heading)}</h2>")
        blocks.append(f"<p>{escape(paragraph)}</p>")
    return PageSpec(slug, title, "\n".join(blocks))


PAGES = (
    _page("home", "Home", [
        (None, "Understand SaaS pricing and make more informed software decisions. SaaS Pricing Lab is an independent informational website focused on clear explanations of software plans, features, billing terms, and pricing differences."),
        ("Explore SaaS Pricing Lab", "Explore practical SaaS pricing guides, software comparisons, and research. We are building a carefully researched library; individual guides will be added as they are completed and verified."),
        ("SaaS Pricing Guides", "Learn how subscription tiers, user limits, usage allowances, billing cycles, and add-ons can affect the total cost of software."),
        ("Software Comparisons", "Compare plans and important feature differences using available vendor documentation. Always confirm current details with the software provider before purchasing."),
        ("Pricing Research", "Our research aims to prioritize official vendor pricing pages and product documentation, with dates and important conditions made clear."),
        ("Featured Guides", "New guides will appear here as research is completed. We do not list invented products, prices, or article links."),
        ("Why SaaS Pricing Lab?", "We aim to make pricing information easier to understand, distinguish documented facts from interpretation, and correct material errors when identified. No vendor partnership or endorsement is implied."),
        ("Latest Insights", "The article library is being built. Check back as new research and comparisons are completed."),
        ("Coming Soon", "More independently researched SaaS pricing resources are in development. Questions or source updates can be sent to " + CONTACT_EMAIL + "."),
    ]),
    _page("about", "About", [
        (None, "SaaS Pricing Lab is an informational website focused on helping readers understand software-as-a-service pricing, subscription plans, feature limits, billing terms, and product comparisons."),
        ("What We Cover", "Our planned coverage includes pricing structures, plan differences, usage limits, billing conditions, and practical comparisons that help readers know what to verify before choosing software."),
        ("Our Research Approach", "We aim to prioritize official vendor pricing pages and documentation, record when information was checked, distinguish documented facts from our interpretation, and explain material conditions or limitations. Pricing and features can change, so readers should verify important details with the vendor."),
        ("Independence", "Product names and trademarks are used for identification, and their appearance does not imply endorsement. We distinguish documented vendor statements from our explanations and comparisons. No affiliate marketing or affiliate links are used."),
        ("Contact", "Questions, feedback, and source updates are welcome at " + CONTACT_EMAIL + "."),
    ]),
    _page("contact", "Contact", [
        (None, "Contact SaaS Pricing Lab by email for general questions, feedback, source updates, or evidence-based requests to correct information."),
        ("Email", "Please write to " + CONTACT_EMAIL + ". Include the page URL and relevant source links when reporting a possible error."),
        ("Corrections and Updates", "We review correction requests against reliable evidence. Material errors may be corrected, and relevant notes may be added where appropriate. Routine vendor price changes may be reflected during later content reviews."),
        ("Response Times", "We appreciate every message, but a response or resolution time is not guaranteed. Please do not send passwords, payment details, or other sensitive personal information."),
    ]),
    _page("privacy-policy", "Privacy Policy", [
        (None, "SaaS Pricing Lab is an informational website. This policy explains the general approach to information that may be provided when you contact the site. It should be updated if the site's actual tools or data practices change."),
        ("Information You Send", "If you email us, we receive the information and contact details you choose to include. We use that information as reasonably necessary to read and respond to your message, review source updates, or consider correction requests. Do not send passwords, payment details, or sensitive personal information."),
        ("Information Collected by the Website", "We do not claim that visitor accounts, contact forms, analytics, or other tracking tools are currently active. Technical information may be processed by the hosting provider or other services required to deliver and protect the website; the details depend on the services actually enabled."),
        ("Cookies and Third-Party Services", "The owner reported that no cookie banner was present when last discussed on 2026-12-10; current consent tooling and regional behavior have not been verified. The website or third-party services may use cookies or similar technologies for site operation, security, embedded content, or services that may be enabled. This policy must identify the actual tools and choices before publication."),
        ("Advertising", "Google AdSense is the intended revenue model. The owner reported on 2026-12-10 that AdSense was not yet approved or active; recheck the current account and site status before publication and update this disclosure before activation. Consent, cookie, and data-handling details must also be confirmed."),
        ("External Links", "Pages may link to external websites. Those sites operate under their own privacy policies and practices, which we do not control."),
        ("Retention and Security", "Actual retention periods, backup practices, security measures, and the process for privacy requests must be confirmed by the owner before publication. [OWNER INPUT REQUIRED: data_retention_and_security]."),
        ("Children's Privacy", "The owner reports that the site is intended for a general audience and is not directed to children under 13. Confirm the actual audience, content, data practices, and applicable requirements before publication."),
        ("Changes and Contact", "This policy may be updated when the website or its services change. This draft does not include a home address or phone number; the owner should confirm whether any additional contact channel is published. No affiliate marketing or affiliate links are intended. Questions about this policy may be sent to " + CONTACT_EMAIL + "."),
    ]),
    _page("terms-of-use", "Terms of Use", [
        (None, "By using SaaS Pricing Lab, you agree to use the website lawfully and in a way that does not interfere with its operation or other visitors' use."),
        ("Informational Content", "The website provides general educational and informational material about software pricing, plans, features, and billing. It is not a substitute for reviewing a vendor's current terms or obtaining professional advice."),
        ("Permitted Use", "Permitted use, reuse, and redistribution rights for website content must be confirmed by the owner before publication. [OWNER INPUT REQUIRED: content_license_and_permitted_use]."),
        ("Intellectual Property", "Website text and original materials are intended to remain the property of their respective rights holders. Product names, logos, and trademarks belong to their owners; their appearance does not imply sponsorship or endorsement."),
        ("Third-Party Websites", "External links are provided for convenience. SaaS Pricing Lab does not control third-party websites, their availability, terms, pricing, or privacy practices."),
        ("No Warranties", "Content is provided on an informational basis and may be incomplete, outdated, or contain errors. To the extent permitted by law, the website is provided without warranties of any kind."),
        ("Limitation and Changes", "Any limitation of liability must be reviewed for the applicable jurisdiction and cannot exclude liability that the law does not permit to be excluded. Updated terms should be reviewed and made effective in accordance with applicable law. [OWNER REVIEW REQUIRED: governing law and enforceability]."),
        ("Contact", "Questions about these terms may be sent to " + CONTACT_EMAIL + "."),
    ]),
    _page("general-disclaimer", "General Disclaimer", [
        (None, "SaaS Pricing Lab publishes general educational and informational content about software-as-a-service pricing, plans, features, and billing."),
        ("Verify Information with Vendors", "Software prices, discounts, plan names, feature limits, taxes, renewal terms, and availability can change without notice. Always confirm current details directly with the software provider and review its contract before making a purchase."),
        ("No Professional Advice", "Website content is not legal, financial, tax, procurement, cybersecurity, or other professional advice. Consider your own requirements and seek qualified advice where appropriate."),
        ("Accuracy and Completeness", "We aim to use reliable sources and correct material errors, but we cannot guarantee that every detail is complete, current, or error-free. Information may not cover every plan, region, currency, promotion, or contractual condition."),
        ("Independent References", "Software vendors mentioned are independent third parties. Names and trademarks are used for identification only; no partnership, sponsorship, or endorsement is implied."),
        ("Contact", "Questions or source corrections may be sent to " + CONTACT_EMAIL + "."),
    ]),
    _page("editorial-policy", "Editorial Policy", [
        (None, "This policy describes the editorial standards SaaS Pricing Lab aims to follow when preparing informational content. It is a statement of intended practice, not a claim that every process has been completed for every page."),
        ("Source-First Research", "We aim to prioritize official vendor pricing pages, plan descriptions, product documentation, and other primary sources. Secondary sources may provide context but should not replace primary evidence when primary information is available."),
        ("Pricing Context", "Research should record the date checked and explain material conditions such as billing frequency, per-user charges, usage limits, add-ons, taxes, regional differences, promotional pricing, and renewal terms when relevant and supported by sources."),
        ("Facts and Interpretation", "Content should distinguish information stated by a vendor from our explanations, comparisons, and interpretation. Unknown or unverified details should not be presented as facts."),
        ("Independence and Reviews", "No paid placement or affiliate influence is intended. We do not claim hands-on product testing, fabricated reviews, or vendor endorsements. Any future commercial relationship would require clear disclosure and a policy update."),
        ("Corrections", "Evidence-based correction requests are reviewed against reliable sources. Material errors may be corrected with notes where appropriate. Routine price changes may be handled as normal content updates."),
        ("Contact", "Questions about editorial standards may be sent to " + CONTACT_EMAIL + "."),
    ]),
    _page("corrections-policy", "Corrections Policy", [
        (None, "SaaS Pricing Lab aims to make its pricing information clear and useful. If you identify a possible factual error, please send an evidence-based correction request."),
        ("How to Request a Correction", "Email " + CONTACT_EMAIL + " with the page URL, the statement you believe is incorrect, an explanation, and links to reliable supporting sources. Official vendor pricing pages or documentation are especially helpful."),
        ("How Requests Are Reviewed", "We aim to compare the request with relevant source material and determine whether the content contains a material factual error, missing condition, or unclear explanation. We may contact the sender for clarification where appropriate."),
        ("What May Be Changed", "Material errors may be corrected, and an explanatory note may be added when useful. Routine changes to vendor prices, plan names, or features may be reflected as part of normal content maintenance rather than marked as corrections."),
        ("Response Times", "We appreciate correction requests, but do not guarantee a response or completion deadline. We may be unable to act on requests that lack sufficient evidence."),
        ("Contact", "Please send correction requests to " + CONTACT_EMAIL + "."),
    ]),
)


def _validate_managed_markup(content: str) -> None:
    """Allow only balanced, attribute-free paragraph and section-heading tags."""
    tokens = re.findall(r"</?[^>]+>", content)
    allowed = {"<p>", "</p>", "<h2>", "</h2>"}
    if any(token not in allowed for token in tokens):
        raise ValueError("Page content contains markup outside the safe tag allowlist.")
    remaining = re.sub(r"</?[^>]+>", "", content)
    if "<" in remaining or ">" in remaining:
        raise ValueError("Page content contains malformed HTML markup.")
    stack = []
    for token in tokens:
        if token in {"<p>", "<h2>"}:
            if stack:
                raise ValueError("Page content contains improperly nested markup.")
            stack.append(token[1:-1])
        else:
            closing = token[2:-1]
            if not stack or stack.pop() != closing:
                raise ValueError("Page content contains unbalanced markup.")
    if stack:
        raise ValueError("Page content contains unbalanced markup.")


def _validate_page(spec: PageSpec) -> None:
    if not CONTACT_EMAIL_CONFIGURED:
        raise ValueError(
            "A valid, site-owner-approved SITE_CONTACT_EMAIL is required before staging pages can be built."
        )
    if not isinstance(spec, PageSpec):
        raise ValueError("Page specification is invalid.")
    if spec.slug not in ALLOWED_SLUGS:
        raise ValueError("Page slug is not allowlisted.")
    if not isinstance(spec.title, str) or not spec.title.strip() or len(spec.title) > MAX_TITLE_LENGTH:
        raise ValueError("Page title is invalid.")
    if not isinstance(spec.content, str) or not spec.content.strip() or len(spec.content) > MAX_CONTENT_LENGTH:
        raise ValueError("Page content is invalid.")
    _validate_managed_markup(spec.content)
    if not spec.content.startswith(MANAGED_PAGE_MARKER):
        raise ValueError("Managed page content must retain the staging ownership marker.")
    if CONTACT_EMAIL not in spec.content:
        raise ValueError("Every managed page must include the approved contact email.")


class WordPressPageBuilder:
    """Create/update only allowlisted staging pages, always as drafts."""

    def __init__(self, site_url, username, application_password, transport=None, timeout=15):
        if not all(isinstance(v, str) and v.strip() for v in (site_url, username, application_password)):
            raise ValueError("Staging WordPress URL and protected credentials are required.")
        if username.strip() != EXPECTED_USERNAME:
            raise ValueError("Page builder requires the dedicated saas_automation account.")
        parsed = urlsplit(site_url.strip())
        if (parsed.scheme != "https" or parsed.hostname != STAGING_HOST
                or parsed.port not in (None, 443) or parsed.username or parsed.password
                or parsed.query or parsed.fragment):
            raise ValueError("Page builder accepts only the approved staging WordPress host.")
        if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or not 1 <= timeout <= 60:
            raise ValueError("Timeout must be between 1 and 60 seconds.")
        self.api_root = urlunsplit(("https", parsed.netloc, parsed.path.rstrip("/") + "/wp-json/wp/v2", "", ""))
        self.username = username.strip()
        self.password = application_password.strip()
        self.transport = transport or _transport
        self.timeout = timeout

    def _request(self, method, url, payload=None):
        token = base64.b64encode((self.username + ":" + self.password).encode()).decode("ascii")
        headers = {
            "Authorization": "Basic " + token,
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "SaaS-Pricing-Lab-Page-Builder/1.0",
        }
        return self.transport(method, url, payload, headers, self.timeout)

    @staticmethod
    def _raw(value):
        return value.get("raw") if isinstance(value, dict) else value

    def verify_identity(self):
        result = self._request("GET", self.api_root + "/users/me?" + urlencode({"context": "edit"}))
        user_id = result.get("id") if isinstance(result, dict) else None
        if (
            not isinstance(user_id, int)
            or isinstance(user_id, bool)
            or user_id <= 0
            or result.get("username") != self.username
            or result.get("roles") != ["saas_automation"]
        ):
            raise PageBuilderError("The dedicated saas_automation WordPress account could not be verified.")
        return {"user_id": user_id, "username": self.username, "roles": ["saas_automation"]}

    def _lookup(self, slug):
        # WordPress installations may reject the special "any" status value.
        # Query each standard status explicitly so drafts and non-drafts are
        # all checked before a create/update decision is made.
        found = {}
        for status in LOOKUP_STATUSES:
            query = urlencode({
                "slug": slug, "context": "edit", "per_page": 20,
                "status[]": status,
                "_fields": "id,slug,status,title,content",
            })
            result = self._request("GET", self.api_root + "/pages?" + query)
            if not isinstance(result, list):
                raise PageBuilderError("WordPress returned an invalid page lookup.")
            for page in result:
                page_id = page.get("id") if isinstance(page, dict) else None
                if (
                    not isinstance(page, dict)
                    or not isinstance(page_id, int)
                    or isinstance(page_id, bool)
                    or page_id <= 0
                    or page.get("slug") != slug
                    or page.get("status") != status
                ):
                    raise PageBuilderError(
                        "WordPress returned an invalid or mismatched page lookup."
                    )
                found[page_id] = page
        return list(found.values())

    def _is_managed_draft(self, page, spec):
        """Recognize only a draft carrying this builder's visible ownership marker."""
        title = self._raw(page.get("title")) if isinstance(page, dict) else None
        content = self._raw(page.get("content")) if isinstance(page, dict) else None
        return (
            isinstance(page, dict)
            and page.get("slug") == spec.slug
            and page.get("status") == "draft"
            and isinstance(title, str)
            and bool(title.strip())
            and isinstance(content, str)
            and content.startswith(MANAGED_PAGE_MARKER)
        )

    def _matches(self, page, spec):
        return (
            self._is_managed_draft(page, spec)
            and self._raw(page.get("content")) == spec.content
            and isinstance(page.get("id"), int)
            and not isinstance(page.get("id"), bool)
            and page["id"] > 0
        )

    def _verification_diagnostics(self, page, page_id, spec):
        if not isinstance(page, dict):
            return {
                "page_id_matches": False, "slug_matches": False,
                "is_draft": False, "title_matches": False,
                "content_matches": False,
            }
        title = self._raw(page.get("title"))
        content = self._raw(page.get("content"))
        return {
            "page_id_matches": page.get("id") == page_id,
            "slug_matches": page.get("slug") == spec.slug,
            "is_draft": page.get("status") == "draft",
            "title_matches": title == spec.title,
            "content_matches": content == spec.content,
        }

    def _verify_id(self, page_id, spec):
        query = urlencode({"context": "edit", "_fields": "id,slug,status,title,content"})
        url = self.api_root + f"/pages/{page_id}?" + query
        diagnostics = None
        # Some WordPress hosts briefly return stale page data immediately
        # after a successful write. Retry only the read; never repeat the POST.
        for attempt in range(VERIFY_ATTEMPTS):
            page = self._request("GET", url)
            diagnostics = self._verification_diagnostics(page, page_id, spec)
            if all(diagnostics.values()):
                return {"page_id": page_id, "slug": spec.slug, "title": spec.title, "status": "draft"}
            if attempt + 1 < VERIFY_ATTEMPTS:
                time.sleep(VERIFY_DELAY_SECONDS)
        failed = [key for key, matched in diagnostics.items() if not matched]
        raise PageBuilderUncertainError(
            "WordPress draft verification did not match expected fields after "
            f"{VERIFY_ATTEMPTS} read attempts; failed_checks={','.join(failed)}. "
            "No additional write was sent."
        )

    def upsert_draft(self, spec: PageSpec):
        _validate_page(spec)
        found = self._lookup(spec.slug)
        if len(found) > 1:
            raise PageBuilderConflictError("Multiple pages use a managed slug; no changes were made.")
        if found:
            page = found[0]
            if page.get("status") != "draft":
                raise PageBuilderConflictError(
                    "A non-draft page uses a managed slug; published or scheduled pages are never modified."
                )
            if not self._is_managed_draft(page, spec):
                raise PageBuilderConflictError(
                    "An existing draft uses a managed slug but lacks the expected ownership marker; no changes were made."
                )
            page_id = page.get("id")
            if not isinstance(page_id, int) or isinstance(page_id, bool) or page_id <= 0:
                raise PageBuilderError("Existing draft page ID is invalid.")
            try:
                updated = self._request("POST", self.api_root + f"/pages/{page_id}", {
                    "title": spec.title, "content": spec.content, "slug": spec.slug, "status": "draft",
                })
            except PageBuilderTransportError as error:
                # The update may have been applied before the connection
                # failed. Verify the existing page by ID using GET only.
                # Never issue a second update POST from this recovery path.
                try:
                    return self._verify_id(page_id, spec)
                except PageBuilderError as verify_error:
                    raise PageBuilderUncertainError(
                        "Draft update outcome is uncertain; read-only verification "
                        "did not confirm the requested content. No second write was sent."
                    ) from verify_error
            if (
                not isinstance(updated, dict)
                or not isinstance(updated.get("id"), int)
                or isinstance(updated.get("id"), bool)
                or updated["id"] != page_id
            ):
                raise PageBuilderUncertainError("WordPress did not confirm the draft update.")
            return self._verify_id(page_id, spec)

        try:
            created = self._request("POST", self.api_root + "/pages", {
                "title": spec.title, "content": spec.content, "slug": spec.slug, "status": "draft",
            })
        except PageBuilderTransportError as error:
            # Do not blindly repeat a POST. Check once for an exact draft match.
            try:
                recovered = self._lookup(spec.slug)
            except PageBuilderError as verify_error:
                raise PageBuilderUncertainError(
                    "Page creation may have succeeded; verification failed and no retry was sent."
                ) from verify_error
            if len(recovered) == 1 and self._matches(recovered[0], spec):
                return self._verify_id(recovered[0]["id"], spec)
            raise PageBuilderUncertainError(
                "Page creation outcome is uncertain; no second create request was sent."
            ) from error
        if (
            not isinstance(created, dict)
            or not isinstance(created.get("id"), int)
            or isinstance(created.get("id"), bool)
            or created["id"] <= 0
        ):
            raise PageBuilderUncertainError("WordPress did not return a valid page ID.")
        return self._verify_id(created["id"], spec)

    def build_all(self, pages=PAGES):
        if not isinstance(pages, (tuple, list)) or not pages:
            raise ValueError("A non-empty page manifest is required.")
        if len({p.slug for p in pages if isinstance(p, PageSpec)}) != len(pages):
            raise ValueError("Page manifest contains duplicate or invalid entries.")
        # Validate every page and owner-supplied business detail before the
        # first authenticated WordPress request.
        for spec in pages:
            _validate_page(spec)
        self.verify_identity()
        results = []
        for spec in pages:
            results.append(self.upsert_draft(spec))
        return results


def main():
    if os.getenv("CONFIRM_STAGING_PAGE_DRAFTS", "").strip().lower() != "true":
        raise SystemExit("Stopped safely: set CONFIRM_STAGING_PAGE_DRAFTS=true only for a deliberate staging draft run.")
    site_url = os.getenv("WP_URL", "").strip()
    username = os.getenv("WP_USER", "").strip()
    password = os.getenv("WP_APP_PASSWORD", "").strip()
    builder = WordPressPageBuilder(site_url, username, password)
    results = builder.build_all()
    print(json.dumps({"created_or_updated_drafts": results, "count": len(results), "published": False}, indent=2))


if __name__ == "__main__":
    main()
