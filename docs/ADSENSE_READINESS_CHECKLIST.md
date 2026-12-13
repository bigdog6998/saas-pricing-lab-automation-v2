# AdSense-only readiness checklist

Last reviewed: 2026-12-13

This checklist is specific to SaaS Pricing Lab's planned AdSense-only model. It is a preparation record, not a legal opinion, a guarantee of AdSense approval, or proof that the live site currently complies.

## Confirmed site-owner direction

- AdSense is the only planned revenue source.
- No affiliate links, affiliate commissions, paid sponsored articles, or paid product placements are planned.
- AdSense has not been confirmed approved or activated.
- Do not add ad code, publish an ads.txt publisher line, or enable ads until the actual AdSense account and publisher ID are available and the owner approves the live setup.

## Google site-review readiness

Before requesting AdSense review, verify the live site:

- Is publicly accessible over HTTPS and is not a placeholder or under-construction site.
- Contains original, useful, relevant content that answers visitor needs.
- Has clear, working navigation and a coherent page structure.
- Has no broken or misleading navigation, restricted pages that prevent review, or policy-prohibited content.
- Has the required privacy disclosures and other accurate site policies.
- Has the exact AdSense ownership-verification code or method supplied by Google, added only after owner approval.

Google reviews the site before ads can serve; a site must reach a "Ready" status in AdSense. Do not assume code installation means approval.

## Privacy and advertising disclosures

Before enabling AdSense, inspect actual live behavior and update the Privacy Policy to accurately disclose:

- Google and other third-party vendors that may use cookies to serve ads.
- That advertising cookies may be used to serve ads based on a user's prior visits to this site or other sites.
- Relevant data collection, sharing, and use resulting from Google products, including technologies such as cookies, web beacons, IP addresses, and other identifiers.
- How users can opt out of personalized advertising, with Google's Ads Settings link.
- Other ad technology providers or ad networks actually enabled, and relevant opt-out links where available.
- Any analytics, forms, comments, hosting logs, embedded content, or other third-party services that are actually active.

Do not copy a generic privacy template and claim services are active if they are not. Equally, do not omit a service once it is activated. The policy must match the real site's configuration.

## Consent management

If serving personalized ads to users in the European Economic Area, United Kingdom, or Switzerland, Google requires a Google-certified CMP integrated with the IAB Transparency and Consent Framework (TCF). Review Google's current certified CMP list when selecting a solution.

Google states that CMP certification focuses on Google's criteria and does not certify full compliance with all applicable privacy laws. A CMP selection is therefore not a substitute for checking the site's actual legal obligations.

Do not assume that the site's U.S. audience or current lack of a cookie banner means no consent configuration is required. Confirm actual traffic regions, ad personalization settings, and applicable requirements before activation.

## ads.txt

- Do not invent a publisher ID.
- Obtain the exact publisher ID and ads.txt line from the owner's AdSense account after approval/setup.
- Add the line to the production site's root `/ads.txt` only after the account and publisher ID are confirmed and the owner approves the live file change.
- Verify the file is publicly readable at `https://saaspricinglab.com/ads.txt`.
- Check the AdSense Sites page until ads.txt status is Authorized where applicable.
- Do not add staging URLs or copy example publisher IDs from documentation.

Google recommends ads.txt and provides a publisher-specific line. The exact publisher ID must come from the account, not this repository.

## Launch blockers

- [ ] Confirm AdSense account exists and site approval status.
- [ ] Verify actual analytics, cookie, consent, form, comment, and third-party service behavior on production.
- [ ] Complete and owner-review the privacy disclosures against those real practices.
- [ ] Determine expected visitor regions and choose an appropriate CMP if required.
- [ ] Confirm site content, navigation, HTTPS, and policy readiness.
- [ ] Obtain the exact AdSense publisher ID and owner approval before adding ads.txt or ad code.
- [ ] Verify ads.txt publicly and confirm AdSense status before any ads are enabled.
- [ ] Keep auto ads and ad placement disabled until all prerequisites are met.

## Official Google references

- AdSense Program policies: https://support.google.com/adsense/answer/48182
- Make sure your site's pages are ready for AdSense: https://support.google.com/adsense/answer/7299563
- Connect your site to AdSense and site approval: https://support.google.com/adsense/answer/7584263
- Google Publisher Policies — Privacy disclosures: https://support.google.com/publisherpolicies/answer/10437794
- AdSense required privacy content: https://support.google.com/adsense/answer/1348695
- How AdSense uses cookies: https://support.google.com/adsense/answer/7549925
- Google CMP requirements for EEA, UK, and Switzerland: https://support.google.com/adsense/answer/13554116
- AdSense ads.txt guide and troubleshooting: https://support.google.com/adsense/answer/12171244
- Find your AdSense publisher ID: https://support.google.com/adsense/answer/105516
