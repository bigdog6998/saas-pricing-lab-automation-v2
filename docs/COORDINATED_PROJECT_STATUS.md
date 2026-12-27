# SaaS Pricing Lab — coordinated project status

Last reviewed: 2026-12-27

## Current superseding integration status — December 27, 2026

### Verified implementation

- PR #341 restored the four-pass discovery and four-pass verification limit on the current workflow. PR #342 corrected the capacity documentation. PR #360 merged the full keyless discovery, verification, and queue-replenishment cycle onto a daily 04:23 UTC schedule and added a 90-day daily-yield backtest. The schedule is separate from the six-hour article runner.
- PR #343 requires explicit pricing intent in the idea title or primary keyword, page-level hard pricing evidence, and rejects community, marketplace, job, application, and user-generated pages. Queue pruning preserves topics with existing progress.
- PR #344 strengthens the evidence rule to require three independent pricing-signal groups; overlapping words such as “pricing” and “price” no longer count as separate evidence categories.
- PR #361 preserves explicit buyer-intent phrases such as “free vs paid plans,” “plan comparisons,” and “compare plans” without weakening official-vendor ownership, hard pricing evidence, or duplicate/overlap gates. Its automated tests, adaptive research tests, combined pipeline validation, and safety check passed before merge.
- PR #362 completed strict queue revalidation and the 90-day supply backtests for daily yields of five, four, three, and two accepted additions. It clarified that 83 jobs were eligible before the final four-job consumption batch (87 remained visibly queued until the next prune), and documented the twice-daily escalation thresholds without changing the active once-daily schedule. PR #362 is merged as `89b4fb419debf2a73429ddb72ee4e88fb242ec6d`; post-merge automated tests, validation, and package checks passed, while the production-connection check was skipped as intended.
- PR #345 adds a 90-day supply backtest using the latest measured strict-evidence yield, alongside a lower-yield stress scenario. Its pre-merge automated, adaptive-research, and safety checks passed.
- PR #363 records completion of the topic-supply/capacity phase after PR #362; it is documentation-only and does not activate article execution or twice-daily discovery.
- PR #364 adds offline regression coverage for two targeted repair outcomes: clean removal of an unsupported sentence and replacement of a failed sentence with a different DIRECT-evidence-backed fact while preserving unrelated supported text. Its automated tests, complete test suite, and safety checks passed before merge; post-merge checks are being verified. No repair policy, model prompt, Gemini setting, WordPress action, or publishing permission was changed.
- PR #366 fixes exact-span application when removing unsupported sentences, including clean spacing at the beginning, middle, and end of a paragraph. Its corrected complete test suite, adaptive research tests, combined pipeline validation, and safety checks passed before merge; post-merge automated tests and safety checks also passed on main commit `56d12b5c70b9137e55efd16a92b02b12b86e9557`. Production-connection verification was skipped as intended.
- The follow-on repair regression backtest covers two independent sentence removals in one paragraph, verifies that later offsets remain correct after earlier text is removed, and confirms supported sentences remain unchanged. This is an offline deterministic test; it does not call Gemini or WordPress.
- PR #369 refreshed the evidence and launch-readiness documentation to match active research policy version 9, including the actual one-source/one-domain hard minimum and zero independent-domain hard minimum; higher source counts remain discovery targets, not blocking gates.
- PR #370 adds a deterministic 30-day / 120-opportunity integration backtest through the real `article_pipeline.create_article` orchestration. Research and writing model calls are mocked. It validates pipeline orchestration, checkpoints, quality gates, and progress storage, but does not validate live Gemini semantics or external source fetching.
- PR #372 extends that offline backtest so each synthetic article has distinct neutral scenario markers and the real prior-article corpus is passed unchanged to `check_article_for_publication`. This exercises the production similarity-check path across the 120-run history instead of bypassing it. It remains a deterministic offline test and does not prove semantic duplicate-detection quality for live, naturally written articles or validate live Gemini/source services. PR #372 merged as `7be0bd700e0b2757d09713e97c2e281901e94ec4`; all five PR checks passed before merge.
- PR #380 merged as `213b3801fb2a8e0401465ff6b4ec159645647d5d` to fix targeted article-repair handoff mapping and recover direct publisher URLs from Gemini grounding text without following opaque Google redirect URLs. Repair remapping is allowed only for a unique exact actionable-sentence match; ambiguous/non-actionable matches remain rejected. Grounding URL candidates must be HTTPS and match the publisher domain in the same response's grounding metadata, then pass the existing source-fetch and evidence checks. Offline regression suite: 1,707 passed, 3 skipped; automated, combined validation, and safety checks passed before merge.
- PR #381 merged as `794f4ef90d2427344112be8dfee94066d5aada9a`, recording the PR #380 fixes and keeping the second paid live Gemini rehearsal as a separate owner-approval gate. Post-merge Automated tests (run `52094451867`), Safety check (`52094451875`), and manual source-review package (`52094451850`) all completed successfully. Production-connection verification was skipped as intended. No live Gemini request, Dropbox operation, website access, WordPress write, schedule activation, or publishing occurred.
- The backtest exposed progress metadata growth beyond the 5 MB file limit. PR #370 now externalizes bulky `quality`, `evidence_audit`, and `source_quality_audit` records alongside research/article payloads into the existing integrity-checked per-topic content store. The 5 MB progress-file and 500 KB content-record limits remain unchanged; metadata loading continues to avoid loading these payloads.
- PR #370 merged as `7d88eeeffa38ead8ab0efb93d57a445ddf4f6f64`. Pre-merge and post-merge full suites passed with 1,699 tests and 3 skips; safety checks and manual source-review package passed. Production-connection verification was skipped intentionally.
- The full keyless cycle remains separate from article generation. It can discover, verify, and replenish the queue, but it does not execute article jobs, call Gemini, or contact WordPress.

