# SaaS Pricing Lab — launch-readiness review

Last reviewed: 2026-12-10  
Repository: `bigdog6998/saas-pricing-lab-automation-v2`  
Working pull request: [#24](https://github.com/bigdog6998/saas-pricing-lab-automation-v2/pull/24)

This is an engineering readiness record, not permission to activate automation.
The pull request must remain unmerged until the owner reviews and approves it.
No scheduled article generation, Gemini request, WordPress write, public publishing,
site update, or outreach is authorized by this document.

## Seventeen safeguards reviewed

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
| 15 | Dropbox snapshots older than the restored GitHub artifact are ignored to prevent recovery rollback. | Implemented in PR #24; regression tests added and current GitHub checks pass. |\n| 16 | Production duplicate inventory is independent of the staging WordPress draft destination. | Implemented with `WP_INVENTORY_URL` defaulting to production; staging/production separation test passes. |\n| 17 | Failed article runs preserve valid checkpoints in Dropbox and GitHub artifacts, and recovery falls back to older valid artifacts. | Implemented in the safety workflow; static regression tests and current GitHub checks pass. |

## Current validation result

For the latest PR head, commit `3e4cab50cc6088da4067755b530da755a9a7345d`:

- Automated tests (run 48663527912): passed.
- Safety check (run 48663527930): passed.
- Combined quality/recovery validation (run 48663527747): passed.
- The isolated Gemini job was skipped for pull-request events; no live Gemini request was made by these checks.

These results validate the current automated checks only. They do not prove live Gemini availability,
AdSense eligibility, legal compliance, WordPress publishing readiness, or six-hour production operation.

## Remaining launch gates

1. Owner reviews and explicitly approves PR #24 before any merge.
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


## Evidence-first research gate (under test)

A new independent sentence-level evidence audit is being added before topic
registration. It requires exact quotations that appear in the fetched source
text, verifies source identity and complete sentence coverage, and blocks
unsupported or uncertain claims. This adds a Gemini verification request and
therefore increases API usage per article. The auditor is mocked in CI; a live
Gemini verification run requires separate approval.

This safeguard is not a truth guarantee: source pages can be inaccurate or
outdated, and semantic interpretation still involves model judgment. No article
is approved merely because the model says it is supported; local checks verify
the quotation and URL. The feature remains unmerged and does not change the
publishing, updating, outreach, or scheduling permissions.
