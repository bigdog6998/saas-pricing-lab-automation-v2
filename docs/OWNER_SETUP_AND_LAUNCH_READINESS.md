# SaaS Pricing Lab — owner setup and launch-readiness checklist

This document is a preparation guide. It does not authorize merging, enabling automation, creating WordPress drafts, or publishing public content.

## Current safe state

- Work is being prepared on the draft pull request branch, not the live `main` branch.
- Automation and all website-facing permissions remain disabled by default.
- The current workflow is a safety check; it has no six-hour publishing schedule.
- WordPress integration is draft-only and has only been tested with simulated responses.
- The curated topic catalog is not live keyword-volume research.
- GitHub progress artifacts are temporary (up to 90 days); they are not a permanent content archive.
- Latest verified branch commit before this documentation update: `c3d0b6af81e6755fccbecf6b77e7615529bcd8b1`; its GitHub Actions check completed successfully with 332 tests passing in 3.31 seconds. The safe starter reported healthy diagnostics and confirmed that no website actions were performed.

## What the owner will eventually need to provide or approve

Do these only when asked, one step at a time. Never paste passwords, application passwords, API keys, recovery codes, or other secrets into a ChatGPT message or a repository file.

### 1. Confirm website access

- Confirm the WordPress site address is exactly `https://saaspricinglab.com`.
- Confirm you can sign in to the WordPress administrator account.
- Confirm whether a separate staging/test WordPress site is available. A staging site is preferred for the first real connection test.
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
- [ ] WordPress staging draft is created and remotely verified; no public publishing occurs.
- [ ] Site policy pages and consent requirements are reviewed against actual site practices.
- [ ] You review and explicitly approve the proposed operating schedule and limits.
- [ ] You explicitly approve any merge or activation as a separate decision.

## First owner action when the project is ready

The first step will be a simple access check: confirm that you can sign in to WordPress. No passwords or API keys need to be sent to ChatGPT. Further steps will be given individually, with the exact GitHub or WordPress screen labels.
