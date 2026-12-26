# SaaS Pricing Lab Automation

A safe starter repository for the SaaS Pricing Lab website automation project.

## Current status

The repository contains a guarded one-article runner, adaptive multi-source research,
claim-level evidence review, quality gates, resumable checkpoints, and a staging-only
WordPress draft handoff. A six-hour GitHub Actions cron is configured, but scheduled
article processing is skipped unless the owner explicitly sets
`SIX_HOUR_AUTOMATION_ENABLED=true`. A manual article run on `main` separately requires
the `confirm_automation_run` checkbox. WordPress drafts remain disabled unless the owner
sets `ALLOW_WORDPRESS_DRAFTS=true`. A separate production publisher is implemented, but
remains disabled unless both `ALLOW_AUTOPUBLISH=true` and
`ALLOW_PRODUCTION_PUBLISHING=true` are explicitly set as repository variables on `main`.
It also requires an authorized manual article run or an enabled scheduled run, and the
protected production WordPress credentials. Automatic updates and outreach remain
hard-disabled. Research discovery can consider publishers beyond the curated source-role catalogue, but every candidate must pass URL, public-network, TLS, redirect, content-quality, provenance, and publisher-role checks. Under the current version-9 research policy, every topic class has a hard minimum of one successfully fetched, high-quality source from one domain; the independent-domain hard minimum is currently zero. Higher source/domain counts are discovery targets, not blocking minimums. That means broad market and comparison claims must be narrowed to what the fetched evidence actually establishes; one source is not evidence of market consensus. Search snippets alone never count as evidence.

Keep every permission disabled until site configuration, credentials, backups, monitoring,
and the live WordPress environment have been reviewed and approved.

## Coordinated project handoff

The current project status, owner-only actions, and editorial safeguards are collected here:

- [Cohesive pipeline rebuild plan](docs/COHESIVE_PIPELINE_REBUILD.md)
- [Coordinated project status](docs/COORDINATED_PROJECT_STATUS.md)
- [Final owner action packet](docs/OWNER_FINAL_ACTION_PACKET.md)
- [Launch readiness baseline and current PR status](docs/LAUNCH_READINESS.md)
- [Editorial depth and word-count policy](docs/EDITORIAL_DEPTH_AND_WORD_COUNT_POLICY.md)
- [Topic catalog review](docs/TOPIC_CATALOG_REVIEW.md)
- [Safe existing-content update design](docs/SAFE_CONTENT_UPDATE_DESIGN.md)
- [Six-hour workflow activation design](docs/SIX_HOUR_AUTOMATION_DESIGN.md)
- [SEO and legal readiness review](docs/SEO_AND_LEGAL_READINESS_REVIEW.md)

These documents describe preparation and safeguards; they do not authorize merging, live website changes, Dropbox restore operations, scheduled execution, Gemini API tests, or publishing.

## Repository layout

- `src/` — application code
- `tests/` — safety tests
- `.github/workflows/` — GitHub Actions workflow
- `.env.example` — names of settings needed later (no real secrets)

## Local test

```bash
python -m pip install -r requirements.txt
python -m pytest -q
python -m src.main
```

## People-first article length

Each job's `word_target` is an advisory planning estimate, not a required
minimum or an article approval threshold. The default production target is
2,200 words, but the writer should use the length the evidence and reader's
question actually require. Concise articles are acceptable when they fully
answer a narrow question; complex subjects should receive enough space for
useful detail, qualifications, and limitations.

Articles must contain at least 300 words. Require one section heading for
300–499 words, two for 500–1,199 words, and three for 1,200 words or more.
1,200+ words is preferred, not mandatory. There is no maximum article length.
The 2,200-word default and the isolated smoke test's 800-word target are
advisory planning targets, not approval thresholds. All other evidence,
factual, originality, editorial, SEO, and safety checks remain mandatory.

See `docs/EDITORIAL_DEPTH_AND_WORD_COUNT_POLICY.md` for the active policy,
topic-specific planning ranges, and evidence standards.

## Long-term checkpoint storage

Large research records and article drafts are stored in separate, content-addressed
files under `data/content/`; the main progress file keeps compact references and
status metadata. Each content file is size-bounded, written atomically, and verified
against its SHA-256 digest when read. The GitHub Actions progress artifact includes
the content directory, and diagnostics fail closed if a referenced content file is
missing or has been changed. Duplicate checks stream saved article content one topic
at a time rather than loading the entire archive into memory.

