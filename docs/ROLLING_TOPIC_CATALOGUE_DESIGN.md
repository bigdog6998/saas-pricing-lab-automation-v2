# Rolling SaaS topic-idea catalogue

Status: continuous validated-idea fill is implemented in the full rolling workflow. It builds a persistent catalogue and verifies official vendor pricing sources; it does not create article jobs or publish content.

## What is implemented

1. **Prompt taxonomy** — `config/topic_idea_seeds.json` contains 15 SaaS topic families with multiple search directions. The prompts are search instructions, not approved article jobs or evidence.
2. **Bounded live discovery** — `scripts/discover_topic_ideas.py` uses the keyless `ddgs` search provider. Each pass rotates through up to eight queries and records no more than 30 result records.
3. **Persistent catalogue** — `data/topic_ideas.json` stores proposed ideas with stable IDs, category, discovery date, candidate URLs, and an explicit unverified status. Duplicate title, keyword, ID, and canonical-URL fingerprints are screened before additions.
4. **Persistent cursor** — `data/topic_idea_discovery_state.json` stores the next query position. The cursor advances only for queries actually attempted, so a result cap cannot skip unsearched queries.
5. **Append-only audit trail** — `data/topic_idea_audit.json` stores hash-chained discovery and failure events. The log is verified when read and rejects a broken chain.
6. **Manual workflow** — `.github/workflows/rolling-topic-discovery.yml` runs only on `workflow_dispatch`. A deliberate run searches, saves the catalogue/audit/cursor, and commits changed state to `main`.

## Idea lifecycle and queue safety

The repository also contains deterministic helpers for the next stages:

- `src/topic_idea_verification.py` fetches candidate pages through the existing safe HTML fetcher, checks that redirects stay under a separately trusted vendor root, and requires pricing-related page content. A search result cannot nominate its own trusted vendor root.
- `src/topic_idea_lifecycle.py` enforces allowed status transitions and requires a matching passed source-validation report before an idea can become validated.
- `src/topic_idea_promotion.py` combines a verification report with a separately supplied trusted vendor-domain mapping, builds a job using the existing article-job schema, and submits it to the bounded duplicate/progress-aware queue planner.
- `src/topic_queue_replenishment.py` proposes a queue of no more than 120 validated jobs and rejects duplicates, topic overlaps, existing progress, and existing registry entries.

These verification and promotion helpers are deterministic building blocks. The separate discovery workflow still stops at inert proposed ideas. The continuous full-cycle workflow repeats discovery and trusted-vendor verification in bounded batches, persisting only the catalogue, audit log, and discovery cursor. It does not prepare or write the active article queue.

## Operating the discovery catalogue

- Run **Actions → Rolling topic idea discovery → Run workflow** when an owner-approved discovery pass is wanted.
- Each run explores the next rotating batch; later runs continue from the saved cursor.
- Search failures are logged and do not create validated ideas. The cursor moves past attempted queries and will revisit the query family when the rotation wraps.
- The catalogue and audit log are bounded by schema/file-size limits. Malformed state, unsafe URLs, and broken audit hashes fail closed.
- The runner uses no Gemini calls, no paid model calls, no WordPress calls, and no article-writer calls.
- The full-cycle workflow runs continuously in one bounded GitHub Actions session, pauses 60 seconds between batches, and uses a five-minute scheduled continuation trigger so saved progress resumes after the hosted-runner time limit.

## Throughput and publishing reality

An ongoing idea catalogue helps prevent the finite initial topic list from running dry, but it does not guarantee a fixed number of finished articles per day. Every candidate still needs relevant official evidence, duplicate screening, and the existing article pipeline's research, writing, repair, and quality gates. The current article runner still processes at most one job per invocation. Four six-hour opportunities are not a promise of four completed articles.


## Full manual discovery-to-proposal cycle

- Run **Actions → Full rolling topic discovery and queue proposal → Run workflow** to start or resume the continuous validated-idea fill.
- Each batch runs four keyless discovery passes and four official vendor-page verification passes.
- Each batch performs up to 32 rotating discovery queries and four bounded verification passes (up to 200 candidate checks). It waits 60 seconds between batches and stops once 1,000 ideas have validated or previously validated status. A hosted runner has a finite maximum runtime, so each run exits before that limit and the five-minute schedule resumes from the committed cursor. Search results remain unverified until they pass the existing curated vendor-root, official-page, and pricing-content checks.
- Unverified candidates are prioritized ahead of already validated ideas. Failed/held checks retain a seven-day retry cooldown; successful validations are rechecked after 30 days. Saved community/forum URLs bypass the cooldown and are rechecked immediately.
- Every batch saves catalogue, append-only audit, and cursor state and uploads a report. The workflow never writes `config/article_jobs.json`, changes the active article queue, executes article jobs, calls Gemini, contacts WordPress, or publishes.
- The full-cycle workflow has a five-minute continuation schedule and a 1,000 validated-idea target. It remains separate from article execution and performs no paid-model calls, WordPress actions, or publishing.

## Current verification and queue-proposal result

