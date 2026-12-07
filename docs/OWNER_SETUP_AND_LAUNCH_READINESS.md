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

### Recommended destination: Dropbox Basic (free tier)

Dropbox Basic currently includes 2 GB of free storage. That is enough to begin with compact progress snapshots, but it is a strict capacity limit and may become insufficient as the research/article archive grows. Storage usage must be monitored; the automation must stop and alert rather than silently skip a backup when space is exhausted. [Dropbox plan details](https://www.dropbox.com/basic).

Dropbox supports background access using OAuth 2.0 refresh tokens. The planned integration should use a Dropbox **App folder** (not full Dropbox access) and only the minimum file-content read/write scopes needed to upload and restore backups. Refresh tokens and app credentials must be stored only as protected GitHub Actions secrets. [Dropbox OAuth guidance](https://docs.dropboxapi.com/dropbox-api/docs/oauth) · [Dropbox API app setup and scopes](https://docs.dropboxapi.com/dropbox-api/docs/get-started/quick-start).

### Implementation plan (not connected yet)

1. Keep the current 90-day Actions artifact as the short-term recovery copy.
2. Add Dropbox backup/restore code for `progress.json`, `topics.json`, and `data/content/`, packaged as one dated snapshot per successful run.
3. Verify every snapshot with a manifest containing safe relative paths, byte sizes, and SHA-256 hashes. Reject path traversal, unexpected files, missing files, hash mismatches, and incomplete snapshots during restore.
4. Retain multiple dated snapshots within the free storage limit; remove older snapshots only after a newer upload has been verified. If cleanup or upload fails, fail the workflow and preserve the existing known-good backup.
5. Restore the newest verified Dropbox snapshot before falling back to the existing GitHub artifact. Never initialize an empty history merely because Dropbox is unavailable or credentials are missing.
6. Run a restore drill into a temporary directory, run project diagnostics against the restored copy, and compare the manifest before considering the backup usable.
7. Keep Dropbox app credentials and the OAuth refresh token in protected GitHub Actions secrets. Do not put credentials in the repository, logs, or ChatGPT messages.
8. Do not add or activate external-storage credentials until the owner has a Dropbox account, authorizes the narrowly scoped app, and explicitly approves adding the resulting secrets to GitHub Actions.

The Dropbox integration has **not** been coded, connected, or tested yet. The ChatGPT Dropbox app connection, if separately enabled, would not itself authorize GitHub Actions to upload backups; GitHub Actions needs its own Dropbox API authorization. No existing website or repository publishing permissions are changed by this plan.


### Dropbox backup code preparation status

- Added `src/dropbox_backup.py` with compressed full-snapshot creation, a SHA-256 manifest, strict archive/path/size validation, restore into a new or empty directory, and a minimal Dropbox API client that obtains short-lived access tokens from an OAuth refresh token.
- Added `tests/test_dropbox_backup.py` for archive creation, integrity verification, path-traversal rejection, missing-state rejection, safe restore behavior, and credential validation.
- The backup code is **not yet wired into the Actions workflow**, and no Dropbox API request has been made. It cannot upload, restore, or delete anything yet.
- The next engineering steps are to run the new tests, add mocked OAuth/upload/download tests, implement remote snapshot discovery and capacity reporting, and then integrate fail-closed restore-before-run and upload-after-success behavior.
- No automatic remote-backup deletion is implemented. Old remote snapshots must not be removed until a newer snapshot has been uploaded, downloaded, and verified.
- The OAuth refresh token must be obtained through the Dropbox authorization-code flow with offline access. The console's one-click generated access token is not a substitute for a durable refresh token. Never paste app secrets, access tokens, or refresh tokens into chat or commit them to the repository.
- The Dropbox app key is an identifier, not a password. The app secret and refresh token remain private and will eventually be stored as protected GitHub Actions secrets after the owner explicitly approves the connection.

## Required checks before any activation

- [x] Dropbox backup module and mocked API/listing/restore tests passed in GitHub Actions run [47907541085](https://github.com/bigdog6998/saas-pricing-lab-automation-v2/actions/runs/47907541085) for commit `30e2599cf974750aa15b853cfe97d7bf10e69671` (**348 tests passed**). This does not yet validate a real Dropbox connection or workflow integration. Earlier project checks remain documented below.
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
