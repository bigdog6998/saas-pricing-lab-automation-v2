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
- Leave **Schedule future WordPress posts** off to save the results as drafts.
- Turn it on only when you want WordPress to schedule the posts.
- Choose 4, 5, or 6 hours between scheduled releases.

WordPress future posts are dated in UTC and published by WordPress when their scheduled time arrives. GitHub does not need to run every four to six hours to release each queued post.

## Safety
- The workflow is manual only; pushing code runs a syntax check, not article generation.
- No articles are generated and no WordPress posts are created by a code push.
- Scheduling is off by default.
- No secrets are created, edited, deleted, or rotated by this project.
- The workflow uses the existing `GEMINI_API_KEY`, `WP_USER`, and `WP_PRODUCTION_APP_PASSWORD` (with the existing `WP_APP_PASSWORD` as fallback).
- Target site is `https://saaspricinglab.com`.

## Batch size
The workflow accepts up to 25 articles per run to keep runs manageable. Repeat batches to build a backlog of 100–1,000. The schedule spacing applies across articles created within each batch; a later batch starts its schedule 15 minutes after that run begins.

## Local syntax check
```bash
python -m py_compile article_bot.py
```
