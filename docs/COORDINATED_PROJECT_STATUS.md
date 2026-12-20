# SaaS Pricing Lab — coordinated project status

Last reviewed: 2026-12-16

## Current integration status — December 16, 2026

Current `main` baseline: `1d135c916aeac8b04a5bddbbd5a28c765df5634a`.

- PR #134 merged adaptive topic-wide source discovery, vendor-primary classification, independent-publisher safeguards, and clearer accepted-versus-attempted source diagnostics.
- PR #135 merged parsing and assessment of publisher date signals. These remain explicitly unverified; stale or materially future-dated signals on pricing pages trigger review, while a recent signal never proves pricing is current.
- PR #136 merged the six-hour GitHub Actions cron and explicit activation gates. The schedule skips unless the owner sets `SIX_HOUR_AUTOMATION_ENABLED=true`; a manual article run requires `confirm_automation_run=true` on `main`.
- PR #136 configured the six-hour cron behind explicit owner activation; PR #137 refreshed the project/owner documentation.
- PR #138 hardened publisher identity: unknown domains are unclassified rather than automatically independent; approved fetch domains are separate from vendor identity; cached/checkpoint role labels are recomputed and rejected if forged. The 19 queued jobs now declare vendor domains explicitly.
- PR #138 passed 959 automated tests, Adaptive research tests, Combined article pipeline validation, and Safety check. Post-merge main Automated tests and Safety check both passed on commit `1d135c916aeac8b04a5bddbbd5a28c765df5634a`.
- The workflow passes Gemini and optional staging WordPress secrets only to non-PR main-branch jobs. Public auto-publishing, automatic updates, and outreach remain hard-disabled. WordPress draft handoff remains staging-only and separately gated.
- No repository activation variable was set by these code changes. No live Gemini request, WordPress write, public publishing, update, or outreach was performed.

This document is the single coordination index for the site's automation, backup, publishing, SEO, policy, and launch-readiness work. It records verified implementation separately from owner/site actions that remain outstanding.