### Latest measured live supply — cycle #21

- Discovery completed four of four passes: 32 queries attempted, 20 succeeded, 96 usable results, 28 ideas proposed, 72 non-pricing leads rejected, and 20 ideas added. The catalogue contains 956 ideas after this cycle.
- Verification checked 20 ideas: 14 passed and six remained awaiting sources. Four verification passes were completed; later passes had no additional candidates eligible for recheck because the recent-failure and successful-recheck cooldowns were respected.
- Five new article jobs were added. The candidate builder produced 96 job candidates, but 91 were held by existing queue/progress, duplicate, registry, or overlap checks. The active queue is now 87 unique jobs against the 120-job target, a shortfall of 33, or about 21.75 days at four opportunities per day.
- Five additions per run across four weekly cycles yielded only 20 jobs/week against 28 consumed. The merged daily schedule models up to 35 jobs/week against 28 consumed, a seven-job gross buffer before eligibility and queue-cap effects. The deterministic 90-day daily-five-addition backtest passed; sustained real-world accepted yield still requires live measurement.
- The capacity backtest uses 83 eligible jobs after excluding the four entries flagged by PR #355. It compares daily yields of five (buffer), four (break-even), three, and two (shortfall), rather than treating the pre-revalidation 87 as fully eligible.
- Twice-daily discovery (04:23 and 16:23 UTC) is a contingency only, not yet enabled. Keep 30 days (120 jobs) as the reserve target; escalate only after seven daily reports average fewer than four accepted jobs/day or the eligible reserve falls below 14 days (56 jobs); then review 14 twice-daily reports before accepting the higher operating cost.

- Cycle #21 ran before PR #355's stricter primary-keyword gate. A direct audit against the exact primary-keyword policy found four current queue entries that fail the new rule; the next replenishment must re-evaluate them and add only distinct verified replacements. The displayed 87 is the pre-revalidation count.

### Safety and release state

