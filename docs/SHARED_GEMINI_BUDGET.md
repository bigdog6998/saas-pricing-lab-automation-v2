# Shared Gemini usage ledger and multi-site operating model

## What this change provides

- One repository-wide request/input-character ledger for Gemini calls.
- Global daily/monthly and per-site daily/monthly usage visibility. The ledger does not impose an artificial request-count or input-character ceiling; Google provider quotas and billing controls remain separate.
- Per-site attribution using the `GEMINI_SITE_ID` environment variable.
- Automatic in-memory migration of a valid version-1 ledger to version 2 without discarding aggregate day/month counters.
- A required shared GitHub Actions artifact named `gemini-usage-state`.
- Repository-wide workflow serialization through the concurrency group `gemini-global-usage-ledger-v2`.
- Retry attempts and model fallbacks are counted before each network request.
- A read-only usage report that never reads or prints API credentials.
- A validated, secret-free site registry with SaaS Pricing Lab as the only entry and all activation permissions disabled.

## Critical integration contract

Every GitHub Actions workflow on `main` that can make a Gemini request in this repository MUST:

1. Use the exact concurrency group `gemini-global-usage-ledger-v2` with `cancel-in-progress: false`.
2. Restore the newest valid `gemini-usage-state` artifact from completed runs on the `main` branch before making any Gemini request.
3. Refuse to run if no ledger exists, unless a human explicitly approves the one-time initialization.
4. Set a deliberate `GEMINI_SITE_ID` for the site/job (lowercase letters, digits, dot, underscore, hyphen; 1–64 characters).
5. Upload the updated `data/gemini_usage.json` as `gemini-usage-state` even after a handled job failure.
6. Keep production Gemini credentials unavailable to pull-request workflows. Offline PR tests use fake clients and must not make live Gemini calls.

The concurrency group is the serialization mechanism for the artifact read/modify/write cycle. The local file lock protects reservations made by processes on the same runner. A workflow that omits the shared concurrency group or artifact restore/save contract is outside the shared-ledger consistency guarantee. This ledger is usage accounting, not a spend cap.

## Multi-site use

The starting registry is `config/sites.json`; it currently contains only SaaS Pricing Lab, with `enabled`, `automation_enabled`, and `publishing_enabled` all false. The validator rejects duplicate site IDs/domains, unsafe URLs, and permission combinations that would activate a disabled site. Adding a registry entry does not itself activate a site.

For multiple sites operated from this same GitHub repository, assign each site a distinct `GEMINI_SITE_ID`, such as `saas-pricing-lab`, `site-two`, or `site-three`. All sites share the same global daily/monthly usage totals, while the version-2 ledger separately records each site's daily and monthly request and input-character totals. The ledger does not stop calls at an application-defined count or character limit.

Do not copy this repository into several independent repositories and assume their artifacts are shared. GitHub Actions artifacts and concurrency groups are repository-scoped. A true cross-repository shared budget requires a central transactional service (for example, a database with atomic conditional updates or a dedicated budget API) and credentials for that service. Dropbox file storage by itself is not a safe substitute for atomic multi-writer reservations. Until that service exists, keep all Gemini-using site jobs in this repository and follow the integration contract above.

## Current limitations and launch gates

- The shared artifact is retained for 90 days. A missing/expired artifact fails closed; it must never be silently replaced with an empty ledger.
- A hard runner termination can prevent artifact upload. Keep the last completed artifact and use the explicit initialization gate only after investigating the missing history.
- GitHub concurrency serializes this repository's participating workflows; it does not coordinate other repositories, local computers, or external applications.
- The ledger counts attempted requests and input characters, not provider charges or Search Grounding calls made outside this SDK path. Individual generation stages also print Gemini response usage metadata when available (prompt, cached-input, tool-use prompt, candidate, thought, and total token counts); these token counts are not yet persisted in the shared ledger.
- Application-defined daily/monthly request-count and input-character ceilings have been removed as requested. Google provider quotas, rate limits, account billing controls, bounded per-request retries, per-request output-token limits, and emergency stop remain in effect. Removing local ceilings does not raise Google's provider quotas or guarantee API availability.
- The current article-pipeline smoke test remains manual and temporary-storage-only. It does not publish, create WordPress drafts, or activate a schedule.
- No production schedule, public publishing, WordPress write permission, or automatic updates are enabled by this work.

## Safe verification

Run the normal test suite with `python -m pytest -q`. The unit tests use temporary local ledgers and fake clients; they do not call Gemini or the website. The shared ledger tracks requests and input characters; response token metadata is printed in stage diagnostics for cost review. The read-only report can be run with `python -m src.gemini_usage_report` after the ledger has been restored locally.
