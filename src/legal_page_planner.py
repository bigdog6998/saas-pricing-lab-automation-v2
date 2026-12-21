"""Generate substantive legal-page review drafts without publishing or contacting WordPress.

This module is deliberately offline and preparation-only. It does not provide
legal advice, determine legal compliance, or infer unknown site practices.
"""
from collections.abc import Mapping


PAGE_FIELDS = {
    "about": ("site_name", "site_purpose", "owner_identity", "contact_email"),
    "privacy_policy": (
        "site_name", "site_url", "owner_identity", "contact_email",
        "data_collected", "data_use", "cookies_and_storage",
        "analytics_services", "advertising_services", "adsense_enabled",
        "adsense_data_use_and_cookies", "personalized_ads_controls",
        "consent_management_platform", "third_party_services", "data_retention",
        "privacy_rights_process", "children_privacy",
        "international_data_transfers", "contact_form_and_comments",
        "privacy_effective_date",
    ),
    "terms_of_use": ("site_name", "site_url", "owner_identity", "jurisdiction", "contact_email"),
    "general_disclaimer": ("site_name", "site_purpose", "content_scope", "contact_email"),
    "contact": ("site_name", "contact_email", "contact_response_expectations"),
    "editorial_policy": (
        "site_name", "editorial_research_process", "editorial_review_process",
        "editorial_ai_use", "monetization_and_conflicts", "corrections_contact",
    ),
    "corrections_policy": (
        "site_name", "corrections_contact", "corrections_process",
        "review_update_policy",
    ),
}


def _clean_profile(profile):
    if not isinstance(profile, Mapping):
        raise ValueError("Site profile must be a mapping of confirmed facts.")
    cleaned = {}
    for key, value in profile.items():
        if not isinstance(key, str):
            continue
        if isinstance(value, str):
            cleaned[key] = value.strip()
        elif isinstance(value, bool):
            cleaned[key] = "Yes" if value else "No"
        elif value is None:
            cleaned[key] = ""
        else:
            raise ValueError("Profile values must be text, yes/no booleans, or null.")
    return cleaned


def _value(facts, field):
    value = facts.get(field, "")
    return value if value else f"[OWNER INPUT REQUIRED: {field}]"


