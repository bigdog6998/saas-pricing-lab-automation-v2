# SaaS Pricing Lab — final owner action packet

Status: preparation checklist only. Last repository verification: 2026-12-27. Completing an item does not automatically authorize the next item. Keep all live website actions disabled until the separate final launch decision.

This packet consolidates owner-only decisions and external account checks so they can be completed together near the end of the project. No passwords, application passwords, OAuth tokens, recovery codes, or API keys should be sent in chat or committed to the repository.

## 1. Repository review and merge decisions

- [x] PR #106 was merged on 2026-12-14.
- [x] PR #134 merged adaptive, topic-wide source discovery and independent-publisher safeguards.
- [x] PR #135 merged unverified publisher-date signal assessment for pricing freshness review.
- [x] PR #136 merged the six-hour runner workflow with explicit, disabled-by-default activation controls.
- [x] PR #137 refreshed the current project status and owner activation documentation.
- [x] PR #138 hardened deterministic publisher-role classification, vendor identity separation, cache/checkpoint validation, and independent-source counting.
- [x] PR #138 pre-merge Automated tests, Safety check, Adaptive research tests, and Combined article pipeline validation passed (959 automated tests). Post-merge main Automated tests and Safety check passed.
- [x] PR #139 refreshed the current status and activation documentation; all required checks passed and it was merged.
- [x] PR #70 was closed as superseded: the exact dedicated `saas_automation` role is already enforced in `main`.
- [x] PR #103 was closed as superseded: the current read-only audit preserves partial technical results and fails safely when the public inventory is unavailable.
- [x] PR #128 (read-only slug conflicts across registered WordPress content types) was merged on 2026-12-16; the diagnostic remains read-only and checks other registered content types. Dependabot PRs remain separate dependency-review items.
- [x] PR #380 merged the targeted repair-handoff correction and Google grounding publisher-URL recovery on 2026-12-27. Exact sentence matches are remapped only when unique; ambiguous or unsupported matches remain rejected. Grounding URLs are accepted only as direct HTTPS publisher URLs matching publisher-domain metadata, then continue through normal source validation. Offline validation passed: 1,707 tests passed, 3 skipped; automated tests, combined pipeline validation, safety checks, and post-merge checks passed. This does not prove live Gemini behavior.
- [x] PR #381 merged the owner-action documentation update on 2026-12-27 (`794f4ef90d2427344112be8dfee94066d5aada9a`). Post-merge automated tests, safety check, and manual source-review package all passed; production-connection verification was skipped as intended. No live Gemini rehearsal or website action was performed.
- [ ] If a future run is marked failed without accessible step logs, open the repository's **Actions** tab, select the failed run, then open its failed job to inspect the first red step. A screenshot of the failure summary/step name (with secrets hidden) is enough; never paste credentials or raw environment values into chat.

## 2. Full website backup and recovery — DirectAdmin / SpeedyConnect

This is distinct from the Dropbox automation-state backup.

- [ ] Confirm the DirectAdmin backup features available on the SpeedyConnect hosting plan.
- [ ] Create a complete account/site backup that includes WordPress files, uploads/media, themes, plugins, configuration, and the database.
- [ ] Download or copy the backup to storage separate from the hosting account.
- [ ] Verify the backup file's size and integrity (for example, SHA-256).
- [ ] Ask SpeedyConnect how to restore into an isolated staging/test account or obtain a provider-supported restore rehearsal.
- [ ] Only after a separate explicit approval, perform an isolated restore rehearsal and verify the front end, WordPress admin, media, pages, permalinks, and database-backed functionality.

Never test a restore against the production account. A DirectAdmin restore can overwrite live files or database contents.

## 3. Dropbox automation-state backup

