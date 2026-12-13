# Safe existing-content review and update design

Status: design only. No WordPress update endpoint, production write, or automatic update is enabled by this document.

## Purpose

Keep already-published SaaS pricing guides accurate without changing their public URLs, silently replacing useful material, or treating a vendor-page change as permission to rewrite an article.

The existing source-monitor and pricing-review assistants can identify stale or changed evidence. The existing WordPress integration is staging-only and draft-only. This design connects those capabilities into a review process; it does not authorize production writes.

## Candidate selection

A published article may enter review when one or more of these signals exists:

- An official source URL was added, removed, redirected, or changed since the last verified research record.
- A source hash or relevant pricing statement changed.
- The source-monitor marks evidence stale (the current default review threshold is 90 days).
- The pricing-change assistant detects a possible plan-price, billing-period, allowance, or plan-limit change.
- Search Console data, when a read-only connection is approved, shows meaningful query or impression changes that justify editorial inspection.
- A factual correction is reported by a reader or owner.

Signals are review triggers, not proof that the article is wrong. Do not use traffic decline alone as a reason to rewrite a page.

## Required identity and URL protections

Before any candidate can be reviewed:

1. Identify the existing public post by its verified production post ID and canonical URL from an unauthenticated read-only inventory.
2. Record the current slug, canonical URL, publication status, title, modified timestamp, and a hash of the retrieved public content.
3. Reject a candidate if its URL is staging, noncanonical, redirected to an unexpected host, no longer public, or does not map unambiguously to one published post.
4. Preserve the existing post ID, slug, and canonical URL. A review must never create a second URL to replace an existing article.
5. Do not infer a production post ID from a staging draft, a local topic ID, or an unverified title match.

## Evidence and drafting gates

1. Re-fetch all required official sources over the existing pinned HTTPS/source-validation path. Do not treat cached snippets, search snippets, old article text, or model memory as current pricing evidence.
2. Require at least five distinct verified official-source records, subject to the existing approved-domain policy and source-count limits.
3. Run source preflight for provenance, staleness, instruction-injection indicators, source changes, and obvious conflicting plan/price statements.
4. Build an evidence ledger for every changed factual claim. Claims with absent, ambiguous, conflicting, or stale evidence must be removed, qualified, or held for review.
5. Draft only the sections that need correction where possible. Retain accurate material and useful context; do not rewrite solely to refresh a timestamp or keyword.
6. Compare old and proposed content. Flag changed prices, plan names, feature/limit claims, billing terms, internal links, citations, and material changes in meaning.
7. Run the existing originality, affiliate/tracking-link, readability, structure, and quality checks. Require a passing review before a candidate can be marked ready.

## Human review and safe handoff

- The first implementation must create an offline review package containing the old content hash, proposed content, a section-level diff, official source list, evidence ledger, QA results, and a clear list of unresolved claims.
- If a staging review is separately approved, create a new staging draft only. Do not overwrite a production post and do not use a staging write as proof that a production update is safe.
- The reviewer must explicitly approve the exact proposed revision and confirm that the existing production URL is to be preserved.
- Production update API support is not implemented. Do not add or call a production WordPress PUT/PATCH endpoint until the owner separately approves a production-update design and a verified full-site backup/restore rehearsal has passed.

## Recovery, audit trail, and stop conditions

- Save the original public-content hash and the complete proposed revision before any later authorized handoff.
- Use a unique revision ID and idempotency marker. An uncertain network result must trigger read-only reconciliation; never blindly repeat an update request.
- Preserve an append-only audit record of source hashes, review decisions, content hashes, post ID, canonical URL, reviewer approval, and eventual result.
- Stop if the production inventory is unavailable, the post identity is ambiguous, the canonical URL changed unexpectedly, required sources cannot be verified, quality checks fail, a pricing conflict is unresolved, or recovery state is unhealthy.
- Never mark an article updated merely because a model generated a replacement or a staging draft exists.

## Acceptance criteria before implementation or activation

- [ ] Read-only inventory maps every candidate to one exact public production post ID and canonical URL.
- [ ] Source-change detection is deterministic and distinguishes a changed source from a confirmed factual change.
- [ ] Evidence ledger and section-level diff are generated and validated.
- [ ] Existing URL, slug, and post ID are preserved in all simulated revisions.
- [ ] Offline tests cover ambiguous identity, missing/stale/conflicting sources, uncertain results, duplicate requests, affiliate links, and rollback artifacts.
- [ ] A populated full WordPress backup and separately approved restore rehearsal are complete.
- [ ] The owner reviews and separately approves any future production-update API implementation.
- [ ] Automatic updates remain disabled unless a distinct final launch decision explicitly enables a tightly bounded workflow.

## Current implementation boundary

The source-monitor and pricing-review assistants exist, and the WordPress publisher supports only explicitly gated, staging-only draft creation. Public production updates are not implemented. This document is a design/acceptance specification, not a claim that old-content updates are operational.
