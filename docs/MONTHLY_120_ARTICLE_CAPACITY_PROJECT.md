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

Status: the keyless cycle is scheduled daily at 04:23 UTC. Each run has four discovery passes (32 queries and up to 256 raw result slots) and four verification passes (up to 120 ideas). At seven runs per week, theoretical ceilings are 224 queries, 1,792 raw result slots, and 840 verification checks. These are capacity ceilings, not guaranteed yields. Live cycle #21 completed all four passes: 20 of 32 queries succeeded, yielding 96 usable results; 28 ideas passed discovery conversion, 72 were rejected by the early pricing-intent filter, and 20 new ideas entered the catalogue. Verification checked 20 ideas: 14 passed and six remained awaiting sources. The cycle is keyless and made no paid model calls, executed no article jobs, and performed no WordPress action.

### 2. Thirty-day supply and queue capacity

- Capacity target: 120 validated jobs.
- Hard queue limit: 120 jobs.
- Queue JSON limit: 300 KB, based on the current 19-job queue averaging about 1.45 KB per job and an estimated 174 KB for 120 jobs before formatting overhead.
- Reject duplicates, active topic overlap, existing registry entries, and topics with progress.
- Do not manufacture jobs to fill the target. If fewer than 120 ideas pass source and overlap checks, report the shortfall and continue discovery.
- Acceptance: a 120-entry valid queue can be parsed; 121 entries are rejected; proposal generation does not write the active queue.

Status: the latest measured queue contains 87 unique jobs, 33 short of the 120-job reserve, or about 21.75 days at four article opportunities per day. Cycle #21 added five jobs from its verified candidates. The builder produced 96 candidate jobs, but 91 were held by existing queue/progress, duplicate, registry, or overlap checks. Five additions per daily cycle across seven weekly cycles can supply up to 35 jobs/week against 28 consumed, leaving a seven-job weekly gross buffer before queue-cap and eligibility effects. PR #355 subsequently tightened eligibility to require pricing intent in the primary keyword; the current 87-job queue has not yet been re-evaluated under that stricter rule; the conservative test baseline is 83 eligible jobs. The next replenishment cycle must prune newly ineligible jobs and admit only verified replacements. A direct audit against the exact strict primary-keyword policy found four current queue entries that fail the rule; the exact post-replenishment queue count depends on which distinct verified replacements remain eligible. The daily schedule must demonstrate sustained accepted yield above 28 additions per week after strict revalidation, without bypassing evidence or duplicate gates.

### 3. Six-hour workload scheduling

- The existing main workflow has a six-hour cron (0 */6 * * *) and processes at most one unfinished job per invocation.
- The cron remains gated by the owner-controlled SIX_HOUR_AUTOMATION_ENABLED variable.
- Four opportunities per day do not guarantee four completed articles: empty supply, source holds, provider outages, failed quality checks, and delayed GitHub schedules can reduce output.
- Preserve concurrency protection and checkpoint/backup behavior.
- Acceptance: simulated four-run daily cycles process distinct eligible jobs without duplicates, overlap, lost checkpoints, or bypassing quality gates.

Status: the six-hour cadence and activation gate exist, but live article execution remains disabled. Discovery/replenishment is scheduled separately once per day. No article jobs were executed during the latest live cycles.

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

Status: article production is not activated. PRs #341–#357 now include the four-pass keyless cycle, strict primary-keyword pricing intent, independent page-level pricing evidence, cross-vendor interleaving of search templates, rejection of concatenated search-result titles, and a 90-day supply backtest. The latest five-addition cycle does not sustain four articles per day. The dedicated queue-replenishment variable is enabled, but `SIX_HOUR_AUTOMATION_ENABLED`, Gemini article execution, WordPress drafts, autopublishing, updates, and outreach remain disabled.

## Latest merged implementation

- PR #360 merged the daily 04:23 UTC schedule: four discovery and four verification passes per cycle; seven cycles per week. Its daily five-addition 90-day backtest passed the automated, adaptive-research, and safety checks.
- Strict pricing intent must appear in the primary keyword itself; generic cost-management, cost-optimization, account-billing administration, and noisy concatenated titles are rejected before queue promotion.
- The official vendor page must contain at least three independent pricing-signal groups and hard pricing evidence.
- Queue replenishment adds only audited, validated, non-overlapping ideas and preserves jobs with progress.
- The 90-day offline supply simulation includes the earlier four-times-weekly seven-addition case, the four-times-weekly five-addition stress case, and daily five-addition replenishment from a conservative 83-job starting queue after four flagged entries are excluded. It also checks break-even supply at four additions/day and failure cases at three and two additions/day.
- No article execution, paid model calls, WordPress writes, or publication is performed by these discovery and offline backtest steps.

## Release rule

A green unit-test suite is necessary but not sufficient. Do not mark the project complete until the 30-day backtest, full CI, safety checks, source-supply assessment, recovery review, and owner activation gates have all been recorded.
