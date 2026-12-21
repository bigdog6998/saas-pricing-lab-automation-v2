# SaaS Pricing Lab — owner setup and launch-readiness checklist

This document is a preparation guide. It does not authorize merging, enabling automation, creating WordPress drafts, or publishing public content.

> **Current superseding note — 2026-12-21:** This checklist preserves the earlier PR #73 baseline. The current Gemini ledger records usage but imposes no local request-count or input-character caps. Its older 160/day and 3,200/month statements are historical, not current enforcement. Resolve the owner cap policy before schedule activation; see `SHARED_GEMINI_BUDGET.md` and `OWNER_FINAL_ACTION_PACKET.md`.

## Current safe state

- The core application is integrated on `main`; PR #72 added exact least-privilege WordPress role enforcement. PR #73's Gemini budget, regression-test, documentation, and GitHub Actions maintenance changes are merged into `main`.
- Automation and all website-facing permissions remain disabled by default.
- The current workflow is a safety check with a six-hour cron trigger; scheduled article processing is skipped unless `SIX_HOUR_AUTOMATION_ENABLED=true`.
- WordPress integration is staging-only and draft-only. A separately approved staging end-to-end test created and remotely verified one unpublished draft with a featured image. No production WordPress writes or public publishing have been performed.
- A separate staging copy is available at `https://staging.saaspricinglab.com`; the production site is `https://saaspricinglab.com`.
- The first staging end-to-end draft test has already passed. Any additional staging write test still requires separate approval and must be limited to a specific operation. No production-site write, public publishing, updating, or scheduled content is authorized.
- The curated topic catalog is not live keyword-volume research.
- GitHub progress artifacts are temporary (up to 90 days); they are not a permanent content archive.
- Historical follow-up validation: GitHub Actions run [48169260995](https://github.com/bigdog6998/saas-pricing-lab-automation-v2/actions/runs/48169260995) completed with 362 tests passing. The later, separately approved staging end-to-end draft test verified the dedicated `saas_automation` role and an unpublished draft with a featured image. PR #72 subsequently enforced that exact role in code.
- GitHub Actions provides direct evidence that the main safety workflow connected to Dropbox and completed real small-state restore/upload verification. Run [49134941023](https://github.com/bigdog6998/saas-pricing-lab-automation-v2/actions/runs/49134941023) restored a four-file snapshot and uploaded/downloaded/hash-verified a new four-file snapshot; run [49136173942](https://github.com/bigdog6998/saas-pricing-lab-automation-v2/actions/runs/49136173942) repeated the same four-file restore and upload verification. The recorded files were `progress.json`, `topics.json`, `gemini_usage.json`, and `content/.keep`. This confirms the small empty-state automation backup round trip, not a populated article/research archive or a full website backup. The separate manual synthetic Dropbox verification workflow has not been confirmed as run.

## What the owner will eventually need to provide or approve

Do these only when asked, one step at a time. Never paste passwords, application passwords, API keys, recovery codes, or other secrets into a ChatGPT message or a repository file.

### 1. Confirm website access

- Confirm the WordPress site address is exactly `https://saaspricinglab.com`.
- WordPress administrator access has already been confirmed by the owner.
- A separate staging WordPress copy exists at `https://staging.saaspricinglab.com`. The one-time authenticated staging draft test has already passed; any additional staging request or write requires fresh approval. Never use production for an initial integration write.
- The dedicated staging credentials are already stored as protected GitHub Actions secrets. Never paste credentials into chat; any new credential or permission change requires separate review.

### 2. Prepare protected credentials (later)

If and when approved, add credentials directly to the GitHub repository's Actions secrets—not to source code, README files, issues, or chat messages.

Expected secret names:
- `GEMINI_API_KEY` — Gemini API key.
- `WP_URL` — staging WordPress URL only (`https://staging.saaspricinglab.com`); the automated draft handoff rejects the production host.
- `WP_USER` — WordPress user permitted to create drafts.
- `WP_APP_PASSWORD` — dedicated WordPress application password.

Use only the dedicated `saas_automation` role for any separately approved staging draft operation. The first staging test has already been completed and remotely verified. Any repeat requires fresh approval. Revoke credentials if they are no longer needed.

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

### Current external-backup status

- The GitHub Actions artifact remains the short-term recovery copy (up to 90 days).
- Dropbox credentials are demonstrably available to the main safety workflow: runs 49134941023 and 49136173942 completed Dropbox restore and upload/download/hash verification using the protected Actions secrets.
- These runs prove the small four-file automation-state snapshot round trip. They do not prove recovery of populated article/research checkpoints or the complete WordPress website. The separate manual synthetic verification workflow remains unconfirmed.
- If Dropbox secrets are absent, the workflow continues using the existing GitHub artifact. If only some secrets are present, or a configured Dropbox operation fails, the run stops rather than silently skipping the backup.
- The newest remote snapshot is verified before it replaces the restored GitHub artifact state. A new snapshot is uploaded only after the safe starter succeeds, then downloaded and hash-checked before the workflow saves its GitHub artifact.
- No remote snapshot is ever deleted by this integration. Dropbox storage capacity is checked before upload; if there is not enough room, the run fails and leaves older snapshots untouched.

### Recommended destination: Dropbox Basic (free tier)

Dropbox Basic currently includes 2 GB of free storage. That is enough to begin with compact progress snapshots, but it is a strict capacity limit and may become insufficient as the research/article archive grows. Storage usage must be monitored; the automation must stop and alert rather than silently skip a backup when space is exhausted. [Dropbox plan details](https://www.dropbox.com/basic).

Dropbox supports background access using OAuth 2.0 refresh tokens. The configured integration uses a Dropbox **App folder** (not full Dropbox access) and the minimum file-content read/write scopes needed to upload and restore backups. Refresh tokens and app credentials must be stored only as protected GitHub Actions secrets. [Dropbox OAuth guidance](https://docs.dropboxapi.com/dropbox-api/docs/oauth) · [Dropbox API app setup and scopes](https://docs.dropboxapi.com/dropbox-api/docs/get-started/quick-start).

### Implemented Dropbox workflow behavior

1. Keep the existing 90-day Actions artifact as a short-term recovery copy.
2. Package `progress.json`, `topics.json`, optional `gemini_usage.json`, `data/content/`, and `data/research/` into a compressed ZIP snapshot with a manifest containing safe relative paths, byte sizes, and SHA-256 hashes. The research cache is stored separately from content-addressed checkpoints and must be included to avoid unnecessarily repeating cached source research after recovery.
3. Reject path traversal, duplicate/unexpected files, missing required state, hash mismatches, and snapshots exceeding configured size limits.
4. Before the safe starter runs, restore the newest Dropbox snapshot if credentials are configured and a snapshot exists. The archive is downloaded and verified before a complete state-directory swap. If Dropbox is not yet connected and no Dropbox secrets exist, the GitHub artifact remains the recovery source. Partial credentials or configured Dropbox failures stop the run.
5. After the safe starter succeeds, create a uniquely named snapshot, check Dropbox free capacity, upload it without overwrite, download it again, and compare SHA-256 hashes. Only after this succeeds does the workflow save its GitHub artifact.
6. Do not delete remote backups. If storage fills, the workflow stops and preserves existing snapshots rather than silently pruning them.
7. Keep the Dropbox app key, app secret, and OAuth refresh token only in protected GitHub Actions secrets. Never put credentials in source files, logs, or ChatGPT messages.

The Dropbox integration is implemented and its protected Actions credentials have been exercised successfully by main safety workflow runs 49134941023 and 49136173942. Those runs restored and uploaded/downloaded/hash-verified small four-file automation-state snapshots. The separate manual synthetic verification workflow has not been confirmed as run. No populated article/research archive restore has been demonstrated, and these snapshots are not a full website backup. The ChatGPT Dropbox app connection, if separately enabled, does not authorize GitHub Actions; the workflow uses its own Dropbox API OAuth credentials. No live website or publishing permissions are changed.


### Dropbox backup code preparation status

- Added `src/dropbox_backup.py` with compressed full-snapshot creation, a SHA-256 manifest, strict archive/path/size validation, restore into a new or empty directory, and a minimal Dropbox API client that obtains short-lived access tokens from an OAuth refresh token.
- Added `tests/test_dropbox_backup.py` for archive creation, integrity verification, path-traversal rejection, missing-state rejection, safe restore behavior, and credential validation.
- The backup code is wired into the main safety workflow. Main safety runs 49134941023 and 49136173942 completed real restore plus upload/download/hash verification for the four-file empty-state snapshot.
- A populated-archive restore rehearsal remains outstanding because no saved article checkpoints or research-cache files were present in those real snapshots; this is not a full website backup.
- No automatic remote-backup deletion is implemented. Old remote snapshots must not be removed until a newer snapshot has been uploaded, downloaded, and verified.
- The Dropbox authorization-code flow with offline access has been completed. The resulting refresh token, app key, and app secret are stored only as protected GitHub Actions secrets. Never paste app secrets, access tokens, or refresh tokens into chat or commit them to the repository.

## Required checks before any activation

- [x] Dropbox archive, integrity, listing, capacity, and mocked API tests passed in GitHub Actions run [47905335464](https://github.com/bigdog6998/saas-pricing-lab-automation-v2/actions/runs/47905335464) (**348 tests passed** at that commit).
- [x] Dropbox workflow orchestration, mocked restore/upload verification, and updated workflow integration tests passed in GitHub Actions run [47909209302](https://github.com/bigdog6998/saas-pricing-lab-automation-v2/actions/runs/47909209302) for commit `8fcfee5042af78955627f89f55589a07f810d58c` (**355 tests passed**). The PR workflow correctly skipped live Dropbox operations because it is a pull-request check.
- [x] Main safety workflow successfully restored and uploaded/downloaded/hash-verified a real four-file empty-state Dropbox snapshot (runs 49134941023 and 49136173942).
- [ ] Separately run the manual synthetic Dropbox verification workflow; no successful run of that distinct workflow is currently confirmed.
- [ ] A populated automation archive snapshot and restore drill is completed and independently checked; the successful real baseline contained only four small state paths and no article/research content.
- [x] Synthetic verification ZIPs are excluded from normal project-backup discovery; a dedicated regression test passed in GitHub Actions run [48030355703](https://github.com/bigdog6998/saas-pricing-lab-automation-v2/actions/runs/48030355703).
- [ ] An independently retained durable backup and a tested long-term restore procedure exist; Dropbox Basic's 2 GB app-folder backup is a limited recovery copy, not a complete website backup.
- [x] Offline failure recovery, retry, checkpoint-resume, and duplicate-protection tests pass. A live rollback rehearsal is still outstanding and requires separate approval.
- [ ] Search Console integration is read-only and validated against real account data.
- [ ] Gemini credentials are stored as protected secrets and a small research test is reviewed.
- [x] The one-time staging end-to-end test created and remotely verified one unpublished draft with a featured image. Any additional staging write requires separate fresh approval.
- [ ] Site policy pages and consent requirements are reviewed against actual site practices.
- [ ] You review and explicitly approve the proposed operating schedule and limits.
- [ ] You explicitly approve any merge or activation as a separate decision.

## Next owner action when the project is ready

The staging environment and dedicated `saas_automation` account are already configured, and the one-time draft/featured-image test has passed. PR #73 is merged; the post-merge automated-test and safety workflows both passed. No further merge decision is pending for that change. The Dropbox and WordPress credentials are already configured as protected GitHub Actions secrets; do not send credentials in chat.


### One-time Dropbox OAuth setup workflow (draft branch)

- Added `.github/workflows/dropbox-oauth-setup.yml` to exchange the Dropbox authorization code for an offline refresh token and store that refresh token directly as the protected `DROPBOX_REFRESH_TOKEN` repository secret.
- The workflow uses GitHub's repository-secret public key and LibSodium encryption. It does not print the Dropbox refresh token or authorization code.
- To authorize the workflow to create the secret, the owner will need a short-lived GitHub fine-grained personal access token limited to this one repository, with **Secrets: Read and write** permission. It is supplied only as the temporary Actions secret `GH_SECRETS_WRITE_TOKEN`; the workflow is designed to delete that secret and `DROPBOX_AUTH_CODE_TEMP` after the attempt.
- The OAuth setup workflow is now present on the default `main` branch and has been used successfully. The Dropbox Actions credentials are configured as protected repository secrets.
- No additional authorization code, temporary GitHub token, or OAuth setup run is needed for the current connection. The separate manual verification workflow subsequently completed with a green success result.


## Current project status — December 13, 2026

- PR #72 is merged and its exact-role WordPress security checks passed.
- PR #73 is merged into `main` (merge commit `aabef2b4db84eefb8cfaac7596d77b8d14470439`). Its reviewed head passed 707 automated tests, the safety check, 246 quality-gate tests, and 27 retry/recovery tests. Post-merge Automated tests (run 49112975715) and Safety check (run 49112975660) both passed.
- Gemini request-count defaults remain exactly 160 attempts per UTC day and 3,200 per UTC month. Validated configuration maxima remain 500/day and 5,000/month. No live Gemini API request was made during these code checks.
- The verified staging draft test is historical approval for that one test only. No repeat staging write is authorized by this status note.
- Public publishing, auto-updates, outreach, and six-hour article processing remain disabled. The cron trigger is configured, but the scheduled job skips unless `SIX_HOUR_AUTOMATION_ENABLED=true`.
- Dropbox backup code and isolated restore tests exist. A synthetic Dropbox verification was successful, but a full populated project snapshot and a complete website/database/media backup are not yet verified.
