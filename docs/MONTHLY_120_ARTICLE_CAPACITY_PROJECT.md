# Monthly 120-article capacity project

Status: coordinated implementation in progress. This document separates planning capacity from proven article output.

## Target

Plan for 120 distinct article jobs over 30 days, corresponding to four six-hour opportunities per day. The target is a planning buffer, not a promise that 120 articles will be written or pass review. Each article must independently pass source, duplicate, editorial, factual, and quality checks.

## Five integrated phases

### 1. Continuous topic discovery and editorial planning

- Maintain a rotating, persistent catalogue of topic ideas.
- Keep search results explicitly unverified until trusted official vendor pages are fetched and validated.
- Prioritize new/unverified ideas; use cooldowns for recent failures and successful checks.
- Keep discovery bounded, keyless, and separate from article generation.
- Acceptance: discovery cursor and audit history persist safely; duplicates and community/forum sources cannot be treated as authoritative.

Status: the keyless cycle runs four times per week (Monday, Wednesday, Friday, and Saturday at 04:23 UTC) and remains manually triggerable. The 208 curated vendor/product seeds across 26 categories expand into 1,350 unique domain-scoped buyer-intent searches. Each run has six discovery passes (48 queries, up to 384 raw result slots) and six verification passes (up to 180 ideas). At four runs per week, the theoretical ceilings are 192 queries, 1,536 raw result slots, and 720 verification checks. These are capacity ceilings, not guaranteed yields. Partial provider failures are tolerated when at least one pass succeeds; a total outage fails closed. The queue-apply gate is enabled, but PR #340 adds a stricter pricing-intent and page-level evidence gate before any catalogue-backed idea can become or remain a job. No Gemini calls, article execution, or WordPress actions occur in this discovery cycle.

### 2. Thirty-day supply and queue capacity

- Capacity target: 120 validated jobs.
- Hard queue limit: 120 jobs.
- Queue JSON limit: 300 KB, based on the current 19-job queue averaging about 1.45 KB per job and an estimated 174 KB for 120 jobs before formatting overhead.
- Reject duplicates, active topic overlap, existing registry entries, and topics with progress.
- Do not manufacture jobs to fill the target. If fewer than 120 ideas pass source and overlap checks, report the shortfall and continue discovery.
- Acceptance: a 120-entry valid queue can be parsed; 121 entries are rejected; proposal generation does not write the active queue.

Status: the active queue reached 120 jobs after manual replenishment cycle #17. The catalogue currently contains 852 ideas, with 179 marked validated before the stricter PR #340 recheck. A quality audit found that some catalogue-backed jobs had general vendor topics rather than explicit pricing topics. Therefore 120 is the pre-audit queue count, not yet a quality-certified 120-job reserve. PR #340 revalidates title/keyword intent and page-level pricing evidence, then prunes invalid catalogue-backed jobs while preserving original curated jobs and progress history. The queue must be remeasured after that audit.

### 3. Six-hour workload scheduling

- The existing main workflow has a six-hour cron (0 */6 * * *) and processes at most one unfinished job per invocation.
- The cron remains gated by the owner-controlled SIX_HOUR_AUTOMATION_ENABLED variable.
- Four opportunities per day do not guarantee four completed articles: empty supply, source holds, provider outages, failed quality checks, and delayed GitHub schedules can reduce output.
- Preserve concurrency protection and checkpoint/backup behavior.
- Acceptance: simulated four-run daily cycles process distinct eligible jobs without duplicates, overlap, lost checkpoints, or bypassing quality gates.

Status: the four-times-weekly topic replenishment schedule is active, but the separate six-hour article schedule remains disabled. No article jobs have been executed during discovery/replenishment work. The article workflow still requires its own owner-controlled gate and all separate Gemini/WordPress safety approvals.

### 4. End-to-end tests and backtests

Run offline tests and deterministic backtests together before any live activation:

- 120-job queue parsing and hard-cap rejection.
- 30-day queue-consumption simulation at four opportunities per day.
- Empty queue, low validated supply, duplicate topic, and overlap scenarios.
- Failed research, provider timeout, retry exhaustion, quality rejection, and recovery from checkpoints.
- Repeated scheduled invocations and concurrency/duplicate protections.
- Confirm no Gemini calls, WordPress writes, or publishing in offline/backtests.
- Any live Gemini test requires a separate explicit approval because it can incur charges.

Acceptance: all automated and safety workflows pass; backtest outputs show the actual completion rate and explain every skipped/held opportunity.

### 5. Final safety validation and controlled activation

- Keep AUTOMATION_ENABLED, ALLOW_WORDPRESS_DRAFTS, and production publishing disabled unless separately approved.
- Keep ALLOW_AUTOPUBLISH, ALLOW_AUTOUPDATE, and ALLOW_OUTREACH false.
- Do not enable the six-hour repository variable as part of code preparation.
- Require a current verified recovery baseline and separate owner decisions for Gemini spending and staging draft creation.
- Acceptance: a documented owner approval packet states exactly which gates are enabled; no production publishing is enabled by implication.

Status: article production is not activated. PRs #320–#339 merged capacity, rolling discovery, query expansion, vendor-domain verification, job-board filtering, six-pass discovery, four-times-weekly replenishment, and a 90-day supply backtest. The dedicated queue-replenishment variable is enabled. `SIX_HOUR_AUTOMATION_ENABLED`, Gemini article execution, WordPress drafts, autopublishing, updates, and outreach remain disabled. Queue preparation does not generate articles or contact WordPress.

## Current branch change

Branch: fix/strict-pricing-evidence-and-queue-quality-gate

- Require explicit pricing intent in each idea title or primary keyword.
- Require at least three distinct pricing signals plus hard pricing evidence from the fetched official vendor page.
- Reject community, marketplace, user-generated showcase, job, application, and standalone tool pages as pricing evidence.
- Repeat the pricing-intent gate in the article-job builder so generic vendor articles cannot be converted into pricing articles by appending a generic title suffix.
- Bump the source-role policy version to 7 so existing catalogue ideas are reverified.
- Prune catalogue-backed active queue jobs that no longer pass current validation, while preserving original curated jobs and progress history.
- Keep the queue nonempty-write guard; if no valid jobs remain and no verified replacements exist, retain the old file and explicitly report the blocked prune.
- No article jobs are executed, no Gemini calls are made, and no WordPress action is performed by this change.

## Release rule

A green unit-test suite is necessary but not sufficient. Do not mark the project complete until the 30-day backtest, full CI, safety checks, source-supply assessment, recovery review, and owner activation gates have all been recorded.
