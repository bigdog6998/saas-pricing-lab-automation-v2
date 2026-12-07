# SaaS Pricing Lab — owner setup and launch-readiness checklist

This document is a preparation guide. It does not authorize merging, enabling automation, creating WordPress drafts, or publishing public content.

## Current safe state

- Work is being prepared on the draft pull request branch, not the live `main` branch.
- Automation and all website-facing permissions remain disabled by default.
- The current workflow is a safety check; it has no six-hour publishing schedule.
- WordPress integration is draft-only and has only been tested with simulated responses; no connection to the live site has been attempted.
- The owner confirmed there is only one WordPress site (the live site) and can sign in to its dashboard. Therefore, no staging environment is available at present.
- Because there is no staging site, the first real WordPress test—if separately approved—must be narrowly limited to one unpublished draft on the live site, followed by remote verification and a manual stop. It must not edit existing pages, publish, update, or schedule content.
- The curated topic catalog is not live keyword-volume research.
- GitHub progress artifacts are temporary (up to 90 days); they are not a permanent content archive.
- Latest verified branch commit: `be7e62e10d4a2c4ad471e7540f76f5c35586a64f`; its GitHub Actions check completed successfully with 332 tests passing in 1.32 seconds. Diagnostics were healthy; automation, auto-publishing, auto-updating, outreach, and WordPress draft creation were all disabled. No website actions were performed.

## What the owner will eventually need to provide or approve

Do these only when asked, one step at a time. Never paste passwords, application passwords, API keys, recovery codes, or other secrets into a ChatGPT message or a repository file.

### 1. Confirm website access

- Confirm the WordPress site address is exactly `https://saaspricinglab.com`.
- WordPress administrator access has already been confirmed by the owner.
- The owner confirmed there is only one live WordPress site and no separate staging site. Before any authenticated connection, check whether the hosting provider can create a staging copy. If that is not available, require separate explicit approval for a single draft-only test on the live site.
- Do not create or share an application password until the code review and test plan are approved.

### 2. Prepare protected credentials (later)

If and when approved, add credentials directly to the GitHub repository's Actions secrets—not to source code, README files, issues, or chat messages.

Expected secret names:
- `GEMINI_API_KEY` — Gemini API key.
- `WP_URL` — approved WordPress site or staging URL.
- `WP_USER` — WordPress user permitted to create drafts.
- `WP_APP_PASSWORD` — dedicated WordPress application password.

Use a dedicated least-privilege WordPress account if practical. The first live test must create a draft only, verify it remotely, and then stop for your review. Revoke the application password if it is no longer needed.

### 3. Search Console connection (later)

- Confirm that you can access Google Search Console for `saaspricinglab.com`.
- Confirm the site property is verified and has data.
- Choose an approved, secure way to provide read-only performance data to the automation.
- Start with read-only queries, impressions, clicks, CTR, and average position. Do not grant write access.
- Never treat missing data as zero demand or invent keyword-volume/difficulty values.

### 4. AdSense readiness (later)

- Confirm whether the site has an AdSense account and whether the site is approved.
- Review the site's policy compliance, privacy disclosures, consent requirements where applicable, navigation, and original content quality.
- Do not place ad code or make revenue claims until account and site status are confirmed.

### 5. Site identity and policy details (later)

The site-specific policy pages must use accurate owner-provided details. Be ready to confirm:
- Public contact email address for the website.
- Legal business/owner name, if one should be published.
- Business mailing address only if legally required and you choose to publish it.
- Countries/regions the site targets and whether it uses analytics, advertising cookies, or other tracking.
- Who reviews editorial corrections and how readers can request them.

Do not invent an owner's identity, address, contact details, legal status, or privacy practices.

## Required checks before any activation

- [ ] Latest branch tests pass for the exact current commit (the `c3d0b6a` commit passed; any later code or documentation commit must receive its own successful run).
- [ ] Independent durable backup and a tested restore procedure exist.
- [ ] Failure recovery, duplicate prevention, and rollback are tested.
- [ ] Search Console integration is read-only and validated against real account data.
- [ ] Gemini credentials are stored as protected secrets and a small research test is reviewed.
- [ ] Preferably, a WordPress staging draft is created and remotely verified; no public publishing occurs. If staging is unavailable, obtain separate explicit approval for one unpublished draft on the live site, verify it remotely, and stop for owner review.
- [ ] Site policy pages and consent requirements are reviewed against actual site practices.
- [ ] You review and explicitly approve the proposed operating schedule and limits.
- [ ] You explicitly approve any merge or activation as a separate decision.

## Next owner action when the project is ready

WordPress dashboard access is already confirmed. The next owner step will be to check whether the hosting provider can create a staging copy of the live site. If staging is unavailable, no live-site draft test will occur without separate explicit approval. No passwords or API keys need to be sent to ChatGPT. Further steps will be given individually, with the exact hosting, GitHub, or WordPress screen labels.