- The six-hour article workflow remains disabled: `SIX_HOUR_AUTOMATION_ENABLED` is off. Article jobs have not been executed by these discovery/replenishment runs.
- PR #377 adds enforced shared Gemini limits sized for four article runs/day plus 25% headroom: 100 request attempts/day, 3,100/month, 2.5M input characters/request, 8M/day, and 248M/month. Retry and fallback attempts count. Limits are checked before network I/O and fail closed. PR #377 merged to `main` as `07c5ab3ae7e109a2feecee3e0d2fab3b10ff26f5`; post-merge automated tests, safety check, and manual source-review package all passed. Production-connection verification was skipped intentionally. These are engineering estimates, not provider-billed token or dollar quotas. Gemini article generation, WordPress drafts, public autopublishing, automatic updates, and outreach remain disabled. The discovery/replenishment workflow reports zero paid model calls, article executions, and WordPress/publishing actions.
- The 120-job target is not yet met. Do not activate article execution or public publishing based on green tests or queue size alone. The offline 30-day / 120-opportunity integration backtest has passed, but the live 30-day backtest with external research/writing services remains outstanding, as do live Gemini rehearsal, staging-draft validation, current backup/recovery verification, and separate owner approval for each activation gate.
- PR #377's post-merge main checks completed successfully: Automated tests, Safety check, and manual source-review package passed on `07c5ab3ae7e109a2feecee3e0d2fab3b10ff26f5`. Production-connection verification was skipped intentionally; no live Gemini request or WordPress operation was performed by these checks.
- Dropbox recovery code and non-destructive verification workflows are implemented and covered by offline tests. Live synthetic Dropbox upload/download verification and a populated-state restore drill remain separate, explicitly gated owner actions. The DirectAdmin full-site backup and provider-supported isolated restore also remain unverified; Dropbox application-state backups do not include the WordPress database or media.

## Historical integration status — December 25, 2026

- PR #295 integrated the separate fail-closed production WordPress publisher; PR #296 added a runner regression test proving the live publisher is called only when both production gates are enabled and drafts are disabled.
- PR #299 added a separate unchecked-by-default `confirm_production_publish` approval. Live publishing is now limited to a manual `workflow_dispatch` on `main` with both `confirm_automation_run=true` and `confirm_production_publish=true` in the same run, both repository variables `ALLOW_AUTOPUBLISH=true` and `ALLOW_PRODUCTION_PUBLISHING=true`, and protected production credentials. Scheduled runs cannot publish publicly.
- The production publisher remains disabled by default. The staging draft client remains staging-only. Automatic production updates and outreach remain disabled/not implemented. The six-hour schedule remains inactive unless `SIX_HOUR_AUTOMATION_ENABLED=true` is set.
- PR #299 was merged as `c2cca11784ff9fb17783428dba217b94bb6ddfed`. Post-merge automated tests, package check, and quality check passed; the read-only production connection check was skipped as intended. No live article was published.
- The current Gemini ledger enforces 100 request attempts/day and 3,100/month, plus 2.5M input characters/request, 8M/day, and 248M/month. The older 160/day and 3,200/month figures are historical. The new limits are estimated for four article runs/day plus 25% headroom; they count attempts/characters, not provider-billed tokens or dollar charges.
- PR #319 merged as `dc19a8dcc88361a8b9596fd159ebd49709d08021`: rolling topic verification now prioritizes unverified ideas, defers successful rechecks for 30 days, preserves the seven-day failed-check retry cooldown, and immediately rechecks saved community/forum URLs. The manual full-cycle workflow now runs two bounded discovery passes and two bounded verification passes. Automated tests, adaptive research tests, and safety checks each passed with 1,640 passed and 3 skipped. No live discovery, Gemini request, article execution, WordPress action, schedule activation, or publishing occurred.

## Historical integration status — December 16, 2026

Current `main` baseline: `1d135c916aeac8b04a5bddbbd5a28c765df5634a`.

- PR #134 merged adaptive topic-wide source discovery, vendor-primary classification, independent-publisher safeguards, and clearer accepted-versus-attempted source diagnostics.
- PR #135 merged parsing and assessment of publisher date signals. These remain explicitly unverified; stale or materially future-dated signals on pricing pages trigger review, while a recent signal never proves pricing is current.
- PR #136 merged the six-hour GitHub Actions cron and explicit activation gates. The schedule skips unless the owner sets `SIX_HOUR_AUTOMATION_ENABLED=true`; a manual article run requires `confirm_automation_run=true` on `main`.
- PR #136 configured the six-hour cron behind explicit owner activation; PR #137 refreshed the project/owner documentation.
- PR #138 hardened publisher identity: unknown domains are unclassified rather than automatically independent; approved fetch domains are separate from vendor identity; cached/checkpoint role labels are recomputed and rejected if forged. The 19 queued jobs now declare vendor domains explicitly.
- PR #138 passed 959 automated tests, Adaptive research tests, Combined article pipeline validation, and Safety check. Post-merge main Automated tests and Safety check both passed on commit `1d135c916aeac8b04a5bddbbd5a28c765df5634a`.
- At the December 16, 2026 review, the workflow kept public publishing, updates, and outreach disabled; this status was superseded by the December 25 production-publisher integration recorded above. The staging draft handoff remains staging-only and separately gated.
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

