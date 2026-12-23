# SEO discovery and indexing readiness

## Purpose

This plan improves discovery of pages that are already publicly available. It does not guarantee crawling, indexing, ranking, or indexing speed. Search engines decide when and whether to crawl and index submitted URLs.

## Safe discovery sequence

1. A post must be confirmed publicly published on the canonical production domain before it becomes eligible for notification.
2. Keep the XML sitemap accurate, include canonical URLs only, and use truthful last-modified dates. Do not put drafts, noindex pages, staging URLs, redirects, or error pages in the sitemap.
3. Submit the sitemap through Google Search Console and monitor processing and indexing reports. Google sitemap submission is a discovery hint, not an indexing guarantee.
4. Use IndexNow for participating search engines. Store the IndexNow key as a protected GitHub Actions secret and serve the matching `<key>.txt` verification file from the canonical site root.
5. Notify IndexNow only after a production URL has been verified as public. Send meaningful URL additions, updates, and removals; do not repeatedly ping unchanged URLs.
6. Monitor crawl/indexing outcomes and correct technical issues such as accidental noindex directives, canonical mismatches, blocked resources, redirect chains, and broken internal links.
7. Add relevant contextual internal links from existing pages to new articles. Avoid automated link spam or unrelated links.

## Current implementation foundation

- `src/indexnow.py` validates the key, key-file location, and canonical production URLs.
- It batches up to 10,000 URLs per request, removes exact duplicates, and accepts only IndexNow success responses (HTTP 200 or 202).
- Network notifications are disabled by default. The module is not invoked by the starter workflow and does not publish or modify WordPress content.
- The future publishing integration must call it only after a separately authorized production publication is confirmed. The current WordPress publisher is staging-only and draft-only; it must not trigger production indexing notifications.
- No IndexNow key has been generated or installed, no public key file has been created, and no live notification has been sent.

## Required owner/site checks

- Confirm the canonical hostname and public sitemap URL.
- Confirm Google Search Console ownership and read-only reporting access.
- Generate an IndexNow key and install the matching text file at the site root using a separately approved website change.
- Confirm the site does not expose staging or draft URLs in its public sitemap.
- Validate sitemap XML, canonical tags, robots directives, response codes, and internal links on the live site before activation.

## Offline validation helper

The repository now includes `src/seo_audit.py`:

- `validate_robots_txt(content)` checks sitemap declarations, unsafe sitemap hosts, and a global `User-agent: * / Disallow: /` site block.
- `validate_sitemap_xml(content)` validates standard sitemap XML and sitemap indexes, limits input size and entry count, rejects noncanonical/staging URLs and duplicates, and checks the syntax of optional `lastmod` values.
- Sitemap-index child files must be fetched and validated separately.
- A syntactically valid `lastmod` is not evidence that the date is truthful.
- These functions are offline validators only. They do not fetch the live site, change WordPress, submit to Search Console, or send IndexNow notifications.
- `src/seo_page_audit.py` adds `audit_page_indexability(html_content, requested_url=..., response_status=..., response_headers=...)`. It checks that the response is HTTP 200, exactly one canonical tag matches the requested production URL, and neither HTML robots metadata nor an `X-Robots-Tag` header blocks indexing. It reports missing title/H1 and multiple H1 elements as warnings.
- The page audit is also offline: it evaluates captured HTML/status/headers only. A valid result means no obvious blocker was found in that response, not that a search engine will index the page.

Use the helpers against a saved copy of the live `robots.txt` and sitemap response only after retrieving those files through an approved read-only method. A successful unit test does not establish the current live site's SEO configuration.


## Automated weekly public-site audit (read-only)

The GitHub Actions workflow `Live public site read-only audit` runs `src/site_readonly_audit.py` against the production WordPress public REST API.

- It uses unauthenticated GET requests only and is limited to the fixed production host `https://saaspricinglab.com`.
- It inventories publicly published posts and pages, extracts bounded link lists, flags affiliate/referral/tracking URLs, insecure HTTP links, staging-host links, and unsafe URL schemes, and checks the seven required legal/trust pages.
- It also fetches `robots.txt`, declared sitemap files (or the common WordPress/SEO-plugin sitemap paths when none are declared), up to 20 child sitemaps per index, and up to 10 canonical page URLs. HTTPS connections use a pinned public IP; redirects and noncanonical hosts are not followed. The page sample is checked for HTTP status, canonical URL, and HTML/header noindex directives.
- It never reads private drafts, authenticates to WordPress, edits or removes links, creates legal pages, publishes content, or changes site settings.
- The workflow runs automatically every Monday at 13:30 UTC on the `main` branch. Manual runs remain available and require the existing boolean confirmation. Its JSON report is retained as a GitHub Actions artifact for seven days.
- Technical indexability errors or an unavailable public inventory cause the workflow to fail after saving its report, making problems visible in GitHub Actions instead of showing a misleading green result. Inventory findings such as missing legal pages and flagged links remain report items for owner review.
- The report is not a compliance determination. It does not verify Search Console, AdSense approval, consent behavior, cookies, or whether Google has indexed the site. A sample of up to 10 sitemap pages is not a complete crawl of every URL.

A successful offline test of the parser does not establish what is currently published on the website. The scheduled audit checks the live public site independently and never performs website writes.

## Guardrails

- Never submit staging URLs, private drafts, preview URLs, or unpublished articles.
- Do not use Google's Indexing API for ordinary SaaS pricing articles; it is restricted to eligible job-posting and livestream content.
- Do not promise instant crawling or indexing.
- Do not use repeated submissions as a substitute for useful content and sound site architecture.
- Keep IndexNow notifications disabled until the owner separately approves the key installation and live notification workflow.