- [x] Protected Dropbox Actions credentials were successfully exercised by main safety runs [49134941023](https://github.com/bigdog6998/saas-pricing-lab-automation-v2/actions/runs/49134941023) and [49136173942](https://github.com/bigdog6998/saas-pricing-lab-automation-v2/actions/runs/49136173942). Re-check only if those secrets have since been rotated or removed; never disclose them in chat.
- [ ] Separately approve a manual synthetic Dropbox verification run against the updated workflow revision if the additional test is still wanted. It tests only a synthetic archive upload/download/hash-check/isolated restore, not a populated production backup; the main safety workflow has already verified the small four-file real baseline. The workflow is manual-only and requires `confirm_synthetic_backup_upload=true` on `main`.
- [ ] Once actual article/research checkpoints exist, separately approve a populated automation-state restore drill. The current non-destructive drill downloads the newest snapshot, verifies its manifest and every file hash, and restores only into a temporary directory; it requires `confirm_restore_drill=true` on `main` and does not modify the live project state or delete remote backups.
- [ ] Confirm remote backup capacity and retention. Do not delete old snapshots as part of this checklist; any cleanup needs a separate recovery policy and approval.

Dropbox automation snapshots do not include the WordPress database, media library, or complete website configuration.

## 4. Live WordPress SEO and content decisions

Read-only inspection first; no changes until each decision is approved.

- [ ] Identify the active WordPress theme and SEO plugin so canonical tags are not duplicated.
- [ ] Decide whether the homepage, category archives, and author archive should be indexable and canonicalized.
- [ ] Decide whether the Hello World post, Sample Page, Uncategorized archive, and author archive should be retained, replaced, removed, or noindexed.
- [ ] Confirm that the live sitemap contains only canonical public production URLs.
- [ ] Confirm Search Console ownership and provide read-only performance data (queries, impressions, clicks, CTR, average position) through an approved method.
- [ ] Review the actual public inventory and internal/outbound links after any approved site changes.

Do not manually add canonical tags or change index/noindex settings until the active theme/plugin ownership is known.

## 5. Privacy, legal pages, and AdSense

The seven policy drafts remain offline and non-publishable until actual site practices are confirmed.

- [ ] Confirm whether AdSense is approved and active for this site.
- [ ] Verify actual analytics, cookies/local storage, advertising technology, third-party services, forms/comments, and hosting/security integrations.
- [ ] Confirm the consent-management platform and geographic consent behavior required for the actual audience.
- [ ] Supply the governing jurisdiction and accurate privacy facts: data collected, purposes, retention, rights/request handling, international transfers, and effective date.
- [ ] Confirm whether the site is directed to children or collects children's personal information.
- [ ] Confirm contact response expectations.
- [ ] Review About, Privacy, Terms, Disclaimer, Contact, Editorial, and Corrections drafts against the verified facts before approving any page for publication.

Do not invent an owner's legal identity, address, jurisdiction, privacy practice, analytics status, or AdSense approval.

## 6. Final launch authorization — separate decision

Only after the preceding gates are complete:

- [ ] Review the exact operating cadence. The six-hour cron is configured but skipped by default. Only set `SIX_HOUR_AUTOMATION_ENABLED=true` after all launch gates are complete. It is one run every six hours (UTC), not a promise that an article will be produced every run.
- [ ] Pass a controlled live Gemini research/writing rehearsal before staging validation. The first owner-approved isolated run, [#112](https://github.com/bigdog6998/saas-pricing-lab-automation-v2/actions/runs/52065133714), completed research and drafting but failed the final evidence/fact-check gates; do not mark this gate complete. Any further paid live rehearsal requires separate owner approval.
- [ ] Confirm alert destinations, stop conditions, retry behavior, and backup failure behavior.
- [x] Set the local Gemini usage caps for four article runs/day plus 25% headroom: 100 request attempts/day, 3,100/month, 2,500,000 input characters/request, 8,000,000/day, and 248,000,000/month. Each retry/fallback attempt counts. Limits fail closed before network I/O. These are engineering estimates, not dollar or provider-token quotas; actual Google billing and provider quotas must still be monitored.
- [ ] Confirm the exact approved action scope: research only, staging drafts, production publishing, old-content updates, IndexNow, and outreach are separate permissions.
- [ ] Give a distinct final approval before setting the schedule activation variable, enabling staging drafts, or enabling production publishing. Production publishing additionally requires a manual `workflow_dispatch` on `main` with both `confirm_automation_run=true` and `confirm_production_publish=true` in the same run, both `ALLOW_AUTOPUBLISH` and `ALLOW_PRODUCTION_PUBLISHING` repository variables set to `true`, and protected production credentials. Scheduled runs cannot publish publicly. Production content updates remain unimplemented and disabled.

## Current non-negotiable defaults

- Production publishing: implemented but disabled by default; it requires a manual `workflow_dispatch` on `main`, both per-run confirmations (`confirm_automation_run` and `confirm_production_publish`), both repository variables (`ALLOW_AUTOPUBLISH` and `ALLOW_PRODUCTION_PUBLISHING`) explicitly set to `true`, and protected production credentials. Scheduled runs cannot publish publicly.
- Automatic production content updates: not implemented and disabled.
- WordPress draft handoff: staging-only, explicitly gated, and disabled by default.
- Auto-updates and outreach: disabled/not implemented.
- Six-hour cron: configured; scheduled processing is skipped unless `SIX_HOUR_AUTOMATION_ENABLED=true`. No activation was performed by PR #299 or this documentation update.
- IndexNow: disabled by default.
- Gemini usage ledger: enforces 100 attempts/day and 3,100/month, plus 2.5M input characters/request, 8M/day, and 248M/month. These are estimates for four runs/day plus 25% headroom, not provider-billed token or dollar limits. Monitor actual Google quotas and billing separately.
