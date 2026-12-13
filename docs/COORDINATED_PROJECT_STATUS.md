# SaaS Pricing Lab — coordinated project status

Last reviewed: 2026-12-13

This document is the single coordination index for the site's automation, backup, publishing, SEO, policy, and launch-readiness work. It records verified implementation separately from owner/site actions that remain outstanding.

## Current repository baseline

- PR #72: exact least-privilege WordPress role enforcement merged.
- PR #73: shared Gemini request budget, reliability tests, and documentation corrections merged.
- PR #74: post-merge launch-readiness records merged.
- PR #75: opt-in IndexNow discovery foundation merged as commit `9efb6713aebd28d7c2cdfe0595ebc4615efd4c8f`.
- PR #76: coordinated project status and launch gates merged as commit `c8333cf7ac8f8454a1ff3c6522ce3f83cd2a2caf`.
- PR #77: offline sitemap and robots validators merged as commit `4f4844d39db148707a430fe673a76a2af5538529`.
- PR #75 automated tests passed (Actions run 49114542229).
- PR #75 safety check passed (Actions run 49114542147). Its restore, safe-starter, Dropbox snapshot verification, and state-save steps all completed successfully.
- The safety workflow reports safe/no-publication behavior. These CI results do not prove a full WordPress backup or a production restore.

## Non-negotiable safe defaults

The following remain disabled until the relevant readiness gates are passed and launch activation is separately approved:

- Article automation and public auto-publishing.
- WordPress auto-updates.
- Outreach.
- Six-hour scheduled publishing.
- IndexNow network notifications.

The existing WordPress integration remains staging-only and draft-only. The one previously approved staging end-to-end write test is complete; do not repeat staging writes without fresh, specific approval. Do not write to production, publish content, or perform a restore as part of routine preparation.

Gemini request-attempt defaults remain exactly 160 per UTC day and 3,200 per UTC month. Validated configuration maxima remain 500/day and 5,000/month. Do not alter these limits without explicit owner instruction. No live Gemini research request is implied by passing offline tests.

## Workstreams and acceptance gates

### 1. Reliability and application safety

- [x] Shared Gemini budget defaults and documentation aligned.
- [x] Bounded retry behavior and fail-closed handling covered by offline tests.
- [x] Progress/topic checkpoints, duplicate protection, and quality gates covered by offline tests.
- [x] Post-merge safety and automated test workflows passed after PR #75.
- [x] PR #76 documentation-only checks passed; post-merge main workflows passed.
- [x] PR #77 automated suite passed: 740 tests; safety workflow and both focused quality/recovery validations passed.
- [ ] Continue reviewing integration boundaries so no draft, staging, or unpublished URL can enter production discovery or publishing paths.

### 2. Automation backups and recovery

- [x] GitHub Actions progress artifact retained as short-term recovery.
- [x] Dropbox snapshot code packages progress, topic state, optional Gemini ledger, and the automation content directory with a manifest and SHA-256 verification.
- [x] Dropbox upload path downloads and verifies the uploaded snapshot before reporting success.
- [x] Restore logic verifies the archive before replacing the automation state directory.
- [x] Current main-branch safety workflow completed Dropbox restore and snapshot verification steps successfully.
- [ ] Complete and record a populated real automation-state archive restore drill, independently checking representative content files and state records.
- [ ] Confirm durable off-site retention and a tested recovery procedure that does not depend only on the GitHub artifact retention window.

Dropbox automation snapshots are not full WordPress backups. No remote snapshot should be deleted merely to free space; any future retention cleanup requires a separate, verified policy and recovery copy.

### 3. Full WordPress website backup and restore

- [ ] Confirm the DirectAdmin backup options available on the SpeedyConnect hosting plan.
- [ ] Create a full account/site backup covering WordPress files, uploads/media, themes, plugins, configuration, and database.
- [ ] Copy the backup to a separate storage destination and verify its integrity and size.
- [ ] Establish a provider-supported isolated restore route or another safe test environment.
- [ ] Complete a separately approved restore rehearsal and verify front end, admin, media, pages, permalinks, and database-backed functionality.

A DirectAdmin restore can overwrite live files or database contents. Do not click Restore as a test or perform a production restore during preparation.

