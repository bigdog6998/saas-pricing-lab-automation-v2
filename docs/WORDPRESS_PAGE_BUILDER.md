# WordPress staging page builder

The page builder creates or updates eight allowlisted informational pages through the WordPress REST API. It is separate from the article publisher and is never called by the scheduled article workflow.

## Safety boundaries

- Hard-coded HTTPS destination: `staging.saaspricinglab.com`.
- Requires the dedicated WordPress username to authenticate as the single role `saas_automation`.
- Only the eight fixed slugs in `src/wordpress_page_builder.py` are accepted.
- Existing Draft pages may be updated. A page with the same slug in Published, Private, Pending, or Scheduled status causes a fail-closed stop; it is never changed.
- Every create/update explicitly sends `status=draft`, then reads the page by ID and verifies the exact title, content, slug, and Draft status.
- Ambiguous creates are checked once for an exact match; no blind retry is sent.
- No page deletion, publishing, scheduling, theme/plugin/settings changes, or production requests exist in this module.
- The workflow is manual-only and requires the owner to tick the confirmation input. It is not connected to the main scheduled workflow.

## Required GitHub configuration

Create a GitHub Actions environment named `wordpress-staging` and add these environment secrets:

- `WP_USER`: the dedicated WordPress automation username.
- `WP_APP_PASSWORD`: an application password for that account. Do not put it in source code, workflow YAML, or chat.

The WordPress account must have only the dedicated `saas_automation` role and the minimum capability needed to create/edit Pages as drafts. The first run may return a permission error if the role currently has post-only permissions. Do not solve that by using an Administrator account; adjust the dedicated role's Page capability on staging only and retest.

## Run procedure

1. Open GitHub Actions and choose **WordPress staging page builder**.
2. Choose **Run workflow** and tick **Create or update the eight allowlisted pages as DRAFTS on staging only**.
3. Review the run summary and each resulting page ID/status.
4. Confirm the WordPress Pages list shows all eight pages as Drafts before considering any separate publishing approval.

The workflow does not publish pages. It can overwrite the content of a managed page only when that page is already a Draft and its slug is on the allowlist. Review the draft content before any later publication decision.
