# SaaS Pricing Lab — launch-readiness review

Last reviewed: 2026-12-26

## Current superseding status — December 26, 2026

The older dated integration records below are historical snapshots. The current repository state is summarized here and in `docs/COORDINATED_PROJECT_STATUS.md`.

- The independent sentence-level evidence audit and deterministic source checks are integrated in `main`. PR #368 clarified that mocked CI verifies local control flow and response handling; it does not establish live Gemini availability or semantic research accuracy. PR #369 corrected the source-discovery and policy-threshold descriptions to match active policy version 9.
- PR #370 added a deterministic 30-day / 120-opportunity offline integration backtest through the real article pipeline. Research and writing model boundaries are mocked. This validates orchestration, checkpoints, quality gates, and storage handling, but not live research accuracy or Gemini availability.
- PR #372 extended the offline backtest to generate distinct neutral scenario markers for each synthetic article and preserve the growing prior-article corpus unchanged through the real publication-similarity check. The 120-run test therefore exercises duplicate-detection orchestration across distinct synthetic bodies. It does not establish semantic duplicate-detection quality for naturally written articles or validate live research/Gemini services. PR #372 merged as `7be0bd700e0b2757d09713e97c2e281901e94ec4`; all five PR checks passed before merge.
- Targeted article-repair behavior now has offline regression coverage for unsupported-sentence removal, evidence-backed replacement, spacing preservation, and multiple independent removals. This does not substitute for live end-to-end research and writing validation.
- PR #368 merged as `c92c38beb71297539236618de91395cd38de39bb`; PR #369 refreshed evidence and launch-readiness documentation; PR #370 merged as `7d88eeeffa38ead8ab0efb93d57a445ddf4f6f64`.
- PR #370 also externalizes bulky quality, sentence-level evidence, and source-quality reports into the existing integrity-checked per-topic content store. The 5 MB progress-metadata file limit and 500 KB per-topic content-record limit were not increased. Progress-store restoration and metadata-loader behavior are covered by tests.
- PR #370 pre-merge and post-merge validation passed: 1,699 tests passed, 3 skipped; safety checks and manual source-review package passed. Production-connection verification was skipped intentionally.
- The separate keyless topic discovery/replenishment schedule is active daily at 04:23 UTC. It does not call Gemini, execute article jobs, or contact WordPress. The six-hour article workflow remains disabled unless `SIX_HOUR_AUTOMATION_ENABLED=true`. The article workflow's `Run safe starter` step has a 300-minute timeout, followed by a 330-minute job-level timeout. This leaves up to 30 minutes for always-run recovery and artifact steps before the next six-hour schedule slot. A timed-out run fails closed; recovery depends on the durable checkpoints/artifacts successfully saved by those follow-up steps. This is an execution bound, not a guarantee that an article completes within one slot.
- Current documented queue snapshot: 87 visible jobs, with 83 eligible after strict primary-keyword revalidation; this is below the 120-job reserve target and requires fresh measurement before activation.
- Gemini article generation, staging draft writes, public publishing, automatic updates, and outreach remain disabled. No live Gemini rehearsal is implied by CI results.
- The Gemini usage ledger now enforces global and per-site UTC limits: 100 request attempts/day, 3,100/month, 2,500,000 input characters/request, 8,000,000/day, and 248,000,000/month. These are sized from an estimated 20 attempts and 1.6 million input characters per article run, four runs/day, plus 25% headroom. They count retries/fallbacks; rejected reservations fail before network I/O and do not modify the ledger. Character/request counts are not provider-billed tokens or dollar charges; actual Google quotas and billing must still be monitored.
- Remaining release gates include a separately approved controlled live Gemini research/writing rehearsal, a live 30-day article-run backtest using the real external research/writing services (the offline 120-run integration test is not a substitute), staging-draft validation, current backup/recovery verification, and explicit owner authorization for each activation permission.

No production website access or WordPress action was performed for this review. Keep all publishing and article-execution permissions disabled until the outstanding gates are completed and separately approved.


