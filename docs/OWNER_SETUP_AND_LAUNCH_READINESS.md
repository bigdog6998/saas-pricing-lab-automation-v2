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
- Latest verified branch commit: `5b7cc52c095813b09ef443a20062a6ed254b5035`; GitHub Actions run [47801839422](https://github.com/bigdog6998/saas-pricing-lab-automation-v2/actions/runs/47801839422) completed successfully. The test step, safe starter, and run summary all succeeded. Because this was a pull-request check, progress restore and save steps were correctly skipped. No website actions were performed.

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

## Backup and recovery plan

### What is already protected

- Progress JSON and large research/article records are saved separately; the large records use content-addressed filenames and SHA-256 verification.
- Writes use temporary files and atomic replacement so an interrupted write is less likely to leave a partially written state file.
- Read-only diagnostics verify that referenced content files exist and match their hashes, without printing article bodies or secrets.
- The Actions workflow stores progress, topic registry, and content files together in a `progress-state` artifact with a maximum 90-day retention period.
- If a prior successful run exists but its artifact is missing or incomplete, the workflow stops rather than silently creating an empty history. A genuinely new history requires an explicit manual initialization.

### What is not yet protected

- A workflow artifact is temporary and is not an independent, permanent backup. If it expires or is deleted, the fail-closed check prevents unsafe continuation but cannot recreate the missing articles or history.
- No external archive, independent backup destination, or tested disaster-recovery restore currently exists.

### Recommended next implementation (requires owner approval before permissions or credentials change)

1. Keep the current 90-day Actions artifact as the short-term recovery copy.
2. Add a separate private, durable archive destination for `progress.json`, `topics.json`, and `data/content/`. The destination must be independent of the Actions artifact lifecycle and must preserve the complete set from one successful run as a single versioned snapshot.
3. Verify each snapshot with a manifest containing file paths, byte sizes, and SHA-256 hashes. Reject path traversal, unexpected files, missing files, hash mismatches, and incomplete snapshots during restore.
4. Retain multiple dated snapshots so a damaged or mistaken newer state can be rolled back to a prior known-good version.
5. Run a restore drill into a temporary directory, run the project's diagnostics against the restored copy, and compare the manifest before considering the backup usable.
6. Keep archive credentials in protected GitHub Actions secrets. Do not put credentials in the repository, logs, or ChatGPT messages.
7. Do not grant `contents: write`, create a backup branch, connect external storage, or add new credentials until the owner approves the chosen destination and the exact permission scope.

A private object-storage archive with versioning and restricted write credentials is the preferred design. A dedicated private Git branch is a possible simpler alternative, but it requires broader repository write permission and should not be enabled by default. Neither option has been connected or tested yet.

## Required checks before any activation

- [ ] Latest branch tests pass for the exact current commit (run [47801839422](https://github.com/bigdog6998/saas-pricing-lab-automation-v2/actions/runs/47801839422) passed for `5b7cc52`; each later commit needs its own successful run).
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
