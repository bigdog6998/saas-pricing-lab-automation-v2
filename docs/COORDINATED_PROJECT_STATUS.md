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
- PR #78: SEO validation status refresh merged as commit `be036c68e17ffb9a87de605c3866e38a0c32add2`.
- PR #79: verified Dropbox archive size/file-count reporting merged as commit `0153cb0803d7325a093510d336ea70f801431b58`.
- PR #81: official DirectAdmin backup/restore references added to the full-site runbook.
- PR #84: sitemap-index `lastmod` validation merged as commit `13ddab85ad19409c1ac38fb54584d107525e0886`.
- PR #85: verified Dropbox snapshot file-path reporting merged as commit `36d04b19e2ad588d5b4484d747bed18ab0e381ba`.
- PR #86: AdSense-only privacy and launch readiness checklist merged as commit `81691b82518f30435ee40c57e33b1e3066a0b91a`.
- PR #87: refreshed coordinated status/evidence record merged as commit `8eb57ca15641f0c9709bc99c377828d66e871b19`.
- PR #89: article writer prompt now explicitly enforces the AdSense-only/no-affiliate policy.
- PR #90: WordPress draft renderer now deterministically blocks common affiliate/referral/tracking URLs before draft handoff; merged as commit `f0aadf4e74b9ac65c70cf58fbef317afadf4a03e`.
- PR #91: AdSense-only link guardrail completion recorded in the coordinated status document; merged as commit `926135923ac03c9ebe646b144287909d52074154`.
- PR #92: initial 19-topic editorial cluster and cannibalization review merged as commit `81f6f6a52fada88987e49fe43b155456ea265dea`.
- PR #93: offline page-level canonical and noindex audit merged as commit `6a872fbbb1c9a9e3d2685b5bc046d9b21039db24`.
- PR #94: Dropbox snapshots now include the separate reusable `data/research/` cache and restore-drill reporting includes checkpoint/cache file counts; merged as commit `22149dfa7bb658eb484fea57c686f5a9ee350d35`.
- PR #95: refreshed this coordinated status document with PR #94's verified backup coverage and the actual four-file Dropbox baseline; merged as commit `b0c222203d4eedb410635ee7785d6cb8fb5d057d`.
- PR #97: source freshness review now detects added/removed source pages and the writer/reviewer accept the full ten-source inventory; merged as commit `c8d802ea84459ff23bef4b81d3a450f406fa00ad`.
- PR #98: manual read-only production inventory audit merged as commit `ce7506036cdf3635c0356391a46a70f8817b608a`.
- PR #100: the manual audit now checks robots.txt, sitemap XML, and up to 10 canonical/noindex page samples over pinned HTTPS; merged as commit `ef3b4ff151ef09f6c6e498170240e205e1572685`.
- PR #75 automated tests passed (Actions run 49114542229).
- PR #75 safety check passed (Actions run 49114542147). Its restore, safe-starter, Dropbox snapshot verification, and state-save steps all completed successfully.
- PR #77 automated tests passed: 740 tests; safety and focused quality/recovery checks passed.
- PR #79 backup-reporting changes initially exposed a temporary-archive lifetime bug; it was corrected before merge. PR #85 final suite passed: 743 tests, with safety and focused quality/recovery checks passed.
- PR #84 sitemap-index validation passed all checks; PR #86 AdSense documentation checks passed.
- PR #89 AdSense-only prompt and PR #90 affiliate-link guardrails passed; PR #90 full suite: 750 tests, plus focused quality/recovery and safety checks.
- PR #90 post-merge automated tests and safety checks passed on main.
- PR #91 and PR #92 checks passed before merge; PR #92 post-merge automated tests and safety checks passed.
- PR #93 full suite passed: 774 tests; focused quality/recovery checks and the safety check passed. Post-merge main automated tests and safety checks also passed.
- PR #94 full suite passed: 775 tests; focused quality/recovery checks and the safety check passed. Post-merge main automated tests (775 passed) and safety check passed.
- PR #95 documentation checks passed (775-test suite and safety check); post-merge main automated tests and safety check passed.
- PR #97 full suite passed: 781 tests; focused quality/recovery checks and safety check passed. Post-merge main suite passed: 794 tests; post-merge safety check passed.
- PR #98 full suite passed: 788 tests; focused quality/recovery checks and safety check passed. Post-merge main automated tests and safety check passed.
- PR #100 full suite passed: 802 tests; focused quality/recovery checks and safety check passed. Post-merge main suite passed: 802 tests; safety check passed.
- Post-merge main safety workflows through commit `36d04b19e2ad588d5b4484d747bed18ab0e381ba` passed, including Dropbox restore, safety tests, safe starter, verified Dropbox upload, and state-save steps.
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
- [x] Dropbox snapshot code packages progress, topic state, optional Gemini ledger, content-addressed article/research checkpoints, and the separate `data/research/` official-source cache with a manifest and SHA-256 verification.
- [x] Dropbox upload path downloads and verifies the uploaded snapshot before reporting success.
- [x] Restore logic verifies the archive before replacing the automation state directory.
- [x] Current main-branch safety workflow completed Dropbox restore and snapshot verification steps successfully.
- [x] Post-PR #94 main safety workflow restored and uploaded a Dropbox snapshot, then downloaded and hash-verified it: four paths (`progress.json`, `topics.json`, `gemini_usage.json`, `content/.keep`), 1,046-byte archive, 2,147,406,424 bytes free before upload, no remote deletions. No research cache or populated article checkpoints currently exist in the live automation data, so the new `research/` inclusion path was not exercised by this real snapshot.
- [x] Post-PR #100 main safety workflow again restored and uploaded a verified snapshot, with 2,147,400,148 bytes free before upload; no remote deletions and no website actions.
- [ ] The current snapshot contains no saved article checkpoints or article content; a populated restore drill remains pending until actual article/research files exist.
- [x] Synthetic populated archive/restore-drill tests now verify state, article-checkpoint, and research-cache files byte-for-byte (four-file fixture).
- [ ] Complete and record a populated real Dropbox automation-state restore drill after actual article/research cache files exist; the current real Dropbox snapshot remains a four-file empty baseline.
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
- [x] Draft renderer blocks common affiliate/referral parameters, known affiliate networks, link shorteners, and obvious affiliate/referral paths; direct clean official links remain allowed.
- [x] Initial 19-topic editorial cluster review documents distinct search-intent boundaries and duplicate/cannibalization precautions.
- [x] Article pipeline applies a conservative registered-topic overlap screen before research requests; catalog review is not a substitute for live Search Console evidence.
- [x] Historical one-time staging draft and featured-image test passed.
- [ ] Review draft metadata, canonical URL behavior, featured images, categories/tags, and failure handling from code and offline tests.
- [ ] Reconfirm staging configuration only when a specific new staging action is approved.
- [ ] Keep production publishing disabled until backup/recovery and owner launch gates are satisfied.