Last reviewed: 2026-12-16

## Current integration status — December 16, 2026

Current `main` baseline: `1d135c916aeac8b04a5bddbbd5a28c765df5634a`.

- PR #134 (adaptive source discovery) and PR #135 (publisher-date freshness signals) are merged. Publisher dates remain unverified metadata signals; stale/future signals on pricing pages cause review and recent metadata never proves current pricing.
- PR #136 (six-hour runner wiring) is merged. The cron is configured as `0 */6 * * *` UTC, but the scheduled job is skipped unless the owner explicitly sets `SIX_HOUR_AUTOMATION_ENABLED=true`.
- Manual article processing requires `confirm_automation_run=true` on `main`; it cannot be combined with first-run state or Gemini-budget initialization.
- PR #137 refreshed the project and owner activation documentation.
- PR #138 hardened publisher identity and source diversity: unknown domains are unclassified, approved fetch domains are separate from vendor identity, and cached/checkpoint role labels are recomputed. The 19 queued jobs explicitly declare vendor domains.
- PR #138 passed 959 automated tests, Adaptive research tests, Combined article pipeline validation, and Safety check. Post-merge main Automated tests and Safety check both passed on commit `1d135c916aeac8b04a5bddbbd5a28c765df5634a`.
- Gemini and optional staging WordPress credentials are withheld from pull-request jobs. The workflow fixes WordPress draft writes to staging and keeps public auto-publishing, updates, and outreach disabled.
- No live Gemini test, WordPress write, public publishing, update, outreach, or schedule activation was performed by these changes.
  
Repository: `bigdog6998/saas-pricing-lab-automation-v2`  
Integrated baseline: PR #24, PR #72, and coordinated reliability PR #73 are merged into `main`.

This is an engineering readiness record, not permission to activate automation.
This document is a historical engineering record and must be refreshed when new code is integrated.

**Current superseding note — 2026-12-25:** PR #295 added the isolated production publisher,
PR #296 added its runner-gate regression test, and PR #299 added a separate unchecked-by-default
`confirm_production_publish` approval. Production publishing is available only on a manual
`workflow_dispatch` run on `main` when both `confirm_automation_run=true` and
`confirm_production_publish=true` are supplied in that same run, both repository variables
`ALLOW_AUTOPUBLISH=true` and `ALLOW_PRODUCTION_PUBLISHING=true` are enabled, and protected
production credentials are present. Scheduled runs cannot publish publicly. The staging
draft client remains staging-only. Automatic production updates and outreach remain
disabled/not implemented. No live post was created by these changes.

**Current superseding note — 2026-12-25:** The shared Gemini ledger records attempted requests and input characters for monitoring only; the current code enforces no local daily/monthly request-count or input-character caps. Older references to 160 requests/day and 3,200/month describe an earlier baseline and are not active safeguards. The owner must choose and implement a cap policy before enabling scheduled automation. See `SHARED_GEMINI_BUDGET.md` and `OWNER_FINAL_ACTION_PACKET.md`.
No scheduled article generation, Gemini request, WordPress write, public publishing,
site update, or outreach is authorized by this document.

## Historical integration status — December 13, 2026

This document's 18-safeguard table and 707-test baseline describe the previously merged
`main` branch. They are not validation evidence for the newer draft integration PR #106.

- PR #106 remains open, draft, and unmerged.
- PR #106 adds WordPress core sitemap handling, main-branch-only shared recovery guards,
  a staging-only WordPress client boundary, dependency update proposals, owner handoff
  documentation, editorial policy, queue-wide topic overlap screening, and symlink-safe
  Dropbox restore destinations.
- The earlier 822-test / 257-quality-test / 27-recovery-test green results apply only to
  the pre-queue-overlap, pre-symlink-hardening source revision.
- Later GitHub Actions runs for the newer PR revision are reported as failed, but the
  available integration returned no downloadable job logs/step details. Treat the newer
  code as unvalidated until the failure cause is identified and all required checks pass.
