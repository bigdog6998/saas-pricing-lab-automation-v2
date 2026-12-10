# Legal-page preparation drafts

The offline planner in `src/legal_page_planner.py` prepares substantive review
drafts for seven pages:

- About
- Privacy Policy
- Terms of Use
- General Disclaimer
- Contact
- Editorial Policy
- Corrections Policy

## What it does

The planner turns an explicitly supplied profile of confirmed site facts into
structured page text with meaningful sections, factual placeholders, and an
owner publication checklist. It distinguishes missing information from
explicit yes/no answers. The Privacy Policy draft includes sections for
technical data, cookies/storage, analytics, advertising and AdSense, consent
choices, third-party services, retention, privacy requests, children, and
international transfers.

## Safety boundary

This is preparation only. The planner has no WordPress client, network calls,
filesystem writes, or publishing capability. Every generated page remains
`publishable: false`, even when all fields are supplied. A complete profile
means only `ready_for_owner_review`.

Do not treat the generated wording as legal advice or a compliance guarantee.
Before publication, the owner must confirm the actual site practices, replace
all missing-information markers, verify vendor disclosures and jurisdictional
requirements, set an effective date, and approve the final text. Any later
WordPress creation or publication requires separate explicit authorization.

## Owner-confirmed facts

Supply only factual, non-secret information through the profile mapping.
Never include passwords, API keys, WordPress application passwords, or other
credentials. Unknown facts should remain blank so the planner flags them rather
than guessing. Third-party embeds, cookie behavior, advertising configuration,
and analytics must be checked against the actual live site and provider
settings before the Privacy Policy is finalized.

## Validation

The tests verify that seven substantive drafts are generated, missing facts
remain visible, explicit negative answers are preserved, and no WordPress
requests, writes, or publication are possible through this module.
