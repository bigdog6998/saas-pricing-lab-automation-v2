"""Prepare legal-page review packets without contacting or modifying WordPress.

This module intentionally creates planning drafts, not final legal advice or
publishable policies. Missing site-specific facts are surfaced for owner input.
It has no WordPress client, network, filesystem, or publishing dependencies.
"""

from collections.abc import Mapping


PAGE_REQUIREMENTS = {
    "about": {
        "title": "About",
        "fields": ("site_name", "site_purpose", "owner_identity", "contact_email"),
        "sections": ("What the site covers", "Who operates the site", "How to contact the site"),
    },
    "privacy": {
        "title": "Privacy Policy",
        "fields": (
            "site_name", "site_url", "owner_identity", "contact_email",
            "data_collected", "data_use", "cookies_and_storage",
            "analytics_services", "advertising_services", "adsense_enabled",
            "adsense_data_use_and_cookies", "personalized_ads_controls",
            "consent_management_platform", "third_party_services",
            "data_retention", "privacy_rights_process", "children_privacy",
            "international_data_transfers", "contact_form_and_comments",
            "privacy_effective_date",
        ),
        "sections": (
            "Information collected", "How information is used",
            "Cookies and similar technologies", "Analytics and advertising",
            "Google AdSense and advertising disclosures",
            "Consent and personalized advertising controls",
            "Third-party services and international transfers",
            "Data retention, privacy rights, and children's privacy",
            "Policy effective date and contact information",
        ),
    },
    "terms": {
        "title": "Terms of Use",
        "fields": ("site_name", "site_url", "owner_identity", "jurisdiction", "contact_email"),
        "sections": (
            "Acceptance and permitted use", "Intellectual property",
            "No professional advice", "Third-party links", "Limitations and changes",
            "Governing law and contact",
        ),
    },
    "disclaimer": {
        "title": "General Disclaimer",
        "fields": ("site_name", "site_purpose", "content_scope", "contact_email"),
        "sections": (
            "Informational purpose", "Accuracy and updates",
            "No professional advice", "Third-party products and services",
            "Contact information",
        ),
    },
    "contact": {
        "title": "Contact",
        "fields": ("site_name", "contact_email", "contact_response_expectations"),
        "sections": ("How to reach us", "What to include in a message", "Expected response"),
    },
    "editorial": {
        "title": "Editorial Policy",
        "fields": (
            "site_name", "editorial_research_process", "editorial_review_process",
            "editorial_ai_use", "corrections_contact",
        ),
        "sections": (
            "Research and sourcing", "Writing and review",
            "Use of automation or AI", "Independence and conflicts",
            "Corrections and feedback",
        ),
    },
    "corrections": {
        "title": "Corrections Policy",
        "fields": ("site_name", "corrections_contact", "corrections_process", "review_update_policy"),
        "sections": (
            "How to report an issue", "How reports are assessed",
            "How corrections are displayed", "Review and update practices",
        ),
    },
}

# Facts that should never be guessed by the generator.
SENSITIVE_OR_SITE_SPECIFIC_FIELDS = frozenset(
    field for page in PAGE_REQUIREMENTS.values() for field in page["fields"]
)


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


def build_legal_page_plan(profile):
    """Return seven owner-review plans; never infer missing site-specific facts."""
    facts = _clean_profile(profile)
    plans = []
    for slug, spec in PAGE_REQUIREMENTS.items():
        missing = [
            field for field in spec["fields"]
            if not facts.get(field)
        ]
        status = "needs_user_input" if missing else "ready_for_owner_review"
        lines = [
            f"# {spec['title']}",
            "",
            "> OWNER REVIEW REQUIRED. This is a planning draft, not legal advice,",
            "> not a final policy, and not approved for publication.",
            "",
            "## Confirmed site information",
        ]
        for field in spec["fields"]:
            value = facts.get(field, "")
            lines.append(f"- **{field.replace('_', ' ').capitalize()}:** {value or '[OWNER INPUT REQUIRED]'}")
        lines.extend(["", "## Proposed sections"])
        lines.extend(f"- {section}" for section in spec["sections"])
        lines.extend([
            "",
            "## Publication gate",
            "- Verify every factual statement and third-party service disclosure.",
            "- Obtain appropriate legal review for the site's jurisdiction and activities.",
            "- Owner must explicitly approve the final wording and publication.",
        ])
        plans.append({
            "slug": slug,
            "title": spec["title"],
            "status": status,
            "missing_fields": missing,
            "content": "\n".join(lines) + "\n",
            "publishable": False,
        })
    return {
        "status": (
            "needs_user_input"
            if any(plan["missing_fields"] for plan in plans)
            else "ready_for_owner_review"
        ),
        "pages": plans,
        "wordpress_requests": 0,
        "wordpress_writes": 0,
        "published": False,
    }
