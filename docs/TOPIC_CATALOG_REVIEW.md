# SaaS Pricing Lab — initial topic catalog review

Reviewed: 2026-12-13

## Scope of this review

This is a static review of the 19 configured jobs in `config/article_jobs.json`. It checks topic IDs, titles, primary keywords, source URL selection, and likely search-intent overlap. It does not claim that the pages are published, indexed, or currently fact-checked against live pricing.

## Findings

- 19 configured article jobs.
- 19 unique topic IDs.
- 19 distinct primary keyword phrases.
- All configured source URLs point to the named vendor's official pricing/help/resource pages.
- The active production target is 1,800 words and advisory, not a length cap. Articles must contain at least 300 words; there is no maximum article word count. Require one heading for 300–499 words, two for 500–1,199 words, and three for 1,200 words or more. Do not pad articles to hit a target; use additional length only when it improves evidence-supported reader value.
- No configured job is an affiliate partnership. HubSpot, ActiveCampaign, and Semrush are editorial research subjects only.
- The repository's affiliate-link prompt and WordPress draft-boundary checks are separate safeguards; the live WordPress site's existing outbound links still require a read-only audit.

## Editorial clusters and boundaries

| Cluster | Topics | Keep the search intent distinct |
|---|---|---|
| CRM pricing | HubSpot, Salesforce Sales Cloud, Zoho CRM, Pipedrive | Each page covers one vendor's own plans and verified limits. Do not create a generic "best CRM pricing" article from these jobs without new research. |
| Work management | Asana, ClickUp, Notion, Airtable | Focus on each vendor's pricing model and plan limits. Do not reuse the same generic feature list across vendors. |
| Customer support | Intercom, Zendesk, Freshdesk | Distinguish seat-based support plans, suite bundles, AI-agent charges, and add-ons only where official sources confirm them. |
| Marketing platforms | Mailchimp, ActiveCampaign | Keep contact-count pricing distinct from automation/workflow features; avoid unsupported claims about which is cheaper. |
| Automation | Zapier | Focus on task limits, plan costs, and the vendor's own usage definitions. |
| SEO tools | Semrush | Focus on the listed SEO plans, usage limits, and toolkit costs; do not turn the article into an affiliate review. |
| Accounting | QuickBooks Online, Xero | Preserve US-specific pricing and billing details. Avoid assuming equivalent features across products. |
| Usage-based AI | ClickUp AI Credits, Atlassian Rovo/usage resources | Keep these separate from the vendors' core subscription pricing pages. Explain allowances, reset/consumption mechanics, and extra costs only when directly documented. |

## Cannibalization controls

1. Keep one canonical article per configured topic ID and primary keyword.
2. A core vendor pricing page must answer "what do the vendor's plans cost and include?".
3. A usage/credit page must answer "how does this specific metered allowance work and what can cause extra usage?" It must not repeat the core plan comparison.
4. A future comparison article must have its own distinct decision intent and must verify each compared vendor from official sources before drafting.
5. Do not create a second article merely because a keyword variant exists. Check the topic registry and existing article inventory first.
6. Preserve existing slugs if a future article is updated. Do not create near-duplicate URLs to chase a keyword variant.
7. Recheck vendor pricing pages before drafting and before publishing; pricing changes must not be guessed from cached research.

## Recommended next steps

- [ ] After a first batch of articles exists, review actual search queries and Search Console data before expanding or splitting clusters.
- [x] Add a conservative queue-wide title-overlap plus primary-keyword-intent gate before research, including configured and generated jobs. This is a deterministic review heuristic, not a full semantic classifier; the latest implementation is awaiting a green CI run before merge.
- [ ] Reassess actual search intent and cannibalization using Search Console queries once the first articles are live and read-only performance data is available.
- [ ] Audit the live site for existing articles/URLs before any new article is drafted.
- [x] Align job targets with the active 1,800-word advisory default. The 300-word minimum, tiered headings, evidence, and quality gates remain mandatory; there is no article word-count maximum.
- [ ] Keep all product links editorial and direct; do not add affiliate, referral, sponsored, or commission-based links.

## Status limitation

No article content is currently saved in the automation content directory. This review is a catalog-level planning aid, not a substitute for per-article research, fact checking, originality review, or final editorial approval.
