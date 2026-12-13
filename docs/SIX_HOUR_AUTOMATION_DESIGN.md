# Six-hour article workflow — implementation and activation design

Status: design only; no schedule is configured or enabled.  
Repository: `bigdog6998/saas-pricing-lab-automation-v2`  
Integrated baseline: PR #24 and PR #72 are merged; coordinated reliability work is tracked in [PR #73](https://github.com/bigdog6998/saas-pricing-lab-automation-v2/pull/73).

This document describes the intended operating sequence. It is not authorization to merge,
spend Gemini API funds, create WordPress drafts, or activate a scheduled workflow.

## Intended cadence

- Desired frequency: once every six hours.
- Proposed GitHub Actions cron: `0 */6 * * *` (UTC).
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
   schema, activation flags, and protected secrets. Keep public publishing, updating,
   and outreach disabled.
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

Before a real schedule is added or enabled:

- Owner reviews and explicitly approves any pending code pull request before merge.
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

- Public auto-publishing: not implemented.
- Automatic article updates: disabled and not authorized.
- Backlink outreach: disabled and not authorized.
- Live scheduled article generation: not configured.
- Additional paid Gemini tests: require fresh, explicit owner approval.
- PR merge and production activation: require separate explicit owner approval.