- The current integration candidate does not authorize a six-hour schedule, Gemini API
  test, Dropbox operation, WordPress write, publishing, automatic update, or outreach.
- Historical note for the December 13, 2026 revision: that revision documented 160 attempts per UTC day and 3,200 per UTC month. Those limits are not enforced by the current code; see the superseding note above.

Use `docs/COORDINATED_PROJECT_STATUS.md` and `docs/OWNER_FINAL_ACTION_PACKET.md`
for the current integrated work summary and owner-only gates.


## Eighteen safeguards reviewed

| # | Safeguard | Current state |
|---:|---|---|
| 1 | Exact duplicate topic IDs and titles are rejected before research. | Implemented; automated tests pass. |
| 2 | Likely title overlap with previously registered topics is flagged for review before research. | Implemented; conservative screening, not proof of duplication. |
| 3 | Public WordPress posts and pages are inventoried through unauthenticated read-only requests. | Implemented; published content only. |
| 4 | WordPress inventory failures stop the article pipeline rather than allowing blind generation. | Implemented; fail-closed behavior is tested. |
| 5 | Published WordPress titles and available article text participate in duplicate and similarity checks. | Implemented; private drafts are not visible to the public API. |
| 6 | Research URLs are restricted to HTTPS and explicitly approved vendor domains. | Implemented; job validation and source checks are tested. |
| 7 | Multi-source research records retain source URLs, source content, and verification timestamps. | Implemented; checkpoint validation checks the requested source set. |
| 8 | Unsupported numerical claims and other evidence problems can block an article. | Implemented; quality-rejection tests pass. |
| 9 | Gemini transient errors use bounded retries and a fallback model, with secret-safe diagnostics. | Implemented and simulated; live Gemini service availability remains unresolved after the observed HTTP 503. |
| 10 | Research and article checkpoints are validated before reuse so interrupted work can resume. | Implemented; recovery behavior is covered by simulated tests. |
| 11 | Failure checkpoints store limited diagnostic metadata instead of raw exception text. | Implemented; diagnostics avoid source text, drafts, and credentials. |
| 12 | Large progress records use content-addressed files with SHA-256 verification and atomic writes. | Implemented; integrity checks are part of diagnostics. |
| 13 | GitHub progress artifacts are restored before work; missing expected state does not silently initialize an empty history. | Implemented in the current safety workflow. |
| 14 | Dropbox backups are compressed, bounded, manifest-checked, hash-verified, and restored only after verification. | Implemented; isolated restore and streaming-download tests pass. |
| 15 | Dropbox snapshots older than the restored GitHub artifact are ignored to prevent recovery rollback. | Implemented in PR #24; regression tests added and current GitHub checks pass. |
| 16 | Production duplicate inventory is independent of the staging WordPress draft destination. | Implemented with `WP_INVENTORY_URL` defaulting to production; staging/production separation test passes. |
| 17 | Failed article runs preserve valid checkpoints in Dropbox and GitHub artifacts, and recovery falls back to older valid artifacts. | Implemented in the safety workflow; static regression tests and current GitHub checks pass. |
| 18 | Gemini usage history is required before a request; missing or empty ledgers fail closed. | Implemented and unit-tested. The smoke-test workflow is the only current workflow configured with the Gemini API key; this is not yet a shared production-wide budget service. |

## Current validation result

PR #73 was merged into `main` on 2026-12-13 (merge commit `aabef2b4db84eefb8cfaac7596d77b8d14470439`). Validation of the reviewed PR head completed before merge:

- Full automated test suite: **707 passed**.
- Safety check: passed; it reported that no website actions were performed.
- Combined offline quality/recovery validation: **246 quality-gate tests** and **27 retry/recovery tests** passed.
- After merge, the `push` workflows on the merge commit both completed successfully: Automated tests (run 49112975715) and Safety check (run 49112975660).
- Historical December 13 validation recorded request-count defaults of 160/day and 3,200/month. These are not enforced by the current code and must not be treated as current protections.
- No live Gemini API request, Dropbox operation, WordPress request/write, public publishing, outreach, or schedule activation was performed by this merge or its checks.

