# SaaS Pricing Lab legal-page profile

The module src/legal_site_profile.py contains only non-secret facts the owner has confirmed for SaaS Pricing Lab. It is separate from runtime publishing configuration and contains no credentials.

The function build_saas_pricing_lab_legal_drafts() in src/saas_pricing_lab_legal_drafts.py passes that profile to the offline planner and returns the seven review drafts.

## Facts included

- Public identity: SaaS Pricing Lab; personally operated, with no LLC or corporation represented and no personal name displayed publicly.
- Website and contact: https://saaspricinglab.com and contact@saaspricinglab.com.
- Purpose, audience, Illinois operator location, worldwide audience with US focus, editorial process, AI assistance disclosure, and planned AdSense-only monetization.
- AdSense is explicitly recorded as not approved or active.
- Google Analytics is recorded as not installed/active to the owner's knowledge, with a required live-site verification caveat.
- The WordPress new-post comments setting was off when checked; individual posts may override it. No dedicated contact-form plugin was identified, but custom collection paths have not been ruled out.
- Planned correction, review, privacy-request, and retention practices are labelled as plans rather than falsely described as active systems.

## Intentionally unresolved

The planner must continue to flag cookie/storage behavior, AdSense cookie and data-use specifics, personalized-ad controls, consent-management details, third-party services/embeds, international transfers, and the privacy policy effective date. These require technical/provider verification or an owner-set date before the privacy page can be considered complete.

## Safety

This profile does not create WordPress pages, make network requests, publish content, activate AdSense, install analytics, or change live site settings. Every generated page remains publishable=false. The output is a review packet, not legal advice or a compliance guarantee. WordPress integration and publication require separate implementation, verification, and explicit owner approval.
