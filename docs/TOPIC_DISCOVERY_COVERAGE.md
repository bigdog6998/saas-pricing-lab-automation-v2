# SaaS topic discovery coverage

The discovery catalogue uses **208 curated vendor/product search seeds across 26 categories and 143 unique vendor roots**. Eight domain-scoped buyer-intent templates expand those seeds into **1,350 unique rotating searches** at the current configuration. Template rounds are interleaved across vendors rather than grouped into eight consecutive searches for one vendor.

## Coverage added

- HR, payroll, recruiting, and performance management
- Sales engagement and enablement
- Legal, contracts, and e-signature
- Design, content, video, and website creation
- Data integration and reverse ETL
- Cloud infrastructure and hosting
- Finance operations and spend management
- Customer success platforms
- Learning management and course platforms
- API management and developer platforms
- Customer support and service tools
- Security and DevSecOps

## How the system uses these searches

- The full keyless discovery, verification, and queue-replenishment cycle runs daily at 04:23 UTC, with four discovery passes and four verification passes per run. The separate lightweight rolling-discovery workflow remains manual-only.
- Generated buyer-intent searches use the vendor's full domain rather than a possibly stale or incorrect pricing URL path. Each discovery pass uses eight queries and can collect up to eight results per query, with a hard cap of 64 results per pass.
- Each run is bounded at 32 queries, 256 raw result slots, and 120 verification checks. At seven runs per week, the theoretical ceilings are 224 queries, 1,792 raw result slots, and 840 verification checks. These are limits, not guaranteed yields.
- Generated searches exclude common job-board terms, and the discovery adapter filters job-posting hosts, application routes, and job-application titles before catalogue insertion. The discovery runner requires explicit pricing intent in the primary keyword; the queue builder repeats this gate. Generic cost-management/optimization and account-billing administration topics are excluded. Titles with more than two title/brand separators are treated as likely concatenated search results and rejected both at discovery and queue promotion. Rejected non-pricing candidates are counted separately from URL/conversion rejections. Search results are still unverified leads. They do not become runnable article jobs until official vendor ownership, page relevance, pricing evidence, and duplicate/overlap checks pass.
- The discovery cursor rotates through the query pool. Adding new curated seeds or templates expands the pool without rewriting old cursor history.
- TOPIC_QUEUE_AUTO_REPLENISH_ENABLED=true allows only audited, currently validated, non-overlapping ideas to enter the active queue. The separate six-hour article workflow remains disabled unless its own gate is explicitly enabled.

These are capacity ceilings, not guaranteed yields. The actual verified-job count and queue shortfall are measured after each cycle.

## Official vendor-domain registry

The expanded seed catalogue adds 79 official vendor root domains to the curated vendor-publisher registry. These domains are classified as vendor-primary sources only; this does not bypass the verifier. A candidate still has to pass the existing page relevance, pricing-evidence, brand matching, source-role, and duplicate/overlap checks. The source-role policy version is bumped so prior audits can be rechecked under the updated registry.


## Latest measured cycle — December 26, 2026

