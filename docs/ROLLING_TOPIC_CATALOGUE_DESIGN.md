# Rolling article-idea catalogue and replenishment

Status: foundation proposal for review. This change does not activate discovery, scheduled runs, Gemini, WordPress, or publishing.

## Objective

Maintain an effectively ongoing supply of distinct SaaS pricing article opportunities without allowing the active article queue to exceed the runner's existing 100-job safety limit. A finite seed list is a starting vocabulary, not the source of truth and not a promise of unlimited publishable articles.

## Separate the lifecycle into four stores

1. **Discovery prompts** — `config/topic_idea_seeds.json` contains topic families and search prompts. These are search directions only; they are not claims, research evidence, article titles, or runnable jobs.
2. **Idea catalogue** — persistent records for proposed ideas, including stable ID, proposed title, intent, category, discovery date, candidate source URLs, provenance, duplicate-screen result, and status (proposed, rejected, needs_sources, validated, queued, completed, or held).
3. **Validated job catalogue** — only ideas converted into the exact existing article-job schema after official primary sources are fetched and checked, approved domains are derived, and title/keyword intent passes duplicate checks against both the public site inventory and saved topic registry.
4. **Active queue** — a bounded batch of at most 100 fully validated jobs. Replenishment draws from validated jobs only and must not reset existing progress or alter checkpoints.

## Discovery and replenishment rules

- Run discovery as a separate, explicitly enabled operation; do not couple idea discovery to every article-writing invocation.
- Use bounded batches and a persisted cursor/seen set so each pass explores new query families or vendor/category combinations rather than repeating the same search.
- Search current public information for candidate topics. Search snippets and model-generated suggestions are leads only, never evidence.
- Require at least one relevant official vendor pricing, product, or documentation page before an idea can become a validated job. For comparisons, each vendor must have its own official source.
- Reject or hold topics that lack reliable official sources, have unclear buyer intent, are stale, duplicate an existing URL/search intent, or depend on unverifiable pricing claims.
- Prefer useful angles: plan structure, billing units, usage limits, add-ons, credits, overages, cancellation terms, and meaningful product comparisons. Do not create thin keyword variants.
- Recheck current official pricing at article research time. A validated job is not permission to reuse stale prices.
- Keep the existing repair, evidence, quote, originality, quality, and final review gates unchanged.
- Maintain a configurable reserve target below 100 (recommended 25–40 validated jobs). Replenish only when the validated queue drops below the reserve threshold.
- Keep an append-only audit trail for accepted/rejected ideas and the reason for each decision. Do not silently delete old ideas; mark them completed, rejected, or superseded.
- Apply bounded file sizes, record counts, URL counts, and query counts. Fail closed on malformed state, duplicate IDs, unsafe URLs, or inconsistent progress.

## Throughput reality

The six-hour cron represents four opportunities per day, not four guaranteed articles. The current runner processes at most one job per invocation. The catalogue can keep the pipeline supplied, but it cannot guarantee four finished articles daily; source availability, quality failures, API availability, and review gates remain controlling factors.

## Safety boundaries

- Discovery is not enabled by this design.
- No paid Gemini request is made by adding this foundation.
- No repository variable or secret is changed.
- The six-hour schedule remains disabled.
- WordPress draft creation, production publishing, automatic updates, and outreach remain disabled.
- No existing queue, progress checkpoint, research cache, usage ledger, or article content is rewritten.
- Any future activation or paid discovery run requires separate owner approval.

## Implementation sequence

1. Add and review discovery prompt taxonomy (this PR).
2. Implement a bounded, testable persistent idea-catalogue store with schema validation, append-only status transitions, and duplicate-safe IDs.
3. Implement a separately invoked discovery adapter that records grounded candidate URLs and provenance without calling the article writer.
4. Implement conversion from candidate idea to validated job only after official-source checks and existing topic/site duplicate screens.
5. Implement reserve-based queue replenishment with a hard 100-job cap and tests proving existing progress is preserved.
6. Add a manual-only workflow entry point. Keep schedule activation and paid discovery disabled until separately approved.
7. Review CI and a no-network dry run before considering any activation.

## Acceptance criteria for the complete feature

