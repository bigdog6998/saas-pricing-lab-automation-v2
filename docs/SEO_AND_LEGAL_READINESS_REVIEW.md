# SaaS Pricing Lab — SEO and launch-readiness review

**Status:** preparation and review only. This document does not authorize or perform production changes.

## Findings from the latest read-only production audit

Audit artifact: GitHub Actions run `49154011619` (successful workflow; report artifact inspected).

- The production `robots.txt` declares `https://saaspricinglab.com/wp-sitemap.xml`.
- That is WordPress core's sitemap index and it was successfully fetched and validated, including its child sitemaps.
- The previous audit warning that expected `/sitemap_index.xml` was a validator false positive. That path is commonly used by SEO plugins, but it is not the only valid sitemap path.
- The report sampled five URLs: homepage, sample page, Hello World post, Uncategorized archive, and author archive.
- Three sampled URLs lacked a canonical link: homepage, Uncategorized archive, and author archive.
- The public inventory contained one published post and one published page. The default Hello World post and Sample Page should be reviewed before indexing.
- No affiliate/tracking links, insecure HTTP links, staging links, or unsafe-scheme links were found in the inventory.

## Proposed technical SEO remediation — not applied to WordPress

1. **Homepage canonical:** inspect the active theme and SEO plugin output. Ensure exactly one canonical link points to `https://saaspricinglab.com/`.
2. **Category archive:** decide whether the Uncategorized archive should be public/indexable. If it is retained, ensure it has one self-referencing canonical. If it is only a default empty archive, remove the category assignment from real content or set a deliberate noindex policy through the site's SEO settings after owner approval.
3. **Author archive:** decide whether the single-author archive adds reader value. If retained, ensure one self-referencing canonical. If it is thin/duplicative, use the SEO plugin's archive settings to noindex it; do not block it in robots.txt as a substitute.
4. **Default content:** replace or remove the Hello World post and Sample Page only after confirming they are WordPress starter content and the owner approves. Check the Uncategorized category and author archive after the content decision.
5. **Re-audit:** run the read-only production audit again after approved changes. Require canonical/noindex intent for every sampled URL and ensure the declared sitemap is valid.

Do not add a second SEO plugin or manually inject duplicate canonical tags. First identify which component currently owns canonical output (theme, SEO plugin, or custom code).

## Legal and policy page review packet

The repository's offline legal-page planner already generates seven non-publishable review drafts:
- About
- Privacy Policy
- Terms of Use
- General Disclaimer
- Contact
- Editorial Policy
- Corrections Policy

Confirmed facts currently represented in the draft profile:
- Public site identity: SaaS Pricing Lab; https://saaspricinglab.com.
- Public contact: contact@saaspricinglab.com.
- Operated by an individual; do not publish the owner's personal name.
- Purpose: independent informational SaaS pricing and product information.
- AdSense is the only planned revenue source and is not approved/active according to the current profile.
- No affiliate commissions, paid sponsored articles, or paid product placements are planned.
- Google Analytics is not installed/active to the owner's knowledge; this still needs live verification.
- Research, editorial review, AI assistance, and corrections procedures are described as intended processes, not falsely claimed as fully operational.

Owner facts still required before legal copy can be approved:
- Applicable jurisdiction/governing law.
- Actual data collected, purposes, retention, and privacy-request handling.
- Cookies/local storage and all third-party services.
- Contact form/comments behavior.
- Current AdSense approval/activation status and, if activated later, Google's applicable data/cookie disclosures and controls.
- Consent-management platform and geographic consent behavior.
- International data transfers and children's privacy review.
- Privacy policy effective date and contact response expectations.
- Verify live analytics and other WordPress/hosting/security integrations.

**Important:** the privacy policy must describe actual current behavior, not intended future AdSense or automation behavior. These drafts are not legal advice and are not approved for publication.

## Safety boundaries

- No WordPress writes, page creation, publishing, deletion, theme/plugin changes, or settings changes are performed by this preparation work.
- No publishing schedules, auto-updates, or outreach are enabled.
- Keep all automation flags disabled until tests, recovery, backup/restore, and explicit owner launch approval are complete.

## Exact owner-input fields currently left blank in the draft profile

The offline planner has seven drafts and marks all seven non-publishable. Based on the current profile, these fields remain blank:

- **Privacy Policy:** `data_collected`, `data_use`, `cookies_and_storage`, `adsense_data_use_and_cookies`, `personalized_ads_controls`, `third_party_services`, `data_retention`, `privacy_rights_process`, `international_data_transfers`, `contact_form_and_comments`, and `privacy_effective_date`.
- **Terms of Use:** `jurisdiction`.
- **Contact:** `contact_response_expectations`.

The following are filled as provisional statements but still require owner verification against the live configuration before publication: analytics status, consent-banner/CMP behavior, children's privacy and audience assumptions, and the current AdSense approval/activation status. The public identity deliberately omits the owner's personal name.

The About, Disclaimer, Editorial, and Corrections drafts have no blank profile fields, but they still require owner review. In particular, the editorial and corrections drafts describe standards and planned automation; they must not be presented as evidence that every process is already operating.

No owner information should be guessed to make a draft appear complete.