This is the recorded result from the preceding single-pass review, not a fresh result from the newly expanded two-pass workflow. At that point the catalogue contained 60 ideas: 13 passed official vendor-source verification and 47 remained in source review. The review-only queue proposal found 10 distinct additions to the existing 19-job queue, for a proposed total of 29 against the historical 35-job planning target. Three other candidates were held for duplicate-title or active-topic-overlap reasons. The active queue was unchanged. The earlier two-pass version completed a live cycle on 2026-12-26, but one discovery pass returned no usable results across all five engines; the workflow correctly marked the run failed while preserving successful catalogue and audit updates. The current four-pass version with bounded hostname fallback is awaiting CI and a fresh live run.

The planning target is now 120 queue entries (30 days × four six-hour opportunities). The hard queue cap is 120 and the bounded queue-file limit is 300 KB, sized from the current job schema so a full 120-entry proposal can fit. This is a planning capacity only: entries still require verified official evidence, duplicate screening, and successful article quality checks. The proposal remains review-only; it does not modify the active queue.

## Safety boundaries

- Discovery is separate from article generation and publishing.
- The article schedule remains separate and disabled.
- The separate lightweight rolling-discovery workflow remains manual-only; the full discovery and verification cycle uses a five-minute continuation schedule and never replenishes the active queue.
- No Gemini or other paid model call is made by discovery.
- No WordPress draft, live post, or site change is made.
- No article queue, progress checkpoint, research cache, usage ledger, or existing article content is modified by discovery.
- Site registry automation and publishing flags remain false.
- Any future changes to verification/promotion gates, live queue writes, scheduled article execution, or publishing require separate review and explicit approval. The daily keyless cycle does not authorize article generation or publishing.

## Verification

Automated tests cover query rotation and cursor persistence, candidate URL screening, catalogue validation and duplicate handling, hash-chained audit persistence, source-verification requirements, lifecycle gates, queue limits, duplicate/progress screening, and the discovery runner's no-paid-call/no-article-job behavior. A regression test also proves that reaching the 30-result cap does not skip unattempted queries in the next pass.

## First live discovery validation

The first successful live discovery pass was completed on 2026-12-25:

- 6 queries returned successfully in the bounded pass.
- 30 search-result records were received.
- 25 records passed the inert-candidate schema and URL checks and were added to the catalogue; 5 were rejected by candidate conversion.
- The catalogue contains 25 ideas, all still in `proposed` status with unverified candidate URLs.
- The persistent cursor is 20 of the 60 configured query prompts.
- The audit log contains 33 hash-chained events: 8 recorded query failures from the earlier provider-outage pass and 25 idea-discovered events.
- No article jobs, paid model calls, WordPress actions, or publishing actions occurred.

The live run confirms that the keyless search path can populate the catalogue. It does **not** mean that 25 articles are approved or ready to write. Search-result titles and URLs are leads only. Official source ownership, pricing relevance, and overlap with existing content must still be validated before promotion.


## Vendor-focused discovery cycle

The seed catalogue now rotates through 120 vendor-focused prompts across the existing 15 categories. Queries prefer known vendors' own pricing and product documentation pages. Search results remain unverified proposals; the curated vendor registry and product-name aliases help validate branded subdomains such as QuickBooks pages hosted under Intuit. The discovery cursor resets when the seed order changes, while the append-only catalogue and stable idea IDs prevent duplicate ideas from being added again.


## December 25, 2026 — verification throughput improvement

PR #319 merged as `dc19a8dcc88361a8b9596fd159ebd49709d08021`. Verification now prioritizes new/unverified ideas, skips repeated successful checks for 30 days, preserves the seven-day failed-check retry period, and immediately rechecks saved community/forum source URLs. The full manual cycle is being expanded to four discovery and four verification passes with a 55-minute bounded workflow timeout and a bounded hostname-query fallback. Automated tests, adaptive research tests, and safety checks each passed with **1,640 passed and 3 skipped**. No live discovery run, Gemini request, article execution, WordPress action, schedule activation, or publishing action was performed by this change.


## December 26, 2026 — live two-pass cycle diagnostic

The prior two-discovery/two-verification workflow completed its stages and generated a review-only proposal. Discovery attempted 16 queries; seven succeeded and two new ideas were added. Both newly eligible ideas passed official-source verification, bringing the catalogue to 62 ideas (15 validated, 47 needing sources). The proposed queue grew from 19 to 30 jobs, with 11 additions. One discovery pass returned no usable results across all five DDGS engines, so the workflow ended with a failed conclusion after preserving successful progress. No active queue write, Gemini call, article execution, WordPress action, or publication occurred. This result motivated the bounded hostname fallback and expanded four-pass workflow; it does not prove that 120 validated jobs are available.


## Continuous fill target and operating limits

The continuous full-cycle workflow targets **1,000 ideas that have passed official-source validation**. The count includes ideas currently marked `validated`, `queued`, or `completed`, since queued/completed are downstream lifecycle states of a previously validated idea. Proposed, needs-sources, held, and rejected ideas do not count.

Each batch performs four discovery passes and four official-source verification passes, commits catalogue/audit/cursor progress, then waits 60 seconds before starting another batch. It stops when the target is reached. GitHub-hosted runners impose a finite job runtime; the workflow exits safely before that limit, and a five-minute scheduled continuation resumes from the saved state. GitHub's schedule is not a guaranteed real-time timer, so a small gap can occur when a runner session rolls over.

This workflow intentionally ignores `TOPIC_QUEUE_AUTO_REPLENISH_ENABLED` and never writes the active article queue, even if that repository variable is true. It makes no paid model calls, creates no article jobs, and performs no WordPress or publishing actions.
