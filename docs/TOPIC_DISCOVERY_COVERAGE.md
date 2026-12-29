# SaaS topic discovery coverage

## Current objective

The discovery catalogue is a backlog of possible SaaS pricing topics. It is not itself an article queue. Search leads remain unverified until the system fetches a page from a curated vendor domain and verifies vendor identity, topic relevance, and explicit pricing evidence.

The current reserve goal is **1,000 independently validated ideas**. The active article queue has a separate target of **1,000 runnable jobs**. A catalogue count, validated count, and runnable queue count must never be treated as interchangeable.

## Rolling workflow

The full rolling topic workflow is manually started. Each successful cycle waits 60 seconds and queues exactly one next cycle until the catalogue contains 1,000 validated ideas. A cycle is bounded to:
- Up to eight discovery passes.
- Up to eight official-source verification passes.
- A 90-minute workflow timeout.
- Keyless discovery and verification only; no Gemini article-generation calls.

The separate lightweight rolling discovery workflow is also manual-only and performs one bounded discovery pass. It does not replace the full discovery-and-verification cycle.

The full cycle prepares a review-only queue proposal, then automatically replenishes the active article queue toward 1,000 using only currently validated, audited, non-overlapping ideas. The active queue write is explicit in the cycle report. This queue maintenance does not execute article jobs, call Gemini, create WordPress drafts, or publish.

## Quality gates

A candidate is eligible for validation only when all of the following are satisfied:
- The primary keyword expresses buyer pricing intent, or a clean, non-concatenated title supplies that intent when the keyword is incomplete. Explicitly administrative cost/billing topics remain excluded.
- The candidate URL is HTTPS and maps to exactly one curated vendor root.
- The fetched page remains on that vendor's domain.
- The page identifies the vendor and contains topic-specific terms.
- The fetched page contains at least two independent pricing-signal groups and hard pricing evidence. The signal vocabulary includes packages, editions, tiers, usage credits, add-ons, billing cycles, and common seat/usage-based models.
- Community, forum, marketplace, job, and user-generated pages are rejected.
- The current validation is recorded in the hash-chained audit log.

Search-result titles and snippets are discovery metadata, not evidence. A source failure or stale audit must not be silently promoted. The queue builder independently checks current validation, job schema, vendor source eligibility, duplicate IDs and keywords, topic-registry overlap, active-queue intent overlap, and progress state.

## Current measured snapshot — December 28, 2026

Latest completed full cycle: run 52372089461.

| Measure | Result |
|---|---:|
| Catalogue ideas | 1,517 |
| Validated ideas | 337 |
| Awaiting sources | 1,170 |
| Held ideas | 10 |
| Validated candidate jobs built | 213 |
| Active queue before replenishment | 195 |
| Jobs added in the cycle | 4 |
| Active queue after replenishment | 199 |

The cycle's 337 validated ideas did not translate into 337 new jobs. Existing queue entries, progress records, duplicate and intent-overlap checks, and missing current audit transitions held many candidates. These checks are intentional safeguards, not reasons to lower the source standard.

## Vendor coverage and yield

The curated seed catalogue spans multiple SaaS categories and vendor roots. The verifier uses a separate curated vendor-domain registry and brand aliases. A vendor domain must be reviewed and added to that registry before it can establish official-source ownership; arbitrary domains found in search results are not trusted automatically.

Track actual results per cycle rather than treating search capacity as guaranteed yield:
- Queries attempted and succeeded.
- Usable publisher results and discovery rejections.
- Ideas checked, validated, deferred, or awaiting sources.
- Failure reasons, including vendor mismatch, missing trusted domain, insufficient topic relevance, missing pricing evidence, HTTP errors, and fetch limits.
- Candidate jobs built, held by reason, and actually added to the active queue.

The policy is intentionally more permissive about topic wording and the number of independent pricing-signal groups, but it retains official-domain ownership, fetched-page evidence, topic relevance, audit, and duplicate protections. A single verified official vendor page is sufficient; temporary source failures remain retryable and do not prove an idea is invalid. Do not weaken vendor ownership, source authenticity, audit, or factual publication checks to increase counts. Any registry change must remain reviewable and covered by tests.

## Separation from article production

Discovery and queue replenishment are keyless. They do not spend the Gemini budget, execute article jobs, or contact WordPress. The separate 120-article live release workflow defaults to a no-cost read-only preflight and requires explicit approval for paid Gemini generation and separate explicit approval for live WordPress scheduling. Those approvals must never be inferred from a successful discovery cycle.
