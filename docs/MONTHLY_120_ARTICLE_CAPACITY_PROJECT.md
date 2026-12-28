# 120-article release and validated queue capacity

Status: preparation and keyless discovery are active; paid article generation and live WordPress scheduling remain disabled unless separately approved.

## Targets: keep the two numbers separate

- **Article release target: 120 reviewed articles.** The owner-approved release workflow is designed to produce up to 120 articles that independently pass research, factual, editorial, and quality checks, then schedule future WordPress posts six hours apart across 30 days.
- **Validated supply reserve: 1,000 ideas.** The live release runner requires a queue of 1,000 validated article opportunities before paid generation can begin. This is a supply buffer, not a promise of 1,000 published articles.
- **Active article queue target: 1,000 jobs.** The separate keyless replenishment workflow can add only jobs built from currently validated and audited ideas. It must not invent jobs or bypass source, duplicate, overlap, registry, or progress checks.

The 120-article release and the 1,000-idea supply reserve are different limits. The old 120-job hard queue limit and 300 KB queue-file assumption in earlier project notes are superseded by the current 1,000-item queue design.

## Current measured position — December 28, 2026

Latest completed full rolling cycle: GitHub Actions run 52372089461.

- Catalogue: 1,517 ideas.
- Independently validated: 337 of the 1,000 reserve target.
- Awaiting sources: 1,170.
- Held: 10.
- Active article queue before the cycle: 195 jobs.
- Validated candidate jobs built: 213.
- Jobs added: 4.
- Active queue after the cycle: 199 jobs.
- The cycle held some older validated entries because they did not have a current validated audit transition; duplicate, progress, registry, and active-intent overlap checks also prevent repeated jobs.

These are point-in-time counts, not guarantees of future yield. A validated catalogue entry is not automatically a runnable job: it must still pass the current audit, vendor-source, job-schema, and queue-distinctness checks.

## Discovery and replenishment

The full rolling topic workflow is manually started and then chains one bounded cycle after another with a 60-second pause until the catalogue contains 1,000 independently validated ideas. Each cycle runs up to eight discovery passes and eight official-source verification passes. It is keyless and does not call Gemini or execute article jobs.

The cycle also prepares a review report and automatically replenishes the active queue toward 1,000 using only currently validated, audited, non-overlapping ideas. Queue writes are separate from article execution. A queue update does not create WordPress drafts or schedule posts.

The verifier must retain its evidence requirements:
- The source must match a curated vendor root domain.
- The fetched page must identify the vendor and match the topic.
- The page must contain multiple independent pricing-signal groups and hard pricing evidence.
- Search snippets and third-party comparison pages are not substitutes for official vendor pricing evidence.
- Failed, stale, duplicate, overlapping, or unaudited ideas remain held or awaiting sources.

Do not relax these checks just to reach the reserve target. If discovery cannot produce enough valid opportunities, report the shortfall and continue sourcing.

## Six-hour article release

The release workflow is manually dispatched. Its default is a no-cost, read-only preflight. A live release requires two separate explicit approvals in that run:
1. Approval for up to 1,000 live Gemini research and article-generation opportunities, which may incur API charges.
2. Approval to create up to 120 future posts on the live WordPress site, six hours apart over 30 days.

The live workflow also requires restored, verified progress and usage-ledger artifacts, healthy diagnostics, the exact release confirmation token, and production WordPress credentials. It does not publish immediately. Draft creation, immediate publishing, production publishing, auto-updates, and outreach remain disabled.

Do not infer approval for paid generation or live scheduling from approval to run discovery, tests, or queue replenishment.

## Safety and completion criteria

Keep these controls disabled unless the owner separately approves the exact live release:
- `AUTOMATION_ENABLED`
- `ALLOW_WORDPRESS_DRAFTS`
- `ALLOW_AUTOPUBLISH`
- `ALLOW_PRODUCTION_PUBLISHING`
- `ALLOW_WORDPRESS_SCHEDULING`
- `ALLOW_AUTOUPDATE`
- `ALLOW_OUTREACH`

A green test suite is necessary but not sufficient. Before live activation, confirm the 1,000-item validated queue, inspect the queue proposal and holds, verify the progress and Gemini-ledger recovery baseline, complete the no-cost preflight, and obtain both live-run approvals. The discovery workflow must remain separate from paid generation and WordPress scheduling.