- Repeated discovery passes can add genuinely new ideas while retaining previously seen IDs and statuses.
- The same idea cannot be added twice under title, keyword, or canonical-URL variants.
- Candidate ideas never enter the article runner before source validation.
- Replenishment never exceeds 100 jobs and never overwrites progress for existing jobs.
- Empty or malformed catalogue state stops safely.
- Tests prove no Gemini or WordPress calls occur during dry-run discovery.
- Existing article pipeline tests remain green without changes to its safety defaults.

## Queue replenishment planner (implemented as an inert helper)

`src/topic_queue_replenishment.py` provides a pure proposal function. It accepts:
- the current validated job queue,
- candidate jobs that have already been converted to the existing job schema and passed official-source policy checks,
- the saved topic registry,
- the current progress record, and
- a target queue size (default 35, hard maximum 100).

It validates every job using the existing runner schema, rejects IDs already queued or present in progress/topic history, checks exact primary-keyword/title duplicates and likely intent overlaps, and returns the proposed queue plus reasons for held candidates. It never changes the queue file, topic registry, progress file, catalogue, or runner behavior.

This helper does **not** discover URLs, fetch official pages, or decide that a source is genuinely official. Those checks belong to the still-unimplemented discovery and source-validation adapter. The helper must only receive jobs after that upstream validation has succeeded.

## Current implementation boundary

Implemented in this foundation PR:
- discovery prompt taxonomy,
- persistent inert idea catalogue,
- safe catalogue storage and append-only merge,
- pure validated-job queue replenishment proposal,
- unit tests for those pieces.

Not yet implemented:
- live web discovery / query cursor management,
- fetching and verifying vendor-owned official pricing pages,
- a controlled conversion step from a validated idea to a complete article job,
- automatic catalogue status transitions after promotion,
- a manual workflow dispatch for discovery,
- reserve monitoring and scheduled replenishment.

No live discovery or article automation should be enabled until those missing pieces are implemented, tested, and separately approved.


## Implemented rolling discovery pass

The PR now includes a manual-only live discovery runner:

- `scripts/discover_topic_ideas.py` rotates through the prompt taxonomy in bounded batches of eight queries and requests at most five results per query.
- The runner uses the keyless `ddgs` metasearch library; it does not use Gemini, WordPress, or the article writer.
- Search titles and URLs become inert `proposed` ideas only. Search snippets are discarded as evidence.
- The catalogue, hash-chained audit log, and query cursor are persisted under `data/`.
- `.github/workflows/rolling-topic-discovery.yml` is manual-only (`workflow_dispatch`). It commits catalogue state to the repository's main branch when a user deliberately runs it. It has no schedule trigger.
- Search failures are recorded and do not create article jobs. A failed query batch advances the cursor; the full query cycle will revisit those categories later.

## Source verification boundary

`src/topic_idea_verification.py` fetches a candidate page through the existing SSRF-safe HTML fetcher, checks redirects remain within a trusted vendor root, and checks for pricing-related content. The trusted vendor root must come from a separately vetted vendor record; it must not be inferred from the search result itself. This helper does not independently prove corporate ownership and is not yet an automatic promotion step.

The validated-job replenishment planner remains a separate pure proposal helper. Discovery never writes to the article queue, never changes article progress, and never starts article generation. A future reviewed promotion adapter must combine trusted vendor identity, fetched source evidence, the existing article-job schema, site/topic duplicate checks, and an append-only lifecycle event before any idea can be queued.

## Operational status

This PR adds a working manual discovery pass, not a scheduled service. Repeated manual runs grow the catalogue and rotate the cursor. The six-hour article schedule remains disabled, and no automatic discovery schedule is introduced. A keyless search provider can change availability or impose rate limits; a failed pass is logged rather than treated as evidence.


## Controlled idea-to-job promotion

`src/topic_idea_promotion.py` now provides the deterministic promotion boundary. It accepts only a complete passed verification report from the vendor-page verifier and a separately supplied trusted vendor-domain mapping. It validates the fetched-source metadata, builds a job using the existing article-job schema, and submits it to the bounded duplicate/progress-aware queue planner. If accepted, the idea moves through validated to queued and returns both lifecycle events. If duplicate screening holds it, the idea remains validated for later review.

The promotion helper is intentionally pure: it returns a queue proposal and audit events but does not write the live queue, progress, catalogue, or audit log. A caller must persist the returned state as one reviewed operation. The existing article runner is not invoked.