The latest completed keyless cycle (#21) attempted 32 queries and succeeded on 20, yielding 96 usable results. Twenty-eight ideas passed discovery conversion, 72 were rejected by the pricing-intent filter, and 20 were added to the catalogue. The verifier checked 20 ideas: 14 passed and six remained awaiting sources. Five jobs were added, taking the queue from 82 to 87 before the stricter PR #355 queue gate was merged. The candidate builder produced 96 candidates overall; 91 were held by queue/progress, duplicate, registry, or overlap checks. Only five distinct jobs were added. The catalogue contains 956 ideas.

The 87-job queue represents about 21.75 days at four article opportunities per day. Under the former four-times-weekly schedule, five additions per cycle supplied only 20 jobs against 28 consumed. PR #360 changed the full cycle to daily; the revised 90-day scenarios use 83 eligible starting jobs after excluding those four entries and compare five-, four-, three-, and two-addition daily yields. This is a modeled supply case, not proof that live discovery will sustain five accepted additions every day. The next cycle will re-evaluate the queue under the stricter primary-keyword rule; a direct audit against the exact primary-keyword policy found four current entries that fail it, so the exact post-replenishment count depends on eligible replacements. Discovery remains keyless and separate from article execution, Gemini spending, WordPress drafts, and publishing.


## December 26, 2026 — daily topic replenishment

PR #360 schedules the full keyless discovery, official-source verification, and queue-replenishment workflow daily at 04:23 UTC. Each cycle retains four discovery and four verification passes, the 120-job cap, strict source/evidence checks, and duplicate/progress protections. It does not execute article jobs, call Gemini, contact WordPress, or publish. The separate six-hour article runner remains disabled. The daily schedule is intended to supply up to 35 jobs/week against 28 article opportunities; actual accepted yield must be monitored after strict queue revalidation.


## December 26, 2026 — discovery-stage pricing-intent filter

PR #347 adds an early catalogue-admission filter using the same `idea_has_pricing_intent` policy already required by official-source verification. Generic product-overview and customer-story leads are therefore rejected before they consume catalogue space or later verification capacity. The cycle report records `pricing_intent_rejections` separately from unsafe-URL and metadata-conversion rejections. This does not promote any lead to verified status and does not create or execute article jobs.


## Search-outage fallback for explicitly curated pricing paths

When external search backends return no usable publisher URLs, discovery may retain one URL from the curated seed configuration for the matching vendor, but only when that seed explicitly names a pricing, plans, rates, or billing path. The fallback is logged as `curated_seed_url_fallback` and remains an unverified candidate. It does not count as a successful search query, does not use search snippets as evidence, and does not bypass official-domain ownership, page relevance, independent pricing-signal, hard-evidence, duplicate, or overlap checks. At most one fallback candidate per vendor domain is admitted in a discovery pass. If no explicit curated pricing path exists, the query remains a recorded failure. This recovery path is intended to preserve vetted leads during search-provider outages, not to manufacture article jobs.


## Notion official pricing-domain correction

Notion's current official pricing page is published on `notion.com`, so that root is included in the vendor-primary registry alongside the legacy `notion.so` root. The brand alias remains Notion. This is a publisher-role classification only; the page must still pass the normal official-source, relevance, and pricing-evidence checks. The source-role policy version is incremented to invalidate stale cached source classifications.


## Active-queue vendor registry consistency

The curated active article queue is also checked against the vendor-primary registry, not just the rotating discovery seeds. Airtable's official pricing page is on `airtable.com/pricing`, so `airtable.com` is registered alongside the existing queue vendors. The source-role policy version is incremented to invalidate stale source classifications. The regression suite now checks both the discovery seed roots and every active queue vendor root.



## December 26, 2026 — source-quality and search-distribution hardening

- PR #355 requires the pricing signal to appear in the primary keyword, preventing a concatenated title's unrelated trailing "pricing" word from making an idea eligible. It also excludes generic cost-management/optimization and account-billing administration terms while preserving explicit buyer-intent terms such as pricing, per-user costs, licensing, AI credits, site plans, and billing cycles.
- PR #356 interleaves each buyer-intent template across the vendor seed list. The catalogue contains 143 unique vendor roots, so a typical eight-query template round can cover eight different vendors instead of using the entire pass on one vendor.
- PR #357 rejects titles containing more than two title/brand separators at discovery and again at queue promotion. This catches malformed results where the search provider concatenates multiple unrelated page titles, while preserving normal titles with one or two separators.
- The latest cycle predates these three changes. Its 87-job queue is a pre-revalidation count; the next replenishment must apply the stricter checks before the queue can be considered current.



## Explicit plan-comparison intent

The pricing-intent gate also recognizes clearly buyer-oriented phrases such as "free vs paid plans", "plan comparisons", and "compare plans". These phrases are not evidence by themselves: a candidate still must pass trusted-vendor ownership, page relevance, hard pricing evidence, independent pricing-signal groups, and duplicate/overlap checks. Generic feature comparisons and malformed concatenated titles remain ineligible.