The staging draft client remains staging-only. A separate production publisher is implemented but remains disabled pending distinct owner launch approval and both production gates. The one previously approved staging end-to-end write test is complete; do not repeat staging writes without fresh, specific approval. Do not write to production, publish content, or perform a restore as part of routine preparation.

The current Gemini ledger records attempted requests and input characters by UTC day/month and site, but it enforces no local request-count or input-character ceilings. This differs from older documentation that listed 160/day and 3,200/month (with higher configuration maxima); those figures are not enforced by the current code. The owner must explicitly resolve the cap policy before enabling the six-hour schedule. Provider quotas and billing controls remain separate. No live Gemini research request is implied by passing offline tests.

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
- The main safety workflow includes a six-hour cron trigger, but scheduled article processing is skipped unless `SIX_HOUR_AUTOMATION_ENABLED=true`. No activation variable has been set; the cron is configured but not active.
- Historical note for the December 13, 2026 revision: it recorded 160 attempts/day and 3,200/month. Those limits are not enforced by the current code. The current ledger has no local request-count or input-character ceilings; do not treat historical figures as active protections.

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

- Historical December 13 note: the then-documented request-attempt defaults were 160/day and 3,200/month. Those limits are not enforced by the current code. No Gemini request was made as part of this historical review.
- Public publishing, auto-updates, outreach, six-hour scheduling, and production WordPress writes remain disabled.
- Legal-page drafts remain non-publishable. Owner facts and review are still required before any legal page is published.
- Historical December 13 status: no merge had been performed at that point; this note does not describe the current `main` branch.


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


### 2026-12-21 audit reconciliation — current workflow and article-length controls

This addendum supersedes earlier status statements in this document where they conflict with the current `main` branch.

- The main workflow now contains the six-hour cron (`0 */6 * * *`). Scheduled article processing remains gated by the owner-controlled `SIX_HOUR_AUTOMATION_ENABLED` repository variable; the presence of a cron does not mean the schedule is active.
- As of the December 21, 2026 audit, public auto-publishing, automatic content updates, and outreach were described as hard-disabled in the main workflow. The production-publisher integration on December 25 supersedes that publishing statement; updates and outreach remain disabled.
- The active editorial policy has a 300-word minimum and tiered heading requirements. There is no editorial maximum word count; 1,200+ words is preferred when the topic and evidence justify it.
- The former 4,000-word processing ceiling described in the December 16 rebuild addendum is no longer an accurate description of the current pipeline. The writer, repair agent, and pipeline use a 100,000-character technical processing limit. This is a safety limit on input size, not an editorial word-count target.
- The 19 configured article jobs and six comparison pairs were rechecked: topic IDs are unique, required job fields are present, and every comparison pair references two configured topics.
- The Dropbox OAuth setup workflow was hardened to disable automatic HTTP redirects for authenticated requests and to attempt cleanup of one-time setup credentials even after cancellation. Regression checks were added.
- The repository's full test suite was inspected for test discovery, skipped tests, assertions, mocks, and unintended live network calls. This audit did not execute the suite; all newly added regression tests still require an actual test run.
- No WordPress staging or production write, Dropbox backup/restore, live Gemini request, or publishing action was performed during this audit.


## December 25, 2026 — 120-article monthly capacity work in progress

A coordinated branch `feature/monthly-120-article-capacity` raises the bounded article queue capacity and planning target from 100/35 to 120 entries, and raises the queue JSON byte ceiling from 100 KB to 300 KB. The larger byte ceiling is necessary: the current 19-job queue averages approximately 1.45 KB per job, which projects to about 174 KB for 120 entries before formatting overhead. The changes preserve the one-job-per-six-hour-invocation behavior and the review-only queue proposal. They do not activate the schedule, call Gemini, write the active queue, create WordPress drafts, or publish. Full 120-job supply remains dependent on enough distinct ideas passing official-source verification and overlap screening. Tests and backtests are pending on this branch.


