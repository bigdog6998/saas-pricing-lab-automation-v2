# Legal-page preparation (owner review required)

The legal-page planner prepares a review packet for these site pages:

- About
- Privacy Policy
- Terms of Use
- General Disclaimer
- Contact
- Editorial Policy
- Corrections Policy

## Safety boundary

This is deliberately a **preparation-only** feature. It does not connect to
WordPress, call an API, create pages, edit pages, or publish anything. It does
not generate final legal advice or claim that a policy complies with any law.
Each page remains marked `publishable: false`, even when all requested facts
are supplied. A complete profile only advances the packet to
`ready_for_owner_review`.

The planner never fills in site-specific facts by guessing. Empty or missing
values are listed in `missing_fields` and shown as `[OWNER INPUT REQUIRED]`.
The owner must verify the facts, obtain any appropriate legal review, approve
the final wording, and separately authorize any later WordPress action.

## Required owner-confirmed information

The page-specific field names are defined in `src/legal_page_planner.py`.
They cover the site's identity and purpose, contact details, jurisdiction,
data collected and used, cookies/storage, analytics, explicit AdSense status
and data/cookie disclosures, personalized-ad controls, consent-management
tools, third-party services, data retention, privacy-rights handling, children's
privacy, international transfers, editorial research/review practices,
automation/AI use, corrections, and update process. The planner requires
these details to be supplied and verified; it does not assume which services
or advertising settings the site actually uses.

Do not put passwords, API keys, WordPress application passwords, or other
secrets in this profile. Only factual public-facing business/site information
belongs here.

## Developer use

Call `build_legal_page_plan(profile)` with a mapping of owner-confirmed values.
The result contains seven page plans and explicit zero counts for WordPress
requests and writes. This function has no network or filesystem dependencies.