### 4. WordPress publishing readiness

- [x] Dedicated `saas_automation` role is checked exactly; mixed administrator roles are rejected.
- [x] Historical one-time staging draft and featured-image test passed.
- [ ] Review draft metadata, canonical URL behavior, featured images, categories/tags, and failure handling from code and offline tests.
- [ ] Reconfirm staging configuration only when a specific new staging action is approved.
- [ ] Keep production publishing disabled until backup/recovery and owner launch gates are satisfied.

### 5. SEO and indexing

- [x] IndexNow validation foundation merged. It is disabled by default, is not called by the starter, and cannot publish content.
- [x] Offline `robots.txt` and XML sitemap validators merged; tests reject staging/noncanonical URLs, duplicates, unsafe paths, DTD/entity declarations, and a global crawl block.
- [ ] Apply the validators to an approved read-only copy of the live site's robots and sitemap files; live site fetches via the current web route were inaccessible, so the live configuration remains unverified.
- [x] IndexNow rejects noncanonical hosts, unsafe key locations, and invalid URL inputs; notifications require explicit enablement.
- [ ] Audit the live production sitemap, robots directives, canonical tags, redirects, response codes, and internal links.
- [ ] Confirm Google Search Console ownership and read-only reporting access.
- [ ] Confirm that only canonical, public, indexable production URLs appear in the sitemap.
- [ ] Generate and install an IndexNow key file only after the site's root-file change is separately approved.
- [ ] Integrate IndexNow only after a production URL is independently confirmed public and the production publication path is approved.

IndexNow and sitemap submission are discovery signals, not guarantees of crawling, indexing, ranking, or speed. Do not submit staging URLs, drafts, previews, or unchanged URLs repeatedly. Do not use Google's Indexing API for ordinary SaaS pricing articles.

### 6. Editorial quality and topic strategy

- [x] Topic registry and duplicate-topic controls exist.
- [x] Official-source retrieval guardrails and research caching exist.
- [x] Article quality gates reject weak or structurally incomplete content in offline tests.
- [ ] Review the topic catalog for intent overlap, obsolete pricing pages, and opportunities for genuinely useful original coverage.
- [ ] Validate each article's official sources and current pricing facts before any publication.
- [ ] Add a safe old-content review/update workflow that preserves URLs and requires quality evidence; automatic production updates remain disabled.

Do not publish filler merely to meet a schedule. No affiliate marketing is part of the business model; AdSense is the sole planned revenue source.

### 7. Legal, privacy, and AdSense readiness

- [x] Offline legal-page planner and read-only page audit exist.
- [ ] Confirm actual analytics, cookies, advertising technology, forms/comments, retention, and consent behavior on the live site.
- [ ] Confirm AdSense account/site approval status and required consent management for the site's actual audience.
- [ ] Resolve owner-input placeholders for About, Privacy, Terms, Disclaimer, Contact, Editorial Policy, and Corrections Policy.
- [ ] Review all policy drafts against actual practices before any site publication.

Do not invent the owner's legal identity, business entity, jurisdiction, mailing address, privacy practices, or AdSense approval status. Policy drafts are not legal advice or a compliance determination.

### 8. Launch and schedule

- [ ] Complete the full website backup and recovery gates.
- [ ] Complete SEO/sitemap/Search Console and policy/AdSense checks.
- [ ] Confirm the exact six-hour schedule, operating window, alerts, Gemini limits, and stop conditions with the owner.
- [ ] Perform a final permissions and secrets review.
- [ ] Obtain a distinct final launch decision before enabling production publishing, auto-updates, outreach, IndexNow, or scheduled runs.

## Owner actions that cannot be inferred from repository checks

When the project reaches the appropriate stage, the owner may need to confirm DirectAdmin backup capability, Search Console property access, AdSense status, live privacy/cookie practices, and any missing legal-page facts. Never request secrets in chat; credentials belong only in protected service secrets.

## Reporting rule

For each workstream, report what was actually changed, the exact automated checks that passed, what remains unverified, and whether any external/live action occurred. A green GitHub workflow is evidence for that workflow only; it is not proof of live-site SEO, AdSense approval, full website backup, or production recovery.
