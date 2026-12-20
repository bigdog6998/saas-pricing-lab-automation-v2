# Shared Gemini budget and multi-site operating model

## What this change provides

- One repository-wide request/input-character ledger for Gemini calls.
- Shared usage accounting for attempted requests and input characters; there are no hard local daily/monthly request or character caps.
- Per-site attribution using the `GEMINI_SITE_ID` environment variable.
- Automatic in-memory migration of a valid version-1 ledger to version 2 without discarding aggregate day/month counters.
- A required shared GitHub Actions artifact named `gemini-usage-state`.
- Repository-wide workflow serialization through the concurrency group `gemini-global-usage-ledger-v2`.
- Retry attempts and model fallbacks are counted before each generation request.
- SDK-internal retries are disabled (`HttpRetryOptions(attempts=1)`); the shared retry wrapper owns up to three total attempts (two retries), uses bounded exponential backoff with jitter, and permits at most one distinct fallback attempt.
- CountTokens preflights are used before research, readiness recovery, source discovery, evidence audit, article writing, quote correction, and article repair. They are not generation requests and do not consume billed model input/output tokens.
- Per-stage prompt ceilings are: research 36,000 tokens; readiness 16,000; source discovery 10,000; evidence audit 18,000; article writer 24,000; quote correction 10,000; article repair 12,000. An unverified or oversized prompt fails closed before generation.
- A read-only usage report that never reads or prints API credentials.
- A validated, secret-free site registry with SaaS Pricing Lab as the only entry and all activation permissions disabled.

## Critical integration contract

Every GitHub Actions workflow that can make a Gemini request in this repository MUST:

1. Use the exact concurrency group `gemini-global-usage-ledger-v2` with `cancel-in-progress: false`.
2. Restore the newest valid `gemini-usage-state` artifact from completed runs on the `main` branch before making any Gemini request.
3. Refuse to run if no ledger exists, unless a human explicitly approves the one-time initialization.
4. Set a deliberate `GEMINI_SITE_ID` for the site/job (lowercase letters, digits, dot, underscore, hyphen; 1–64 characters).
5. Upload the updated `data/gemini_usage.json` as `gemini-usage-state` even after a handled job failure.
6. Never run Gemini work on a feature branch or pull request using the production API key.

The concurrency group is the serialization mechanism for the artifact read/modify/write cycle. The local file lock protects reservations made by processes on the same runner. A workflow that omits the shared concurrency group or artifact restore/save contract is outside the global budget guarantee.

## Multi-site use

The starting registry is `config/sites.json`; it currently contains only SaaS Pricing Lab, with `enabled`, `automation_enabled`, and `publishing_enabled` all false. The validator rejects duplicate site IDs/domains, unsafe URLs, and permission combinations that would activate a disabled site. Adding a registry entry does not itself activate a site.

For multiple sites operated from this same GitHub repository, assign each site a distinct `GEMINI_SITE_ID`, such as `saas-pricing-lab`, `site-two`, or `site-three`. All sites share the same usage ledger, while the version-2 ledger separately records each site's daily and monthly request and input-character totals.

Do not copy this repository into several independent repositories and assume their artifacts are shared. GitHub Actions artifacts and concurrency groups are repository-scoped. A true cross-repository shared budget requires a central transactional service (for example, a database with atomic conditional updates or a dedicated budget API) and credentials for that service. Dropbox file storage by itself is not a safe substitute for atomic multi-writer reservations. Until that service exists, keep all Gemini-using site jobs in this repository and follow the integration contract above.

## Current limitations and launch gates

- The shared artifact is retained for 90 days. A missing/expired artifact fails closed; it must never be silently replaced with an empty ledger.
- A hard runner termination can prevent artifact upload. Keep the last completed artifact and use the explicit initialization gate only after investigating the missing history.
- GitHub concurrency serializes this repository's participating workflows; it does not coordinate other repositories, local computers, or external applications.
- The ledger counts attempted generation requests and input characters for visibility, not token usage or provider charges. Per-stage prompt ceilings are safety limits, not aggregate daily/monthly token or dollar caps. The ledger does not account for Search Grounding charges outside this SDK path.
- The local ledger is accounting and attribution only. It does not limit aggregate request counts, input characters, tokens, or dollars. Per-call token ceilings are enforced separately in the model stages. Google provider quotas and billing still apply.
- The current article-pipeline smoke test remains manual and temporary-storage-only. It does not publish, create WordPress drafts, or activate a schedule.
- No production schedule, public publishing, WordPress write permission, or automatic updates are enabled by this work.

## Safe verification

Run the normal test suite with `python -m pytest -q`. The unit tests use temporary local ledgers and fake clients; they do not call Gemini or the website. The read-only report can be run with `python -m src.gemini_usage_report` after the ledger has been restored locally.