These results validate the automated tests and safety workflows only. They do not prove live Gemini availability, full WordPress integration, AdSense eligibility, legal compliance, or production readiness.

## Historical remaining launch gates — December 13 baseline

The checklist below records an older integration snapshot. Use the December 26 superseding status at the top of this document and `docs/COORDINATED_PROJECT_STATUS.md` for current release state; do not treat this historical list as the current workflow description.

1. PR #73 has been reviewed and merged. Any future code change still requires normal review and checks.
2. Design and test a separate six-hour workflow. The current normal workflow is push/manual only and does not provide the requested scheduled article generation.
3. Keep any future schedule disabled by default until the owner explicitly approves activation.
4. Confirm the Gemini service is available with a separately authorized controlled test; do not spend API funds or dispatch a live test without fresh approval.
5. Verify WordPress configuration, public content, private drafts, and any required connection credentials without exposing secrets in chat.
6. Review the existing Privacy Policy draft in the WordPress dashboard; the public inventory cannot see it and must not recreate it.
7. Verify actual plugins, cookies/storage, comments, analytics, advertising tags, consent tooling, embeds, hosting data practices, retention, and jurisdiction before finalizing legal pages.
8. Have the owner review legal-page drafts and provide missing facts; generated drafts are not publishable as-is.
9. Confirm AdSense approval and actual implementation before describing advertising as active.
10. Run a final isolated end-to-end rehearsal with publishing, updating, and outreach disabled.
11. Only after separate approval, configure the intended WordPress handoff and the six-hour schedule. Public auto-publishing is not currently implemented.

## Activation defaults

The intended safe defaults remain:

- `AUTOMATION_ENABLED=false`
- `ALLOW_WORDPRESS_DRAFTS=false`
- `ALLOW_AUTOPUBLISH=false`
- `ALLOW_AUTOUPDATE=false`
- `ALLOW_OUTREACH=false`

Do not change these defaults or add a live schedule as part of routine code review.


## Evidence-first research gate — integrated, live validation pending

The independent sentence-level evidence audit and deterministic source checks are integrated in the current `main` codebase. Every article prose sentence must be accounted for; supported verdicts must identify fetched source material and exact quotation text; unsupported, uncertain, malformed, uncited, or incomplete results fail closed. The audit adds a Gemini verification request and therefore increases API usage per article.

Pull-request CI exercises model-facing stages with deterministic mocked responses. These tests validate local control flow and response handling; they do not establish live Gemini availability or semantic accuracy. A controlled live Gemini research-and-writing rehearsal remains a separate release gate requiring explicit owner approval and budget use.

This safeguard is not a truth guarantee: source pages can be inaccurate, ambiguous, incomplete, or outdated, and semantic interpretation still involves model judgment. Exact quotation presence proves that words occur in fetched source text, not that they support the complete claim. Publishing, updating, outreach, and scheduled execution remain separately permissioned.


## Coordinated reliability project — December 13, 2026

Validated corrected PR #73 head `1a370b3df6734e5fe1c5f39875b0b85f7a05ca99`:
- Full automated test suite: **707 passed** (run 49111821913; 2.89 seconds).
- Safety check: passed (run 49111821942).
- Combined offline validation: quality-gate rejection passed (246 tests) and temporary-error recovery/fail-safe passed (27 tests) (run 49111821904).
- Historical December 13 validation recorded 160/day and 3,200/month request-budget defaults. Those limits are not enforced by the current code; no current local request-count or input-character cap is active.
- These checks used automated/offline validation only. No live Gemini API request, Dropbox operation, WordPress request/write, draft creation, public publishing, outreach, or schedule activation occurred.

PR #73 is merged into `main`. Both post-merge workflows passed. All website and publishing permissions remain disabled.
