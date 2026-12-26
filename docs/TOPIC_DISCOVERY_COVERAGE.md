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

- The weekly cycle remains bounded at four discovery passes and four verification passes.
- Generated buyer-intent searches use the vendor's full domain rather than a possibly stale or incorrect pricing URL path. Each discovery pass uses eight queries and can collect up to eight results per query, with a hard cap of 64 results per pass.
- The weekly discovery ceiling is 256 raw result slots; the verification ceiling is 120 ideas.
- Generated searches exclude common job-board terms, and the discovery adapter filters job-posting hosts, application routes, and job-application titles before catalogue insertion. Search results are still unverified leads. They do not become runnable article jobs until official vendor ownership, page relevance, pricing evidence, and duplicate/overlap checks pass.
- The discovery cursor rotates through the query pool. Adding new curated seeds or templates expands the pool without rewriting old cursor history.
- TOPIC_QUEUE_AUTO_REPLENISH_ENABLED=true allows only audited, currently validated, non-overlapping ideas to enter the active queue. The separate six-hour article workflow remains disabled unless its own gate is explicitly enabled.

These are capacity ceilings, not guaranteed yields. The actual verified-job count and queue shortfall are measured after each cycle.

## Official vendor-domain registry

The expanded seed catalogue adds 79 official vendor root domains to the curated vendor-publisher registry. These domains are classified as vendor-primary sources only; this does not bypass the verifier. A candidate still has to pass the existing page relevance, pricing-evidence, brand matching, source-role, and duplicate/overlap checks. The source-role policy version is bumped so prior audits can be rechecked under the updated registry.