A change to the requested official-source set invalidates the saved research and article
checkpoints so an article cannot silently reuse evidence gathered from a different source
list. Older single-source checkpoints that predate the optional source-list field
remain compatible.

GitHub Actions keeps progress artifacts for up to 90 days. At recovery, the workflow
checks completed non-PR runs newest first, including failed runs that may still contain a
checkpoint artifact. It downloads each candidate into a temporary directory, verifies
the required state files and diagnostics, and falls back to an older valid artifact if a
newer run has no usable artifact. It refuses to initialize empty state automatically;
first-run initialization still requires an explicit manual workflow choice.

After article processing starts from a verified state, Dropbox backup and GitHub
progress-artifact upload are attempted even if the article job fails. This preserves a
failure checkpoint for the next run. The GitHub artifact upload is still attempted if
Dropbox backup fails. When both sources are available, Dropbox recovery compares the
snapshot's GitHub run ID with the run ID of the restored GitHub artifact. A remote
snapshot older than that artifact is ignored, leaving the newer artifact state in place.
This prevents a delayed or failed Dropbox upload from rolling saved progress backward.

For a long pause in operation, export and
retain a separate backup before the artifact expires. Artifact storage is not a permanent
archive or a substitute for an independently retained backup.

## WordPress draft safety component

A draft-only WordPress client is available in `src/wordpress_client.py`, with a
separate guarded handoff in `src/wordpress_publisher.py`.

- Draft creation is disabled unless `ALLOW_WORDPRESS_DRAFTS=true` is explicitly set.
- WordPress credentials must be supplied through protected environment secrets:
  `WP_URL`, `WP_USER`, and `WP_APP_PASSWORD`. `WP_URL` is restricted to the staging draft destination.
- Public duplicate detection uses the separate read-only `WP_INVENTORY_URL`, defaulting to
  `https://saaspricinglab.com`; changing the draft destination cannot make the pipeline
  inspect staging instead of the live public site.
- The client only sends posts with WordPress status `draft`; it has no public-publish operation.
- A deterministic topic slug is checked before creation. Existing content must match exactly.
- If a create request times out or returns an ambiguous server result, the client checks WordPress before taking any further action and never blindly repeats the create request.
- Generated Markdown is converted to HTML and sanitized with an allowlist before it is sent to WordPress.
- A returned WordPress post ID is accepted only after a remote read-back verifies the ID, slug, title, and content.
- The article runner processes at most one unfinished job per invocation. It requires
  `AUTOMATION_ENABLED=true` and a bounded `ARTICLE_JOBS_JSON` array (up to 100 jobs).
  A single `ARTICLE_JOB_JSON` object is also accepted for a one-off run. If neither
  variable is set, the runner uses the maintained `config/article_jobs.json` queue.
  The initial queue contains 19 vendor-specific pricing guides with official vendor
  pricing pages as their evidence sources.
- The default runner also discovers six curated cross-vendor comparison topics from
  the approved vendor catalog (CRM, project management, email marketing, support,
  and accounting). These comparison jobs are generated deterministically and checked
  against existing queue titles and IDs before being added to the in-memory queue.
- Comparison jobs fetch two separate official vendor pricing pages. Every requested
  URL must use HTTPS and match an approved vendor domain. Research stores each page,
  its final URL, and its own verification timestamp; combined evidence is size-bounded
  and checked before Gemini uses it. Generated articles list every verified source.
- This discovery layer uses a curated vendor catalog; it does not claim search-volume,
  ranking, or keyword-difficulty data. Future topic prioritization can incorporate
  real Search Console performance data when that connection is configured.
- Each job must provide `topic_id`, `title`, `research_prompt`, `source_url`,
  `approved_domains`, and `primary_keyword`; `word_target` is optional.
- Completed and published topics are skipped. In-progress and failed work can resume
  from saved checkpoints. A repeatedly failing topic is retried up to three times before
  being held for manual review, so one bad topic cannot block the rest of the queue.
  When all jobs are complete, the runner exits without new work.