## December 26, 2026 — rolling topic discovery and queue-capacity hardening

PRs #341–#357 are merged. The four-pass keyless discovery and verification cycle remains separate from the six-hour article workflow. Pricing intent is now required in the primary keyword itself; generic cost-management/optimization, account-billing administration, and concatenated multi-result titles are rejected. The official vendor page must independently pass trusted-domain, page-relevance, hard-pricing-evidence, and three independent pricing-signal-group checks. Discovery query templates are interleaved across 143 vendor roots so a batch is not concentrated on one vendor.

The latest measured queue contains 82 unique jobs, approximately 20.5 days at four opportunities per day, with 38 additional jobs needed to reach the 120-job reserve. The observed seven additions in one replenishment run are not a stable-yield guarantee; at four runs per week they would only equal weekly consumption. Continue building a reserve and measuring repeat-cycle yield.

The 90-day offline supply simulation includes the earlier seven-addition case and the latest five-addition yield from a starting queue of 87. It is a queue-supply backtest, not a full article-generation integration test. A complete 30-day integrated article-pipeline backtest and separately approved staging-draft validation remain outstanding. `SIX_HOUR_AUTOMATION_ENABLED`, Gemini article execution, WordPress drafts, public publishing, automatic updates, and outreach remain disabled. PR #347's automated, adaptive-research, and safety checks passed before merge; its post-merge automated tests, safety checks, and source-review package also passed.


## December 27, 2026 — controlled live Gemini rehearsal #112

A single owner-approved run of the isolated article pipeline smoke test was dispatched from `main` on commit `0cbc8b703458d6b22c60d0cdbfab6ed7e034702c`. [Run #112](https://github.com/bigdog6998/saas-pricing-lab-automation-v2/actions/runs/52065133714) completed with a quality-review failure; this is not a passing live rehearsal.

- The offline safety test suite passed before any live Gemini requests. The existing Gemini usage ledger was restored and preserved; it was not initialized or reset.
- Live research and article drafting completed. Research retained 3 verified sources across 3 publisher domains, including 2 non-vendor domains. The configured hard minimum was met, but the discovery target was not: 3 grounded searches produced 25 rejected candidates, all through the `vertexaisearch.cloud.google.com` search-platform host, which the current publisher-URL validator correctly did not accept as direct publisher pages.
- The article contained 2,331 words and 53 audited sentences. The final independent evidence audit reported 39 supported sentences, 13 non-factual sentences, and one failure: `factual_claim_mislabeled_non_factual` at article sentence 53 (audit record 18). The fact-checker and citation-integrity assistant blocked approval. Source, pricing, SEO, compliance, and security assistants passed; editorial returned advisory review.
- The correction-only repair stage ran twice. One patch in the first pass was rejected because its original text did not belong to the numbered actionable sentence; 10 other patches were accepted. The final independent audit still found the one classification failure. No quality gate was bypassed or relaxed.
- The run emitted 33 Gemini usage records. Summed provider-reported usage: 246,620 prompt tokens, 28,258 output tokens, and 295,959 reported total tokens. Article drafting took 614.2 seconds; source research took 67.0 seconds; the initial independent evidence audit took 40.8 seconds.
- The short-lived research-cache artifact and the shared Gemini usage-ledger artifact were uploaded successfully. Temporary article checkpoints and topic registry were discarded. The generated article itself was not printed into the workflow log.
- No WordPress, main-site, staging-site, Dropbox, draft, publishing, update, or outreach action occurred. All automation and publishing flags remained false.

Follow-up work is limited to diagnosing the sentence-level evidence classification/repair handoff, improving safe handling of Google's grounded-search redirect URLs without accepting search pages as publishers, and adding regression coverage for both cases. Do not weaken evidence requirements or count redirect hosts as publishers. A further paid live rehearsal requires separate owner approval; the six-hour schedule and all WordPress actions remain disabled.
