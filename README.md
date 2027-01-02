# SaaS Pricing Lab — Simple Article System

A small workflow: find one fresh SaaS topic, research it with Google Search grounding, write a practical article, check it against fetched sources, then save it to WordPress.

## How it works
- Model: Gemini 3.5 Flash-Lite (low-cost Flash-Lite tier).
- One article workflow; no multi-agent pipeline or topic approval queue.
- Minimum 300 words.
- One strong source is acceptable; 3+ independent sources are preferred when available.
- Price wording must match fetched source text exactly. Unverifiable prices fail the article.
- Quotes must be exact; the writer is instructed to avoid unnecessary quotes.
- Failed articles are skipped and the batch continues.
- Existing WordPress post titles are checked to reduce duplicates.

## Run it
GitHub Actions → **SaaS Pricing Lab Articles** → **Run workflow**.

- Choose 1–25 articles per batch.
- Every workflow run saves **drafts only**. Publishing and scheduling are disabled in the automation workflow.
- Select **Continuous six-hour mode** in the main article workflow for repeated batches of five.
- Each run verifies WordPress draft status through the REST API and saves a run report artifact.

## Safety
- The workflow is manual only; pushing code runs a syntax check, not article generation.
- No articles are generated and no WordPress posts are created by a code push.
- Scheduling and automatic publishing are blocked by the workflow safety preflight.
- No secrets are created, edited, deleted, or rotated by this project.
- The workflow uses the existing `GEMINI_API_KEY`, `WP_USER`, and `WP_PRODUCTION_APP_PASSWORD`.
- Target site is `https://saaspricinglab.com`.

## Batch size
The workflow accepts up to 25 articles per run to keep runs manageable. Repeat batches as needed; there is no lifetime article or draft ceiling. Duplicate protection checks the complete WordPress inventory and persistent topic history.

## Local syntax check
```bash
python -m py_compile article_bot.py
```
