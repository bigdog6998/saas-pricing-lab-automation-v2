# SaaS Pricing Lab legal-page profile

The module src/legal_site_profile.py contains non-secret site facts and clearly labelled owner-reported details. Unknown operational or legal details are left blank so the planner exposes them as required owner input. It is separate from runtime publishing configuration and contains no credentials.

The function build_saas_pricing_lab_legal_drafts() in src/saas_pricing_lab_legal_drafts.py passes that profile to the offline planner and returns the seven review drafts.

## Facts included

- Public identity: SaaS Pricing Lab; personally operated, with no LLC or corporation represented and no personal name displayed publicly.
- Website and contact: https://saaspricinglab.com and contact@saaspricinglab.com.
- Site purpose, general audience, worldwide audience with US focus, editorial process, AI assistance disclosure, and planned AdSense-only monetization.
- Operator jurisdiction, governing law, data collection/use, retention, privacy-request handling, contact response targets, and contact/comment collection details remain blank until confirmed.
- AdSense is explicitly recorded as not approved or active.
- Google Analytics is recorded as not installed/active to the owner's knowledge, with a required live-site verification caveat.
- Google Analytics is recorded only as not known to be installed; live-site verification remains required.
- The previously reported absence of a cookie banner is time-qualified; current consent tooling and regional behavior remain unverified.
- Planned correction, review, privacy-request, and retention practices are labelled as plans rather than falsely described as active systems.

## Intentionally unresolved

The planner must continue to flag cookie/storage behavior, AdSense cookie and data-use specifics, personalized-ad controls, consent-management details, third-party services/embeds, international transfers, and the privacy policy effective date. These require technical/provider verification or an owner-set date before the privacy page can be considered complete.

## Safety

This profile does not create WordPress pages, make network requests, publish content, activate AdSense, install analytics, or change live site settings. Every generated page remains publishable=false. The output is a review packet, not legal advice or a compliance guarantee. WordPress integration and publication require separate implementation, verification, and explicit owner approval.