## Historical repository baseline through December 13, 2026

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
- [x] Main safety workflow restored and uploaded Dropbox snapshots, then downloaded and hash-verified them. Run [49134941023](https://github.com/bigdog6998/saas-pricing-lab-automation-v2/actions/runs/49134941023) verified four paths (`progress.json`, `topics.json`, `gemini_usage.json`, `content/.keep`), a 1,046-byte archive, and 2,147,406,424 bytes free before upload; no remote deletions. Run [49136173942](https://github.com/bigdog6998/saas-pricing-lab-automation-v2/actions/runs/49136173942) repeated the four-file restore and upload/download/hash verification with 2,147,400,148 bytes free before upload; no remote deletions and no website actions. No research cache or populated article checkpoints existed in those live snapshots, so the new `research/` inclusion path was not exercised by the real snapshots.
- [ ] Run the separate manual synthetic Dropbox verification workflow if its additional app-folder test is still desired; the successful main safety workflow round trips above already verify the small real automation-state baseline.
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
- [x] Complete the static 19-topic catalog review, including editorial clusters and search-intent boundaries (`docs/TOPIC_CATALOG_REVIEW.md`). Remaining: implement stronger semantic duplicate detection and re-review against live Search Console evidence when available.
- [ ] Reassess the current 800-word target and 600–1,000 word preflight/repair window against the long-form editorial objective; do not increase output length until source coverage, quality, and token-budget impact are reviewed.
- [ ] Validate each article's official sources and current pricing facts before any publication.
- [x] Document the safe existing-content review/update design in `docs/SAFE_CONTENT_UPDATE_DESIGN.md`, including stable post identity, URL preservation, evidence ledger, section-level diff, human approval, and stop conditions. Remaining: implement and test the review-package workflow; production WordPress updates are not implemented and remain disabled.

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

## Coordinated project review — December 13, 2026

This addendum records the latest review of PR #106 and the read-only production audit. It does not authorize merging, scheduling, publishing, WordPress writes, Dropbox changes, or Gemini requests.

### Latest code and CI evidence

- Current reviewed branch: `fix/wordpress-sitemap-audit-and-readiness`.
- PR #106 remains a draft and is not merged.
- Latest validated source/test head: `9681c66354ddfce616dc184bffa7595f6c73fd83`.
- Automated tests passed: **816 passed** (Actions run 49157201187).
- Safety check passed: **816 passed**, and reported “No website actions were performed” (Actions run 49157201201).
- Combined article-pipeline validation passed: **257 quality-gate tests** and **27 simulated retry/recovery tests** passed (Actions run 49157201171).
- Added main-branch-only guards to shared recovery, Dropbox restore/upload, Gemini-ledger, and state-artifact steps in `main.yml`; the explicit empty-state Dropbox baseline is also restricted to `main`. Added static regression tests and updated the checkpoint workflow test to enforce those conditions.
- Updated the manual Dropbox verification workflow to check out `${{ github.sha }}` rather than a fixed historical commit. This workflow edit has not yet been run against Dropbox; no Dropbox upload/download/restore was performed by this review.
- The final status-document-only update does not change application code; the test results above are for the validated source/test head.


### Public read-only audit evidence

- The manual public-site read-only audit completed successfully (run 49154011619; artifact 16693216384).
- The public inventory contained one published post and one published page. The sampled links contained no affiliate/tracking links, insecure HTTP links, staging links, or unsafe schemes.
- Seven expected policy pages were absent from the public inventory: About, Privacy Policy, Terms of Use, General Disclaimer, Contact, Editorial Policy, and Corrections Policy.
- `robots.txt` declared the valid WordPress core sitemap at `https://saaspricinglab.com/wp-sitemap.xml`. The earlier assumption that `/sitemap_index.xml` must exist was incorrect; PR #106 corrects the validator to accept the declared WordPress core sitemap.
- The sampled published post and sample page each had one canonical tag. The homepage, category archive, and author archive samples lacked canonical tags. These are findings for review, not permission to edit the live site.
- The sitemap contained the homepage, sample page, Hello World post, Uncategorized category archive, and author archive. The owner should decide whether the placeholder post/page and thin archives should remain indexable.
- The read-only audit did not change WordPress content or settings.

### Content and research pipeline review

- The configured editorial catalog contains **19 topics**, with no duplicate topic IDs or normalized titles found in this review. Six explicit comparison pairs are configured.
- The topic jobs seed one or two official URLs. When fewer than five are supplied, the research pipeline uses Gemini Google Search grounding to discover additional candidate URLs on the approved domains; search snippets do not count as evidence. Each selected candidate must still pass the pinned HTTPS official-source fetch and duplicate-content checks. Research is held unless at least five distinct source records pass, with a maximum of ten.
- Source discovery and subsequent model calls use the shared Gemini reservation/retry path, so each attempt is counted before network I/O. No live Gemini request was made during this review.
- The current configured article target is **800 words**, and the writer/preflight/repair stages enforce a **600–1,000-word** format. This is shorter than the earlier long-form objective. Reassess the editorial length against reader intent, evidence depth, and the fixed Gemini usage ceiling before changing it; no word target or Gemini limit was changed in this review.
- The writer prompt explicitly enforces the AdSense-only policy: no affiliate links, referral codes, paid placements, sponsored content, or tracking links. The WordPress draft renderer also has a separate affiliate/tracking-link block.
- No topic catalog, article target, research prompt, Gemini setting, or content was changed during this review.

### Additional backup and automation review findings

- Dropbox archive creation, manifest validation, SHA-256 verification, bounded download, and isolated restore protections are present in the reviewed code. Remote retention remains dry-run only; no Dropbox snapshot deletion is implemented.
- The manual Dropbox backup-verification workflow previously checked out a fixed historical commit (`d1748afc66e3043a6f8558f0c2e3dd7b4d2c3c66`, dated 2026-12-08). The current branch now changes this to `${{ github.sha }}` so a future manual verification tests the exact workflow-dispatch revision. This workflow edit has not yet been run against Dropbox; no Dropbox upload/download/restore was performed by this review.
- The main safety workflow remains manual/push/PR driven and has no six-hour schedule. No schedule has been added.
- Gemini request defaults remain exactly **160 attempts per UTC day and 3,200 attempts per UTC month**. The existing validated configuration maxima are unchanged. Do not alter any Gemini limit or run a live Gemini test without explicit owner approval.

### Remaining gates confirmed

- Review and merge PR #106 only after normal owner review; it remains unmerged.
- Inspect the live WordPress theme/SEO plugin before making any canonical-tag change, to avoid duplicate canonical output.
- Obtain owner approval before changing index/noindex settings, removing placeholder content, creating legal pages, or changing live site configuration.
- Complete a populated real Dropbox restore drill when the real automation archive contains article/research files; synthetic tests alone do not prove a populated production recovery.
- Complete a full DirectAdmin/WordPress website backup and a separately approved restore rehearsal. Dropbox automation-state snapshots are not full website backups.
- Confirm actual privacy/cookie/analytics/AdSense practices and obtain missing legal facts before finalizing or publishing policy pages.
- Keep the six-hour schedule, public publishing, auto-updates, outreach, and other website actions disabled until their separate launch gates and explicit approvals are complete.

### Owner setup evidence reconciliation — December 13, 2026

- Reviewed the historical owner setup checklist against actual main-branch GitHub Actions logs.
- Corrected unsupported wording that attributed a successful separate manual synthetic Dropbox verification to the owner. That distinct workflow run is not confirmed in the available run history.
- Replaced it with direct evidence from successful main safety workflow runs [49134941023](https://github.com/bigdog6998/saas-pricing-lab-automation-v2/actions/runs/49134941023) and [49136173942](https://github.com/bigdog6998/saas-pricing-lab-automation-v2/actions/runs/49136173942). The logs show Dropbox restore and upload/download/hash verification of four paths: `progress.json`, `topics.json`, `gemini_usage.json`, and `content/.keep`. This confirms the small empty-state automation snapshot round trip, not a populated archive or full website backup.
- Updated `docs/OWNER_FINAL_ACTION_PACKET.md` so the successful small-baseline connection test is not repeated as an owner task. A populated article/research archive restore and a full DirectAdmin website backup/restore rehearsal remain outstanding.
- Corrected README article-length documentation to match the actual 800-word target and enforced 600–1,000-word range. Added the proposed editorial depth policy without changing code limits.
- Added a current-status note to `docs/LAUNCH_READINESS.md` distinguishing its historical merged-main baseline from unmerged PR #106 and its pending validation.

### Editorial depth policy preparation — December 13, 2026

- Added `docs/EDITORIAL_DEPTH_AND_WORD_COUNT_POLICY.md` to define evidence-completeness requirements for single-vendor pricing guides, metered/AI usage guides, and future comparisons.
- It records the current 800-word target and 600–1,000-word enforcement without changing either. It proposes planning ranges for future owner review only and requires any wider cap to be assessed against source depth, model/input budgets, prompts, repair logic, and tests.
- No article queue, word target, Gemini request limit, or article content was changed.

### Queue-wide editorial overlap and restore-destination hardening — December 13, 2026

- Added a queue-wide topic overlap gate in `src/job_runner.py`. It evaluates the full configured and generated queue before article research or model requests, so unregistered topics are checked too.
- The gate combines title-term overlap with primary-keyword intent. A title-only match is not enough: it must also have the same primary keyword or at least two shared meaningful query terms. This avoids treating different vendors' pricing pages or a vendor's core pricing guide and distinct usage/credits guide as duplicates solely because they share template wording.
- Added generic pricing-template terms to the title-overlap stopword list and regression tests for likely same-intent topics, unrelated vendor templates, and the curated 19-topic queue.
- Tightened Dropbox restore isolation: `restore_backup_archive` now rejects a destination that is itself a symbolic link, even if the target directory is empty. Added a regression test to ensure the external target remains untouched.
- **Validation is currently not green for this latest batch.** An initial run after the queue guard was added reported one failure in the curated-queue false-positive test (826 passed, 1 failed). The title/keyword gate was refined afterward. Subsequent full Automated tests (runs 49160140158, 49160489548, and 49160819080), Safety checks (runs 49160140140, 49160489467, and 49160819119), and Combined article pipeline validations (runs 49160140148, 49160489459, and 49160819078) are reported as failed. The GitHub job records expose no step details or log URLs for these runs, and the log-download endpoint returns a missing-log error, so the precise cause cannot be confirmed from the available integration. Treat the latest PR code as unvalidated; owner inspection of the Actions run summaries may be needed to identify whether this is a test failure or runner/service issue. Do not merge this batch until the failure is diagnosed and all three checks pass. The previously validated 822-test evidence applies only to the earlier source/test revision and does not cover these new changes.

### Additional WordPress boundary review — December 13, 2026

- Tightened `WordPressDraftClient` so its constructor accepts only `staging.saaspricinglab.com`. Production read-only inventory remains in the separate `WordPressPublicInventory` path. The normal publisher already enforced staging-only routing; this adds a second, lower-level guard against accidental production draft writes.
- Updated the WordPress client unit fixture to use staging and added a regression test that production URLs are rejected at the client boundary.
- Corrected two legacy read-only staging diagnostics (`wordpress_staging_post_id_diagnostic.py` and `wordpress_staging_draft_diagnostic.py`) that still checked for the old Contributor role after the shared client began requiring exactly `saas_automation`. Both now require the exact dedicated role.
- Added focused regression tests for both diagnostics, including rejection of non-automation roles. These diagnostics remain read-only.
- Corrected the manual read-only connection check's printed role label; it now reports the actual role returned by the validated identity instead of the obsolete hard-coded `Contributor` label. Added a focused output regression test.
- **Validation status:** the staging-only client boundary, production-host rejection test, and two diagnostic role fixes were covered by updated GitHub Actions runs on commit `b6666b911308028ef042ce2e940c7c0eb0850a1a`: Automated tests **821 passed** (run 49158833055), Safety check **821 passed** and reported no website actions (run 49158833104), plus 257 quality-gate tests and 27 retry/recovery tests passed (run 49158833031). The later connection-check output/test change on commit `cbd6f79653ea30cfe9946cfebd2da9c23d6a63d4` also passed: Automated tests **822 passed** (run 49158919799), Safety check **822 passed** and reported no website actions (run 49158919673), plus 257 quality-gate tests and 27 retry/recovery tests passed (run 49158919691). The subsequent owner-packet and status-document commits do not change application code.

### Consolidated owner handoff packet — December 13, 2026

- Added `docs/OWNER_FINAL_ACTION_PACKET.md` to collect owner-only tasks in one place: PR review decisions, full DirectAdmin website backup/restore rehearsal, separately approved Dropbox verification, live WordPress SEO decisions, privacy/legal/AdSense facts, and final launch authorization.
- The packet explicitly separates Dropbox automation-state backups from full WordPress backups and keeps each live action behind its own approval.
- It does not request secrets in chat and does not authorize merging, site writes, restore operations, schedule activation, or Gemini limit changes.

### Additional editorial and maintenance preparation — December 13, 2026

- Added `docs/SAFE_CONTENT_UPDATE_DESIGN.md` as a design/acceptance specification for reviewing existing published articles. It requires exact production post identity, stable URL/slug preservation, refreshed official evidence, a claim-level evidence ledger, section-level diff, idempotent recovery, and explicit human approval. It does not implement or authorize production updates.
- Confirmed `docs/TOPIC_CATALOG_REVIEW.md` already records the static review of all 19 topics and their editorial-intent boundaries. The checklist now distinguishes this completed static review from the still-pending semantic duplicate-detection enhancement and live Search Console analysis.
- Reaffirmed that the 800-word default and 600–1,000-word quality window are unchanged. Do not alter them until per-topic intent, source depth, and budget impact are assessed.

### Dependency maintenance preparation — December 13, 2026

- Added `.github/dependabot.yml` on the PR #106 branch.
- Dependabot is configured to check the root Python/pip dependency declarations and GitHub Actions dependencies weekly on Mondays, with a maximum of five open update PRs per ecosystem.
- This creates update proposals only; it does not install packages into production, change live website code, or automatically merge dependency updates.
- No dependency versions were changed by this configuration commit. Review each Dependabot PR and run the full tests before merging any update.

### Open pull-request integration audit — December 13, 2026

A repository-wide open-PR review identified three open pull requests and compared their changed files with the current `main` branch. This is a coordination finding only; no PR was closed or merged.

- **PR #70 — Align WordPress draft handoff with staging automation role:** its core least-privilege role enforcement is already present on `main`. The PR branch's `src/wordpress_client.py`, staging draft runner, and staging media runner match the corresponding main files. The current main publisher has additional affiliate/referral/tracking-link rejection and expanded regression tests that are absent from the older PR branch. Its remaining differences are superseded or older versions, not a reason to merge the branch. Keep PR #70 open until the owner approves closing it as superseded.
- **PR #103 — Fix partial reporting in live read-only site audit:** the public-inventory failure handling and partial technical-audit reporting are already present on `main`. The main branch also contains the partial-report regression tests plus additional test coverage. The open PR is superseded by code already on `main`; do not merge it. Keep it open until the owner approves closing it as superseded.
- **PR #106 — Fix WordPress sitemap audit and document SEO/legal readiness:** remains the active draft integration candidate. Its latest application-code/test commit is `cbd6f79653ea30cfe9946cfebd2da9c23d6a63d4`. On that revision, Automated tests passed (**822 tests**, run 49158919799), Safety check passed (**822 tests**, run 49158919673, with no website actions), and Combined article pipeline validation passed (**257 quality-gate tests** and **27 retry/recovery tests**, run 49158919691). Subsequent commits update only documentation and PR metadata; they do not alter application code. PR #106 remains unmerged and requires owner review.

The intended clean review sequence is: owner reviews PR #106 and its latest checks; only after that review may the owner decide whether to merge it. PRs #70 and #103 should be closed as superseded only with owner approval. Do not merge any of the three automatically.


## Coordinated project continuation — December 13, 2026 (later review)

This update records work performed after the earlier PR #106 review. It does not authorize or perform production WordPress writes, public publishing, schedule activation, Dropbox live operations, or live Gemini requests.

### Dropbox backup hardening committed to PR #106

- Commit `067b7f3947feb41d1b0ba28560d7704d2af86893`: backup creation now checks entry count, manifest size, and total uncompressed size before compression; Dropbox API response bodies are bounded; folder creation is attempted only after an explicit Dropbox `path/not_found` response; direct upload rejects symlink sources and independently verifies the archive before upload.
- Commit `6439ffa661bebd6e36a3a6c934c038ea6d7ac744`: added regression coverage for preflight entry/size limits, permission errors not triggering folder creation, invalid archives being rejected before upload, and updated the upload fixture to use a real verified ZIP.
- No Dropbox API operation was performed by these code changes. Existing real Dropbox evidence remains limited to the previously verified small four-path automation-state snapshot; a populated article/research restore drill and full WordPress backup remain outstanding.

### Current CI diagnosis

- PR #106 head is `6439ffa661bebd6e36a3a6c934c038ea6d7ac744` and remains open/unmerged.
- New pull-request runs were created for Automated tests (49164363850), Safety check (49164363012), and Combined article pipeline validation (49164363010). All failed within approximately 2–3 seconds.
- Their GitHub job records report `runner_id: 0`, empty `steps` arrays, and no runner name. The connector's job summaries also expose no steps/log URL; log downloads return `BlobNotFound`.
- This is evidence that GitHub did not expose a runner/step execution record for these attempts. It does **not** establish a Python test failure or a passing test run. The new Dropbox tests have therefore not been validated by CI yet.
- Do not merge PR #106 until the Actions runner/record issue is resolved and all required checks genuinely pass. Owner may need to inspect repository Actions availability/billing or GitHub service status if the runnerless failures persist.

### Static workflow and WordPress boundary review

- Reviewed all 17 workflow files under `.github/workflows`. The main safety workflow remains push/manual/PR only; no six-hour or other scheduled publishing trigger is configured.
- Dropbox, public-site audit, source checks, and WordPress diagnostic/test workflows are manual dispatch workflows. WordPress staging draft/media workflows contain explicit confirmation gates and use the staging integration; they were not dispatched in this review.
- Repository workflows declare read-only `contents` permissions; the main safety workflow additionally requests `actions: read`. No production WordPress write or live website change was performed.
- The WordPress client validates HTTPS, the exact staging hostname, standard port, absence of URL credentials/query/fragment, disables redirects for authenticated requests, caps response size, and verifies the exact dedicated `saas_automation` role before draft handoff. The publisher independently enforces the staging API root and requires an unpublished quality-passing article plus the opt-in draft flag.

### Current safety and owner gates

- Gemini request-attempt defaults remain exactly 160 per UTC day and 3,200 per UTC month. No Gemini request was made and no limit changed.
- Public publishing, auto-updates, outreach, six-hour scheduling, and production WordPress writes remain disabled.
- Legal-page drafts remain non-publishable. Owner facts and review are still required before any legal page is published.
- No merge has been performed. Owner approval to merge is conditional on genuine green validation; the unresolved runnerless CI failures are a hard stop.


### Runner-allocation follow-up

- GitHub's public status page was checked on December 13, 2026 and showed Actions operational with no incident reported for that date. This does not rule out a private-repository, billing, policy, or account-specific restriction.
- Similar public GitHub Community reports describe the same pre-run signature (`runner_id: 0`, no steps, missing logs), but those reports do not establish the cause for this repository.
- Next diagnostic requires the repository owner's view of the failed run's top-level annotations and the GitHub account's Actions usage/billing page. Do not change budgets or add paid spending without the owner's decision. If no explanatory annotation is present and usage/settings look normal, provide the run IDs and UTC timestamps to GitHub Support.


### 2026-12-16 rebuild addendum — editorial length and shared pipeline contract

This addendum supersedes earlier historical notes that described an 800-word target and 600–1,000-word enforcement.

- The owner's active preference is quality and depth over fixed word count. There is no blanket 500-word or 2,000-word minimum.
- Production jobs use a 2,200-word advisory planning target. The isolated smoke test may use 800 words as a bounded advisory target.
- Preflight rejects empty output and enforces a 4,000-word processing-safety ceiling only. The ceiling is not an editorial goal; a topic that needs more is held for editorial review.
- The rebuild introduced a versioned deterministic pipeline contract, topic-adaptive evidence policy, and PASS / REVIEW / BLOCKED / NOT_RUN gate aggregation. It corrected broad SaaS pricing-model classification while preserving narrow vendor-specific pricing policy.
- PR #132 and PR #133 are merged. PR #134 is the active resilient-discovery/evidence-role integration and must not be merged until all current checks pass.
- A live isolated smoke test on commit `6eee0c84005c43de8e5c6d7c905911825f45262b` failed safely because the single Stripe seed returned 404 and the one discovery attempt returned no usable candidates. It stopped before research synthesis/article writing; no WordPress or website action occurred.
- The main workflow still has no six-hour schedule. Automation flags remain disabled. Dropbox automation-state backup is not a full WordPress/database/media backup.
- No live Gemini smoke test was repeated during this rebuild; a new live run requires separate owner approval.


### 2026-12-16 phase 2 rebuild addendum — adaptive source discovery

PR #134 (`Harden adaptive research discovery and evidence roles`) is open for CI review.

- Vendor identity is now distinct from the approved publisher allowlist. The research policy separately counts total publisher domains and non-vendor/independent publisher domains.
- Broad SaaS pricing-model comparisons use the stronger market-research evidence policy.
- Discovery can make two bounded grounded-search attempts, prefers new independent publishers, and uses only successfully fetched seeds as its starting inventory. It can still discover sources when every seed fails.
- Source-role and discovery-policy versions invalidate stale caches and checkpoints.
- Evidence shortfalls now carry structured source/discovery diagnostics into failure checkpoints and isolated smoke-test logs.
- The smoke test has five distinct publisher seeds and remains isolated. No live Gemini smoke test, WordPress draft, or website action was run during this phase.


### 2026-12-20 full-system audit addendum — current status

This addendum supersedes earlier statements in this file about the active article length, repair prompt design, and whether a six-hour cron trigger exists.

- The main workflow **does contain** a six-hour cron trigger. Scheduled processing is skipped unless the repository variable SIX_HOUR_AUTOMATION_ENABLED is explicitly set to true. The trigger itself does not enable processing. Public auto-publishing, automatic updates, and outreach remain hard-disabled in the workflow.
- The latest user-run isolated smoke test before this audit was run #87. It failed in article repair with Gemini MAX_TOKENS; the repair request contained approximately 34,140 prompt tokens and returned no usable patch. No WordPress or website action occurred.
- The audit branch audit/full-system-repair-cost-reduction is based on the merged main revision after PR #255. It is not merged and has not changed the live site, WordPress, scheduler settings, or main-branch runtime.
- The earlier proposed editorial contract on this branch has since been superseded: the active policy is a 300-word minimum, no article word-count maximum, an 1,800-word advisory target, one heading for 300–499 words, two for 500–1,199 words, and three for 1,200 words or more. The isolated smoke test target is 1,000 words.
- Proposed repair redesign: Gemini receives only exact flagged sentence context and up to two directly matched DIRECT ledger excerpts per finding, not the full article, full source corpus, complete evidence ledger, full fact-check report, or broad diagnostics. The original article remains in application memory for exact-span and uniqueness validation. The correction response is constrained JSON; unresolved findings remain blocking.
- The repair request uses compact evidence briefs, dynamically split batches, a 30,000-character prompt ceiling, a 16,384-token output ceiling, and low reasoning. The repair agent is limited to one compact correction pass and does not silently fall back to a second model. A no-op correction skips unnecessary downstream re-audits and leaves the original failed gates in force. The repair default is Gemini 3.8 Flash, a stable model that is less expensive than Gemini 4 Hydrogen through December 31, 2026 and equal in published standard rates from January 1, 2027.
- A canonical word-count function is being applied across drafting, preflight, quality checks, repair, and saved checkpoints to prevent mismatched article word counts.
- Research brief output, cache validation, pipeline handoff, and writer input now share a 40,000-character ceiling; Gemini research generation is capped at 12,288 output tokens to prevent research records from passing one stage and failing the next.
- The deterministic SEO specialist now uses the same word-count, keyword-boundary, density threshold, and section-heading rules as the quality gate. Keyword-density warnings remain advisory rather than becoming an accidental blocking review.
- The writer's redundant second full-article quotation rewrite has been removed on the audit branch. A draft that violates the no-direct-quotation rule now fails closed instead of spending another full generation to rewrite the article. The audit also removed obsolete helpers that stripped quotation marks while leaving source-verbatim wording in place; unapproved quotations now reach the exact source/DIRECT-ledger validator and block rather than being silently unquoted.
- The current audit has identified and patched these issues on the branch, but the full repository review and CI validation are still in progress. No live Gemini smoke test has been run as part of this code review.
- Publishing remains disabled. No article was published, no WordPress draft was created, no website update was made, and no six-hour activation variable was changed.

### 2026-12-20 continued audit — quotation integrity, prompt economy, and CI runner status

- The active editorial policy is now synchronized in the pipeline contract, README, editorial-depth policy, cohesive rebuild plan, and topic catalog: 300-word minimum; one heading for 300–499 words, two for 500–1,199 words, three for 1,200+ words; 1,200+ preferred but not mandatory; no maximum article word count; 1,800-word advisory default target.
- The article writer remains the only drafting stage. The repair agent is correction-only: it receives exact flagged text, the immutable original-draft quotation reference, and up to two directly matched DIRECT evidence excerpts per finding. It does not regenerate the article.
- Repair work is processed in sequential batches of six findings. Oversized briefs/prompts and Gemini MAX_TOKENS responses split into smaller batches automatically; a single finding that still exceeds the output cap fails closed without committing partial article changes. The output budget is 16,384 tokens, and individual replacement patches allow up to 5,000 characters. Every patch is checked against an exact unique span in the current article and cannot introduce new URLs or headings.
- Quotation checks now preserve punctuation and word boundaries during source matching, inspect visible quotation text inside Markdown links, ignore code blocks and link metadata, and merge unverified quotations into the repair queue. The repair prompt includes only first-draft quotations relevant to the current correction batch rather than repeating every article quotation. Exact original quotation wording remains protected by the first-draft continuity check.
- The evidence auditor processes 16 sentences per batch with a concurrency limit of two. Pre-review hints are now filtered to the current batch instead of repeating up to 75 whole-article candidate sentences in every request. This reduces repeated prompt text without changing which sentences must be audited or weakening the source-evidence gate.
- The shared Gemini ledger records attempted requests and input characters; local request/input-character ceilings have been removed. Stage logs expose response prompt, cached-input, candidate-output, thought, and total token metadata when available, but actual token counts are not yet persisted in the shared ledger. Google documents usage metadata fields for prompt, candidate, and total token counts; implicit context caching is best-effort and must be measured rather than assumed. See Google's Gemini generation response documentation and context caching overview.
- Pull request #257 remains the active draft repair PR against the intermediate full-system repair branch. A duplicate PR #258 targeting main was closed so the staged merge sequence is preserved. No merge or main-branch change was made.
- CI has not executed the tests. Every PR-triggered job inspected on December 20 failed before runner assignment: GitHub's job API reports runner_id 0, an empty runner name, zero steps, and no downloadable job logs. This is a runner-startup failure, not evidence that the Python tests failed. GitHub's status page showed Actions operational at the time, so an account/repository-specific restriction or billing/usage block remains a possibility; the exact cause must be read from the failed run's Summary annotations and the owner's Actions billing/settings.
- Dropbox API and archive-download requests now refuse HTTP redirects, preventing authorization headers or backup payloads from being forwarded to redirect destinations. No live Dropbox or WordPress write was performed.
- No live Gemini request was made during this continued audit. The GitHub-hosted runner issue prevents the normal protected workflow test, and no additional API spend was incurred. Public publishing, automatic updates, outreach, and scheduled article processing remain disabled.