### 5. SEO and indexing

- [x] IndexNow validation foundation merged. It is disabled by default, is not called by the starter, and cannot publish content.
- [x] Offline `robots.txt` and XML sitemap validators merged; tests reject staging/noncanonical URLs, duplicates, unsafe paths, DTD/entity declarations, and a global crawl block.
- [x] Sitemap-index optional `lastmod` values are validated as well.
- [x] Page-level offline SEO audit checks canonical tags, non-200 responses, HTML robots directives, and `X-Robots-Tag` noindex headers.
- [x] Manual production read-only audit workflow merged in PR #98 and expanded in PR #100; it inspects published links and legal-page presence using unauthenticated GET only, fetches robots.txt and sitemap files over pinned HTTPS, and samples up to 10 canonical/noindex page responses.
- [ ] The live audit workflow has not yet been run against the site; it requires manual GitHub Actions confirmation. No live public-site results have been assumed.
- [x] Page-level canonical/noindex validator merged in PR #93; 774-test suite, focused quality/recovery checks, safety check, and post-merge main workflows passed.
- [ ] Apply the validators to an approved read-only copy of the live site's robots and sitemap files; live site fetches via the current web route were inaccessible and a web search returned no results for the domain; that is not proof that no pages are indexed, so the live configuration and index status remain unverified.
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
- [x] The specialist source monitor flags stale evidence and changed source text; PR #97 extends it to detect added/removed official source pages, aligns the writer/reviewer with the pipeline's full ten-source limit, and keeps all resulting article updates in human review.
- [x] Static catalog review: 19 configured jobs have unique topic IDs; no duplicate IDs were found. HubSpot, Semrush, and ActiveCampaign are editorial pricing-guide subjects, not configured affiliate partnerships.
- [x] Repository search found no affiliate URL/partner-link implementation; the live WordPress site still needs a separate read-only link audit.
- [ ] Review the topic catalog for semantic intent overlap, obsolete pricing pages, and opportunities for genuinely useful original coverage.
- [ ] Reassess the current 800-word target and 600–1,000 word preflight/repair window against the long-form editorial objective; do not increase output length until source coverage, quality, and token-budget impact are reviewed.
- [ ] Validate each article's official sources and current pricing facts before any publication.
- [ ] Add a safe old-content review/update workflow that preserves URLs and requires quality evidence; automatic production updates remain disabled.

Do not publish filler merely to meet a schedule. No affiliate marketing is part of the business model; AdSense is the sole planned revenue source.

### 7. Legal, privacy, and AdSense readiness

- [x] Offline legal-page planner and read-only page audit exist.
- [x] AdSense-only readiness checklist added, covering Google privacy disclosures, site review, CMP, and ads.txt owner gates.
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
