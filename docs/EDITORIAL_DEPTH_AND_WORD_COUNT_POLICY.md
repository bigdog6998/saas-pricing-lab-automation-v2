# SaaS Pricing Lab — editorial depth and word-count policy

Status: editorial proposal and acceptance criteria. It does not change the current article queue, prompts, word-count checks, Gemini budget, or publishing permissions.

## 1. Governing principle

An article is complete when it answers the reader's pricing question accurately, clearly, and with sufficient verified evidence. A word count is a planning estimate, not a quality score or a search-ranking guarantee.

Never add filler, repeat vendor marketing language, or manufacture comparisons to reach a target. If official sources do not disclose a price or term, say so plainly.

## 2. Current implementation boundary

- Configured target: 800 words.
- Current writer/preflight/repair range: 600–1,000 words.
- The target and range are currently enforced by code and tests.
- Do not change those values in a launch or content run without a separate review and complete regression tests.
- A source-heavy topic may need more room than the current ceiling allows. If required facts cannot be explained inside the limit, the article should be held for editorial review rather than silently omitting important conditions.

## 3. Proposed planning ranges for future approval

These are editorial planning suggestions only, not active code settings:

| Article type | Suggested planning range | Reason |
|---|---:|---|
| Single-vendor core pricing guide | 1,000–1,500 words | Explain plans, billing, seat/usage basis, limits, add-ons, and important qualifications without padding. |
| Metered usage, AI credits, or overage guide | 1,200–1,800 words | Explain meters, allowance pooling, resets, consumption, exhaustion behavior, extra charges, and admin controls. |
| Two-vendor comparison | 1,500–2,200 words | Support like-for-like comparison, explain non-equivalent units, disclose evidence gaps, and help readers decide based on actual needs. |
| Narrow pricing-change explainer | 700–1,100 words | Focus on one confirmed change and its practical impact; do not repeat the full vendor guide. |

The appropriate length depends on the evidence and complexity. A concise article can pass if it fully answers the question; a longer article must justify every section.

## 4. Required coverage for a core pricing guide

Include only what the official evidence supports:

1. Exact plan names and publicly stated prices.
2. Billing period and whether the displayed monthly amount requires an annual commitment.
3. Per-user, per-seat, per-account, workspace, contact, task, credit, or other billing unit.
4. Minimum seats, contact bands, usage allowances, and relevant caps.
5. Free plans, trials, promotions, and eligibility conditions.
6. Material feature and limit differences that affect the purchase decision.
7. Add-ons, overages, usage charges, onboarding fees, and other extra costs.
8. Regional/currency qualifications and date checked.
9. Important facts the vendor does not publicly specify.
10. A practical buyer checklist that does not invent user consumption or savings.

A plan table should distinguish monthly billing from annual-billing monthly equivalents and state the commitment when the source discloses it.

## 5. Required coverage for metered and AI-usage guides

Where applicable, explain:

- What event or action consumes a credit, unit, task, or meter.
- Whether the allowance is per seat, pooled, workspace-level, or organization-level.
- When and how the allowance resets.
- What happens when the included allowance is exhausted.
- Whether overages are automatic, disabled by default, or require admin action.
- How add-on or prepaid packs work and whether they expire.
- Which limits are separate and must not be conflated.
- Any effective dates, plan/contract qualifications, and missing published rates.

Do not infer a cost-per-credit or consumption forecast unless the official source provides the necessary facts.

## 6. Evidence and source standards

- Use current official vendor documentation as primary evidence.
- Verify each source through the approved HTTPS/domain validation path.
- Record the date checked and source URL for every material price, limit, and condition.
- Keep each claim tied to its supporting source; do not cite one vendor for another vendor's facts.
- Treat search snippets, cached text, model memory, and third-party summaries as discovery aids, not pricing evidence.
- If sources conflict or a key condition is unclear, hold the article or disclose the unresolved limitation.
- Recheck prices before any later approved publication or update; a 24-hour research cache is a reuse optimization, not permission to treat old pricing as current indefinitely.

## 7. Editorial quality and monetization rules

- Prioritize reader usefulness, factual accuracy, originality, and clear explanation over publishing frequency.
- Do not produce an article merely because a six-hour run is due.
- Avoid boilerplate sections repeated across every vendor page.
- Distinguish facts from interpretation; label practical fit guidance as an interpretation of documented feature differences.
- Keep internal links contextual and useful; do not create links solely to inflate link counts.
- Use direct official vendor links only where relevant.
- No affiliate links, referral codes, tracking links, paid placements, sponsored content, or commission-based recommendations. AdSense remains the only planned monetization model.
- Never imply AdSense approval or active ad delivery until the owner verifies it.

## 8. Approval needed before widening the current cap

Before changing the current 600–1,000-word enforcement:

- [ ] Review representative articles after the first verified research batch exists.
- [ ] Compare article length to source count, number of plan tiers, pricing meters, and unresolved terms.
- [ ] Confirm the writer and repair agents can respect a per-topic target without adding filler.
- [ ] Update job validation, prompts, preflight/repair checks, tests, and quality reporting together.
- [ ] Reassess token/input budgets against the existing Gemini caps; do not raise or reset the caps as a workaround.
- [ ] Run the full offline test suite and quality/recovery workflows.
- [ ] Approve the new policy separately before applying it to the production queue.

Until then, keep the 800-word target and 600–1,000-word range unchanged.