def _page_body(slug, facts):
    v = lambda field: _value(facts, field)
    templates = {
        "about": [
            ("What this site does", f"{v('site_name')} is an independent informational publication. {v('site_purpose')}"),
            ("Who operates the site", f"Operator information provided for owner review: {v('owner_identity')} The public-facing publication name is {v('site_name')}."),
            ("Editorial approach", "Our goal is to explain software pricing and product information clearly. Readers should check vendors' current terms and pricing before making a purchasing decision."),
            ("Contact", f"Questions or feedback may be sent to {v('contact_email')}."),
        ],
        "privacy_policy": [
            ("Who is responsible", f"This policy describes privacy practices for {v('site_name')} ({v('site_url')}), operated by {v('owner_identity')}."),
            ("Information that may be processed", f"Categories of information collected by this site and its providers: {v('data_collected')}. Site operation and security may involve technical information such as IP addresses, browser details, device/request information, and security logs. Other information collected through forms, comments, or direct messages is: {v('contact_form_and_comments')}."),
            ("How information is used", f"Information is used for site operation, security, responding to inquiries, and the additional purposes described here: {v('data_use')}."),
            ("Cookies and similar technologies", f"Cookies, local storage, and similar technologies used by this site or its providers: {v('cookies_and_storage')}."),
            ("Analytics", f"Analytics services and their current status: {v('analytics_services')}."),
            ("Advertising and AdSense", f"Advertising services: {v('advertising_services')}. AdSense enabled status: {v('adsense_enabled')}. AdSense-related data use and cookies: {v('adsense_data_use_and_cookies')}."),
            ("Advertising choices and consent", f"Personalized advertising controls: {v('personalized_ads_controls')}. Consent-management platform and geographic consent behavior: {v('consent_management_platform')}."),
            ("Third-party services and international transfers", f"Third-party services that may process information and relevant transfer details: {v('third_party_services')}; {v('international_data_transfers')}."),
            ("Retention and privacy requests", f"Retention practices: {v('data_retention')}. To request access, correction, or deletion, contact {v('contact_email')} and follow this process: {v('privacy_rights_process')}."),
            ("Children's privacy", f"Audience and children's privacy practices: {v('children_privacy')}."),
            ("Contact and effective date", f"Privacy questions: {v('contact_email')}. Effective date: {v('privacy_effective_date')}."),
        ],
        "terms_of_use": [
            ("Agreement and scope", f"These terms apply to use of {v('site_name')} at {v('site_url')}. By using the site, visitors agree to use it lawfully and in accordance with these terms."),
            ("Informational content only", "The site provides general information about software, SaaS products, pricing, plans, and features. Content is not professional, legal, financial, tax, security, or procurement advice."),
            ("Accuracy and changing products", "Software plans, prices, features, availability, and vendor terms can change without notice. Readers should verify important details directly with the vendor before relying on them."),
            ("Permitted use and intellectual property", "Visitors may access the site for personal or internal business research. They may not misuse the site, interfere with its operation, scrape it in a manner that harms the service, or republish protected material without permission. Ownership and permissions for site materials must be confirmed before publication: [OWNER REVIEW REQUIRED]."),
            ("Third-party sites and services", "Links to third-party websites are provided for convenience. Their content, availability, privacy practices, products, and terms are controlled by those third parties."),
            ("Disclaimers and limitations", "The site is provided on an informational basis. To the extent permitted by applicable law, no guarantee is made that content is complete, current, or error-free. Any legally enforceable limitation must be reviewed for the stated jurisdiction."),
            ("Governing law and contact", f"Jurisdiction and governing-law details for review: {v('jurisdiction')}. Contact: {v('contact_email')}."),
        ],
        "general_disclaimer": [
            ("Informational purpose", f"{v('site_name')} provides general informational content. Its purpose is: {v('site_purpose')}."),
            ("No professional advice", "Articles are not legal, financial, tax, cybersecurity, or other professional advice. Readers should assess their own needs and seek qualified advice where appropriate."),
            ("Pricing and product information", f"Content scope and limitations: {v('content_scope')}. Prices, plan names, features, taxes, discounts, and availability may vary by country, currency, billing term, and vendor changes."),
            ("Third-party products", "Mention of a software vendor or product is not a guarantee or endorsement. Product decisions should be based on the reader's requirements and the vendor's current terms."),
            ("Corrections and contact", f"We aim to correct verified errors and update stale information. Contact {v('contact_email')} to report a concern."),
        ],
        "contact": [
            ("How to reach us", f"Contact {v('site_name')} by email at {v('contact_email')}."),
            ("What to include", "Please include the page URL, a concise description of your question or the issue, and supporting sources where relevant. Do not send passwords, payment-card details, or other unnecessary sensitive information."),
            ("Response expectations", f"Our target response time is {v('contact_response_expectations')}. This is an aim, not a guaranteed response deadline."),
            ("Privacy-related requests", f"For privacy requests, use {v('contact_email')} and clearly identify the request. Additional verification may be needed before action is taken."),
        ],
        "editorial_policy": [
            ("Editorial purpose", f"{v('site_name')} aims to help readers understand software pricing, compare SaaS plans, and evaluate features using clear, useful, and current information."),
            ("Research and sourcing", f"Research process: {v('editorial_research_process')}. Pricing and feature claims should be checked against vendor documentation or other reliable primary sources, with dates and regional context recorded where possible."),
            ("Writing and review", f"Review process: {v('editorial_review_process')}. Articles should be original, readable, useful for the searcher's intent, and checked for factual accuracy, broken links, and material omissions."),
            ("Use of AI and automation", f"AI and automation use: {v('editorial_ai_use')}. AI assistance does not replace source verification, editorial checks, or responsibility for published content."),
            ("Independence and monetization", f"Monetization and potential conflicts: {v('monetization_and_conflicts')}. Any future change to advertising, sponsorship, affiliate, or other commercial arrangements must be reflected accurately before it begins."),
            ("Corrections", f"Send correction requests to {v('corrections_contact')}."),
        ],
        "corrections_policy": [
            ("How to report an issue", f"Send the page URL, the statement in question, and supporting evidence to {v('corrections_contact')}."),
            ("How reports are assessed", f"Correction review process: {v('corrections_process')}. Reports are assessed against reliable sources, with particular care for pricing, product availability, plan limits, and feature changes."),
            ("How changes are handled", "Clear, low-risk factual errors may be corrected after verification. Disputed, uncertain, or materially consequential changes should be escalated for human review. Significant changes should be documented transparently where appropriate."),
            ("Ongoing review", f"Review and update policy: {v('review_update_policy')}. Updated information should not be represented as current until it has been checked against an appropriate source."),
            ("Contact", f"Correction requests: {v('corrections_contact')}."),
        ],
    }
    return templates[slug]


def build_legal_page_plan(profile):
    """Return seven substantive owner-review drafts; every page remains non-publishable."""
    facts = _clean_profile(profile)
    pages = []
    for slug, fields in PAGE_FIELDS.items():
        missing = [field for field in fields if not facts.get(field)]
        sections = _page_body(slug, facts)
        lines = [
            f"# {slug.replace('_', ' ').title()}",
            "",
            "> OWNER REVIEW REQUIRED — planning draft only, not legal advice or approved for publication.",
            "",
        ]
        for heading, body in sections:
            lines.extend([f"## {heading}", "", body, ""])
        lines.extend([
            "## Owner publication checklist",
            "- Verify every statement against the site's actual practices and current vendor documentation.",
            "- Replace every OWNER INPUT REQUIRED marker.",
            "- Review jurisdiction-specific legal requirements and obtain qualified legal review where appropriate.",
            "- Confirm the effective date and all third-party disclosures.",
            "- Obtain separate explicit owner approval before any WordPress page is created or published.",
        ])
        pages.append({
            "slug": slug.replace("_", "-"),
            "title": slug.replace("_", " ").title(),
            "status": "needs_user_input" if missing else "ready_for_owner_review",
            "missing_fields": missing,
            "content": "\n".join(lines) + "\n",
            "publishable": False,
        })
    return {
        "status": "needs_user_input" if any(p["missing_fields"] for p in pages) else "ready_for_owner_review",
        "pages": pages,
        "wordpress_requests": 0,
        "wordpress_writes": 0,
        "published": False,
    }
