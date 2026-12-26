# SaaS topic discovery coverage

The discovery catalogue uses **208 curated vendor/product search seeds across 26 categories**. Eight domain-scoped buyer-intent templates expand those seeds into **1,350 unique rotating searches** at the current configuration.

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

- The keyless cycle runs four times per week (Monday, Wednesday, Friday, and Saturday at 04:23 UTC), with four discovery passes and four verification passes per run.
- Generated buyer-intent searches use the vendor's full domain rather than a possibly stale or incorrect pricing URL path. Each discovery pass uses eight queries and can collect up to eight results per query, with a hard cap of 64 results per pass.
- Each run is bounded at 32 queries, 256 raw result slots, and 120 verification checks. At four runs per week, the theoretical ceilings are 128 queries, 1,024 raw result slots, and 480 verification checks. These are limits, not guaranteed yields.
- Generated searches exclude common job-board terms, and the discovery adapter filters job-posting hosts, application routes, and job-application titles before catalogue insertion. The discovery runner also applies the existing strict pricing-intent rule to each converted idea's title and primary keyword before catalogue admission; rejected non-pricing candidates are counted separately from URL/conversion rejections. Search results are still unverified leads. They do not become runnable article jobs until official vendor ownership, page relevance, pricing evidence, and duplicate/overlap checks pass.
- The discovery cursor rotates through the query pool. Adding new curated seeds or templates expands the pool without rewriting old cursor history.
- TOPIC_QUEUE_AUTO_REPLENISH_ENABLED=true allows only audited, currently validated, non-overlapping ideas to enter the active queue. The separate six-hour article workflow remains disabled unless its own gate is explicitly enabled.

These are capacity ceilings, not guaranteed yields. The actual verified-job count and queue shortfall are measured after each cycle.

## Official vendor-domain registry

The expanded seed catalogue adds 79 official vendor root domains to the curated vendor-publisher registry. These domains are classified as vendor-primary sources only; this does not bypass the verifier. A candidate still has to pass the existing page relevance, pricing-evidence, brand matching, source-role, and duplicate/overlap checks. The source-role policy version is bumped so prior audits can be rechecked under the updated registry.


## Latest measured cycle — December 26, 2026

The latest completed keyless cycle attempted 32 queries and succeeded on 14, yielding 67 usable results and 54 new catalogue ideas. The verifier checked 54 ideas: 8 passed and 46 remained awaiting sources. The active queue grew from 75 to 82 jobs after seven validated additions. The catalogue contains 936 ideas, of which 178 are validated, 748 need sources, and 10 are held.

The 82-job queue represents about 20.5 days at four article opportunities per day. Seven additions per cycle, if sustained across four weekly cycles, would exactly match 28 jobs consumed per week; this leaves no margin. More measured cycles and a growing reserve are required before article automation is activated. Discovery remains keyless and separate from article execution, Gemini spending, WordPress drafts, and publishing.


## December 26, 2026 — discovery-stage pricing-intent filter

PR #347 adds an early catalogue-admission filter using the same `idea_has_pricing_intent` policy already required by official-source verification. Generic product-overview and customer-story leads are therefore rejected before they consume catalogue space or later verification capacity. The cycle report records `pricing_intent_rejections` separately from unsafe-URL and metadata-conversion rejections. This does not promote any lead to verified status and does not create or execute article jobs.


## Search-outage fallback for explicitly curated pricing paths

When external search backends return no usable publisher URLs, discovery may retain one URL from the curated seed configuration for the matching vendor, but only when that seed explicitly names a pricing, plans, rates, or billing path. The fallback is logged as `curated_seed_url_fallback` and remains an unverified candidate. It does not count as a successful search query, does not use search snippets as evidence, and does not bypass official-domain ownership, page relevance, independent pricing-signal, hard-evidence, duplicate, or overlap checks. At most one fallback candidate per vendor domain is admitted in a discovery pass. If no explicit curated pricing path exists, the query remains a recorded failure. This recovery path is intended to preserve vetted leads during search-provider outages, not to manufacture article jobs.


## Notion official pricing-domain correction

Notion's current official pricing page is published on `notion.com`, so that root is included in the vendor-primary registry alongside the legacy `notion.so` root. The brand alias remains Notion. This is a publisher-role classification only; the page must still pass the normal official-source, relevance, and pricing-evidence checks. The source-role policy version is incremented to invalidate stale cached source classifications.


## Active-queue vendor registry consistency

The curated active article queue is also checked against the vendor-primary registry, not just the rotating discovery seeds. Airtable's official pricing page is on `airtable.com/pricing`, so `airtable.com` is registered alongside the existing queue vendors. The source-role policy version is incremented to invalidate stale source classifications. The regression suite now checks both the discovery seed roots and every active queue vendor root.