- Production publishing is implemented as a separate, fail-closed WordPress handoff.
  The runner and publisher both require `ALLOW_AUTOPUBLISH=true` and
  `ALLOW_PRODUCTION_PUBLISHING=true`; the GitHub workflow supplies production credentials
  only when both variables and the authorized main-branch run conditions are satisfied.
  Keep both variables unset/false until the separate launch decision.
- The normal workflow has a six-hour cron, but scheduled article processing is skipped
  unless `SIX_HOUR_AUTOMATION_ENABLED=true`. Manual article processing requires the
  separate `confirm_automation_run=true` dispatch input on `main`. The site remains
  untouched while those controls are off.

The WordPress component is tested with simulated responses; no live WordPress credentials
or website requests are used by the test suite.

## Legal-page inventory and maintenance safety

The legal-page audit in `src/legal_page_audit.py` is a read-only comparison between
publicly published WordPress pages and the site's required legal-page registry.
It reports whether each required page is published, missing and needing human
review, or already known to exist as a draft and therefore must not be recreated.

The required registry covers About, Privacy Policy, Terms of Use, General Disclaimer,
Contact, Editorial Policy, and Corrections Policy. Cookie disclosures belong in the
Privacy Policy unless a separate page is later shown to be necessary. Author information
is a supporting page to evaluate, not a page to create automatically.

Private drafts are not visible through the unauthenticated public WordPress API. Any
known draft must be supplied from a human dashboard review; the existing Privacy Policy
draft is explicitly treated as a do-not-recreate hold. The audit never creates, edits,
publishes, or deletes pages. Missing pages require site-specific fact verification and
human approval before any future draft is prepared.

Legal content must not claim that AdSense, analytics, cookies, newsletter forms, or
third-party embeds are active unless their actual configuration has been verified.
The policy text should distinguish current practices from planned services, identify
unknowns for review, and be checked again before AdSense approval or activation.

## Site-specific legal drafting facts

`config/legal_site_facts.json` is a drafting-control register, not publishable
policy text. It separates facts confirmed by the site owner from statements that
remain unverified and lists the checks required before legal pages can be approved.
The automated tests ensure that unknown analytics, embeds, comments, and advertising
details are not silently promoted into confirmed facts.

Do not copy WordPress starter privacy text without checking whether each described
feature is actually enabled. In particular, comment cookies, Gravatar, spam services,
analytics, advertising cookies, and embedded-content tracking must be verified against
the live configuration before the Privacy Policy is finalized. Recheck the register
before AdSense approval or activation.


## Evidence-first research and factual review

The research and writing pipeline has an independent sentence-level evidence
audit integrated in `main`. It reviews every prose sentence against the original
fetched source text, requires exact quotations for supported claims, and rejects
unsupported, uncertain, malformed, uncited, or incomplete results. The auditor's
output is independently checked by Python before topic registration. CI tests use
deterministic mocks; live Gemini availability and semantic accuracy still require
a separately approved rehearsal.

See [Evidence-first research and article verification](docs/EVIDENCE_FIRST_RESEARCH.md)
for the workflow, current source thresholds, safeguards, cost impact, and limitations.
The audit does not enable publishing or scheduling.


### Claim-ledger propagation into drafting and repair

A validated claim-level evidence map is now a required input to both the first
article draft and any evidence-based repair attempt. Before either model call,
the application rechecks every DIRECT ledger quotation against the exact
fetched source record. The writer and repair agent receive a bounded structured
ledger and are instructed to use DIRECT entries only for vendor-specific
facts, preserve qualifications, and treat AMBIGUOUS, CONFLICTING, and ABSENT
entries as non-evidence. Raw source text remains available for context but is
not permission to introduce claims omitted from the ledger.

Saved research checkpoints are also re-parsed against their original source
records. A missing, altered, or inconsistent ledger prevents checkpoint reuse.
This is a traceability improvement, not proof that a quotation semantically
entails a claim. The independent sentence-by-sentence evidence audit and all
existing quality gates remain authoritative; no thresholds are relaxed.

## Coordinated specialist assistant suite

Before an article can be approved for review or registered, the pipeline now runs
a coordinated set of bounded specialist checks in `src/assistant_suite.py`:

- **Independent fact checker:** consumes the existing sentence-by-sentence Gemini
  evidence audit; it does not treat a model's unsupported verdict as proof.
- **Source and freshness monitor:** validates source records, verification timestamps,
  and content hashes; old or changed evidence is sent for review.
