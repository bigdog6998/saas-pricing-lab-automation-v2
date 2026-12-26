# Evidence-first research and article verification

## Purpose

SaaS Pricing Lab uses an evidence-first process. Gemini is a research and writing
assistant, not an authority. The original source material is the factual boundary
for product-specific claims. If a claim cannot be verified, the preferred outcome
is to omit it or reject the article.

## Pipeline

1. Fetch configured HTTPS seed pages under the job's seed-domain constraints. Discovery may also identify additional publishers beyond the curated source-role catalogue; every discovered URL must pass URL, public-network, pinned HTTPS, redirect, and page-quality checks.
2. Preserve the fetched source text, resolved URLs, and verification timestamps.
3. Ask the research model to extract findings with exact source quotations and
   identify missing or conflicting information.
4. Draft from the supplied research and source text. The writer is instructed not
   to fill gaps from general model knowledge.
5. Run the existing deterministic editorial, duplicate, numeric, and claim-phrase
   checks.
6. Run an independent sentence-by-sentence evidence audit against the original
   fetched source records.
7. Validate the audit locally: every prose sentence must be accounted for; each
   supported verdict must name a fetched source and quote text that occurs in that
   source; unsupported, uncertain, malformed, uncited, or incomplete results fail.
8. Register the topic only after all blocking checks pass.

## Fail-closed rules

- A missing API key, malformed response, missing source, unknown source URL,
  quotation that cannot be found verbatim, omitted sentence, or uncertain verdict
  prevents approval.
- Product features, plan availability, prices, numbers, security and compliance
  claims, and other factual statements cannot be classified as non-factual.
- The model's verdict is not accepted by itself. Python independently validates
  sentence coverage, source identity, and exact quotation presence.
- A failed audit is recorded in the article quality result and prevents topic
  registration.
- No article is published by this audit. WordPress publishing, updates, outreach,
  and scheduled automation remain separate permission gates.

## Important limitations

This is a stronger evidence-control system, not a mathematical proof of truth.
A source itself can be wrong, ambiguous, incomplete, or outdated. A language model
can misjudge whether a quotation semantically supports a sentence. Exact quotation
validation proves that the cited words occur in the fetched page; it does not prove
that the page's statement is true. Existing deterministic numeric and claim checks
remain in place to catch additional failure modes.

The configured source URLs and approved domains provide the initial seed set; they do
not restrict all later discovery to those domains. Discovery can find additional
publishers beyond the curated catalogue, but search snippets are not evidence and
every candidate must pass URL, public-network, pinned HTTPS, redirect, content-quality,
and publisher-role checks. A newly discovered or unclassified publisher does not
automatically count as an independent source.

## Current source minimums — research policy version 9

The active policy currently sets a hard minimum of one successfully fetched,
high-quality source from one domain for every topic class. The hard minimum for
independent publisher domains is currently zero. Topic classes have higher source,
domain, and independent-domain discovery targets, but those targets are not blocking
minimums. This is an explicit description of current behavior, not a recommendation
that one source is sufficient for every question. Broad market, comparison, customer
sentiment, security, and regulatory claims must be narrowed to what the actual
source material establishes; one page cannot establish market consensus. The model's
research-readiness decision, claim-level evidence ledger, sentence audit, and other
quality gates still apply. Do not describe discovery targets as mandatory floors.

Any future change to these minimums must update the versioned policy, its tests,
checkpoint compatibility, and documentation together. No evidence threshold is
changed by this documentation update.

## Cost and operational impact

The independent audit is an additional Gemini request after drafting, so it uses
additional API quota and may increase per-article cost and run time. It uses the
existing bounded retry/fallback policy. If the audit service is unavailable, the
article is not approved. No live Gemini test is part of pull-request CI; CI tests
the auditor with deterministic mocked responses.

## Release status

The independent evidence audit and deterministic source checks are integrated in
`main`; pull-request CI exercises the model-facing stages with deterministic mocks.
This validates local control flow and response handling, not live Gemini availability
or semantic accuracy. A controlled live Gemini rehearsal remains a separate release
gate and requires explicit owner approval. No production schedule, WordPress draft
write, or public publishing is enabled by these checks.


## Coordinated specialist review

After the independent sentence-level evidence audit, a central coordinator runs
specialist checks for source freshness/change detection, pricing-change review,
editorial readability, basic SEO structure, compliance-risk language, credential
leak patterns, and optional search-performance metrics. The report is attached to
the article's quality checkpoint. A blocked or review result prevents approval and
topic registration.

The source/pricing monitor compares evidence already fetched by the pipeline with a
prior checkpoint when one is supplied; it is not a background crawler. Performance
analysis remains unconfigured until verified Search Console data is connected. The
SEO reviewer deliberately does not manufacture search-volume or ranking metrics.
These checks are mostly deterministic Python and do not add separate Gemini calls.


## Pre-draft evidence gate and operational controls

Before Gemini receives fetched source text, deterministic preflight checks HTTPS provenance, timestamps, domain diversity, likely instruction-injection text, pricing freshness, and obvious conflicting price statements for the same plan/currency/billing period. Injection indicators block the source; stale pricing and detected contradictions require review before research and drafting. Authority labels and distinct hostnames are heuristics, not proof of independent ownership or truth.

After the sentence-level audit, citation integrity rechecks each supported sentence's source URL and non-trivial exact quotation. A transparent confidence score combines supported-sentence coverage, source-authority heuristic, domain diversity, and citation coverage. It is a triage score, not a probability of truth.

Every Gemini request attempt, including retries and fallback calls, is recorded in the shared UTC daily/monthly usage ledger, with per-site attribution. The current implementation does not enforce local request-count or input-character ceilings; the ledger is for monitoring and attribution, not a hard spending cap. Provider quotas and billing controls remain separate, and the owner must resolve the local-cap policy before schedule activation. Emergency stop: EMERGENCY_STOP=true or STOP_AUTOMATION marker file.


## Editorial advice versus vendor claims

The claim-review layer distinguishes reader-directed recommendations from assertions
about a specific company or product. For example, "Review auto-renewal clauses,
price-lock guarantees, and data-export policies before signing" is editorial advice;
it does not assert that a vendor actually offers a price-lock guarantee. By contrast,
"The vendor guarantees a price lock for annual contracts" is a factual vendor claim
and must be supported by a supplied source.

The independent reviewer may classify clear imperative recommendations as
non-factual guidance. A narrow deterministic check recognizes common recommendation
openings, while a separate vendor-predicate check prevents an imperative wrapper
from exempting an actual claim. Numbers, prices, plan entitlements, security and
compliance assertions, and vendor-specific guarantees remain evidence-gated.
This is a false-positive reduction, not a relaxation of factual verification.


## Published quotation and source-attribution rules

Direct quotations in an article must be complete, contiguous, word-for-word passages
from the fetched original source. Preserve spelling, capitalization, punctuation,
numbers, and qualifications. Do not silently correct wording, combine separate
passages, or use ellipses to make a shortened passage appear complete. A shorter
quotation is allowed only when it is itself an exact contiguous passage.

Every direct quotation must have a clickable reference to the matching official
source in the article. The article also includes a "Sources and References" section
listing the official source URLs and their verification dates. The article writer
runs a deterministic check before returning a draft: substantial quoted passages
must occur in fetched source text (with whitespace normalization only), and the
matching source URL must be linked in the article. A quotation that cannot be
verified or attributed blocks the draft; it is never silently repaired or accepted
as approximate.
