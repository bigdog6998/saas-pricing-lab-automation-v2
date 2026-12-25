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