- **Pricing and product change monitor:** compares current source hashes with an
  explicitly supplied prior checkpoint and flags changes for re-review. It does not
  crawl sites or claim to monitor vendors continuously in the background.
- **Editorial reviewer:** checks length, sentence complexity, and paragraph shape.
- **SEO/search-intent reviewer:** checks basic keyword presence, repetition, and
  headings. It does not invent search volume, rankings, or difficulty metrics.
- **Compliance reviewer:** flags high-risk certification, guarantee, and compliance
  language unless the independent evidence audit supports the sentence.
- **Security reviewer:** detects credential-like patterns in article text and validates
  source transport. It never prints or exports secret values.
- **Performance analyst:** validates an optional Search Console-style metrics snapshot.
  Until a real data connection is configured, metrics remain explicitly unavailable.

The central coordinator stores each assistant's bounded report in the quality checkpoint.
Any blocked or review disposition prevents approval and topic registration. These
assistants use deterministic local checks; only the existing evidence reviewer uses
Gemini. The suite does not fetch external URLs, connect to Search Console, or make
WordPress requests. It is a layered control, not a guarantee that source content is
true or that all SEO/compliance risks can be detected.

The compliance assistant requires exact sentence-level support; evidence attached to one sentence cannot be reused to approve a different high-risk claim.


## Research guardrails, API budget, and emergency stop

A deterministic source audit runs before Gemini research and article writing. It records source-authority heuristics, distinct-domain corroboration, source hashes, prompt-injection indicators, pricing freshness, and obvious same-plan price conflicts. Injection indicators block the source; stale pricing and detected conflicts require review before research or drafting. Distinct hostnames do not prove independent ownership or corroboration.

After drafting, citation integrity rechecks supported sentences against source URLs and non-trivial exact quotations. A transparent 0-to-1 confidence score combines supported-sentence coverage, authority heuristics, domain diversity, and citation coverage. It is a triage score, not a probability of truth. The bounded report is saved with the quality checkpoint.

Gemini calls use a shared, site-attributed UTC usage ledger. It records attempted requests and input characters by UTC day and month, but does not impose application-level request-count or input-character caps. Every retry and fallback is recorded before its network request. The ledger is for visibility and reconciliation, not a token or dollar-cost meter; check Google AI Studio/provider billing and quotas separately. The version-2 ledger retains global totals and attributes daily/monthly usage to GEMINI_SITE_ID. The manual article smoke-test workflow restores and saves the common gemini-usage-state artifact and uses the repository-wide gemini-global-usage-ledger-v2 concurrency group. Every future Gemini-enabled workflow in this repository must use that same concurrency group and artifact contract. This is repository-scoped only: independent repositories do not share GitHub Actions artifacts or concurrency. Cross-repository sites require a central transactional budget service. Missing/expired history fails closed; no scheduled publisher is enabled. See [Shared Gemini budget and multi-site operating model](docs/SHARED_GEMINI_BUDGET.md).

The initial multi-site registry is `config/sites.json`; it contains SaaS Pricing Lab only, and all site/automation/publishing activation flags are false. `src/site_registry.py` validates future site entries without enabling them.

Emergency stop: set the EMERGENCY_STOP environment variable to true, or place a STOP_AUTOMATION marker file in the workspace. It is checked before article work and before every Gemini request.


## Consolidated management and engineering agent team

The proposed 15 roles are represented by five low-cost execution pools in
`src/agent_team.py`: executive, content intelligence, content production,
platform reliability, and growth/compliance. This reuses the existing local
specialist suite and report data instead of creating 15 separate AI services.
The operations brief and engineering handoff are deterministic Python and add
zero Gemini calls.

The CEO-style operations brief prioritizes supplied diagnostics, content-quality
reports, backup status, and connected analytics. It does not invent missing
traffic, revenue, AdSense, or policy metrics. The engineer/debugger creates a
bounded, redacted handoff from local diagnostics; it does not access secrets,
fetch GitHub logs, change repository state, merge, deploy, or modify WordPress.

The full role map, cost controls, limitations, and human-approval boundaries
are documented in [Consolidated agent team architecture](docs/AGENT_TEAM_ARCHITECTURE.md).
All additions are offline/advisory by default. No extra model calls, live Gemini
requests, WordPress writes, publishing, or schedule activation are introduced.
