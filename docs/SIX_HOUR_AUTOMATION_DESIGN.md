# Six-hour article workflow — implementation and activation design

Status: the six-hour cron is configured in `.github/workflows/main.yml`, but execution is disabled unless the owner explicitly sets `SIX_HOUR_AUTOMATION_ENABLED=true`.  
Repository: `bigdog6998/saas-pricing-lab-automation-v2`  
Current integrated baseline: PR #134 (adaptive source discovery), PR #135 (publisher-date freshness signals), PR #136 (gated six-hour workflow), and PR #138 (deterministic publisher-role and vendor-identity safeguards) are merged into `main`.

This document describes the implemented activation gates and intended operating sequence.
The cron trigger alone does not activate article processing. No repository activation
variable has been set by this change. It is not authorization to spend Gemini API funds
or create WordPress drafts.

## Intended cadence

- Desired frequency: once every six hours.
- GitHub Actions cron: `0 */6 * * *` (UTC), configured but gated.
- Scheduled job is skipped unless the owner sets the repository variable
  `SIX_HOUR_AUTOMATION_ENABLED=true`. An absent or false variable means no scheduled
  job steps run.
- A manual article-processing run requires the `confirm_automation_run` checkbox on
  the `main` branch. This approves article processing only; it does not approve public
  publishing.
- A manual live-publishing run additionally requires the separate
  `confirm_public_publishing` checkbox in the same dispatch, plus both production
  repository variables and protected production credentials. The public-publishing
  checkbox alone cannot start article processing.
- Scheduled live publishing remains separately gated by
  `SIX_HOUR_AUTOMATION_ENABLED=true` and both production repository variables.
- Article processing cannot be combined with first-run state or Gemini-budget
  initialization.
- This corresponds to four scheduled opportunities per UTC day. It is a cadence, not a
  guarantee that every run will create an article.
- The current runner handles at most one unfinished article job per invocation. An empty
  queue, an exhausted topic, a quality failure, or a provider outage must not be bypassed
  just to meet the cadence.
- GitHub scheduled workflows can be delayed during busy periods; the schedule is not an
  exact real-time timer.

## Required run sequence

1. **Activation gate** — scheduled execution must be disabled by default and require a
   dedicated owner-controlled repository variable before any Gemini or WordPress action.
   A missing variable must mean disabled.
2. **Concurrency control** — do not cancel an active run. Prevent overlapping jobs from
   changing the same progress state.
3. **Restore GitHub progress** — inspect completed non-PR runs newest first, including
   failed runs that may contain a checkpoint artifact. Download into a temporary folder,
   validate required files and diagnostics, and fall back to older valid artifacts when
   a newer run has no usable artifact.
4. **Restore Dropbox progress** — after a valid GitHub baseline is found, restore only a
   verified snapshot that is not older than that baseline. If neither recovery source
   provides complete valid state, stop without generating content.
5. **Preflight** — validate progress, topic registry, content-addressed files, queue
   schema, activation flags, and protected secrets. The main workflow passes
   `GEMINI_API_KEY` only on non-PR main-branch runs. Optional staging-draft credentials
   (`WP_USER`, `WP_APP_PASSWORD`) are also withheld from PR jobs. Keep public
   publishing, updating, and outreach hard-disabled.
6. **Production duplicate screen** — read the public production site's published posts
   and pages using unauthenticated GET requests only. Use
   `WP_INVENTORY_URL=https://saaspricinglab.com` by default. Do not let the staging
   draft destination control which site's content is checked.
7. **Research and drafting** — process no more than one selected queue item. Use only
   HTTPS official sources on the job's approved-domain list. Gemini requests use bounded
   retries and the configured fallback; transient failures preserve validated checkpoints.
8. **Quality gate** — reject weak, duplicate, stale, or unsupported work. A failed gate
   must not create a WordPress draft or mark a topic complete.
9. **Optional staging handoff** — only after a passing review and separate approval,
   use `WP_URL=https://staging.saaspricinglab.com` with the exact least-privilege
   `saas_automation` role. Reject Contributor, Administrator, and mixed-role accounts. Verify the resulting item is a private draft. Never route this handoff to
   production.
10. **Persist after success or failure** — when the restored state passed diagnostics,
    attempt a compressed, hash-verified Dropbox snapshot and upload the GitHub progress
    artifact even if article processing failed. This preserves a checkpoint for the next
    scheduled run. If one backup destination fails, still attempt the other. If both fail,
    report that recovery state may be stale and stop future work until reviewed.
11. **Run summary and alerting** — report run outcome, topic ID, stage, safe error type,
    backup status, and whether any WordPress request occurred. Never log credentials,
    raw provider exceptions, source dumps, or unpublished article text.

## Recovery expectations

- HTTP 429/5xx and transient network errors receive bounded retries with backoff.
- If primary Gemini retries are exhausted, the configured fallback is tried within its
  own bounded retry limit.
- If both models fail, the job stops safely, saves the minimal failure marker and any
  completed research/article checkpoint, and performs no WordPress write.
- The next scheduled run restores the newest valid saved state and resumes the same
  topic when its inputs still match. It must not silently restart the topic from scratch
  or create a duplicate.
- A topic that reaches the configured retry ceiling is held for manual review; it does
  not block unrelated queue items indefinitely.
- If the quality gate rejects a generated draft, it remains unpublished and is not
  handed to WordPress.

## Required activation gates

Before the owner enables the configured schedule or staging draft handoff:

- Owner reviews and explicitly approves any future code pull request before merge.
- The new recovery-persistence behavior passes all GitHub checks.
- A separately authorized, bounded Gemini availability test succeeds; the previously
  observed HTTP 503 remains unresolved and no further live test is authorized by this
  design.
- Production inventory and staging draft destination are independently configured and
  tested. The production public inventory URL is not a credential. A one-time staging end-to-end featured-image/draft verification has already passed; further staging writes require fresh approval.
- Staging WordPress credentials are stored only as GitHub Secrets and belong to a
  least-privilege account. No secret is pasted into chat or committed.
- The owner reviews the existing Privacy Policy draft and verifies the legal facts that
  are still marked as unknown. The public inventory cannot see private drafts.
- The owner separately decides whether the approved workflow may create staging drafts.
- AdSense status and actual site configuration are verified before legal disclosures
  describe advertising as active.
- A final rehearsal confirms: no public publishing, no updates, no outreach, duplicate
  detection against production, valid restore, and checkpoint persistence after a
  simulated provider failure.

## Explicitly out of scope

- Production publishing: implemented behind two independent repository-variable gates;
  it remains disabled unless both `ALLOW_AUTOPUBLISH=true` and
  `ALLOW_PRODUCTION_PUBLISHING=true` are explicitly enabled on `main` and the run is
  separately authorized. Protected production WordPress credentials are injected only
  under those same conditions. No activation is implied by this implementation.
- Automatic article updates: not implemented/disabled and not authorized.
- Backlink outreach: disabled and not authorized.
- Scheduled trigger: configured but inactive until `SIX_HOUR_AUTOMATION_ENABLED=true`.
- Additional paid Gemini tests: require fresh, explicit owner approval.
- PR merge and production activation: require separate explicit owner approval.


## Current workflow activation contract

- `SIX_HOUR_AUTOMATION_ENABLED` is an owner-controlled GitHub repository variable.
  It is intentionally not set by this code change.
- A scheduled run sets `AUTOMATION_ENABLED=true` only when that variable is exactly
  `true`. Otherwise the scheduled job is skipped.
- A manual article run on `main` requires `confirm_automation_run=true`.
  Public publishing in that manual run additionally requires
  `confirm_public_publishing=true`; both production repository variables and the
  protected production credentials are also required.
- First-run state initialization and Gemini-budget initialization must be separate
  manual operations; they cannot be combined with an article-processing run.
- `GEMINI_API_KEY` is injected only on non-PR main-branch runs and is checked before
  any article-processing step.
- WordPress handoff is always fixed to `https://staging.saaspricinglab.com`.
  The production inventory URL remains `https://saaspricinglab.com`.
- `ALLOW_WORDPRESS_DRAFTS` is false unless the owner separately sets the
  `ALLOW_WORDPRESS_DRAFTS` repository variable. If enabled, both protected WordPress
  credentials are required before Gemini processing begins.
- `ALLOW_AUTOPUBLISH` and `ALLOW_PRODUCTION_PUBLISHING` are both derived from
  owner-controlled repository variables and remain false unless both are exactly `true`
  on an authorized main-branch article run. Production credentials are withheld unless
  the same conditions are met. `ALLOW_AUTOUPDATE` and `ALLOW_OUTREACH` remain hard-coded
  false; those capabilities are not part of this publisher.
- Pull-request jobs receive no Gemini or WordPress credentials.
