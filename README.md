# SaaS Pricing Lab — Article Automation

The automation discovers a new SaaS topic, researches it using web sources, writes and reviews an article, then saves an approved result as a WordPress draft.

## Article requirements

- Final article length: 800–3,500 words.
- At least one usable source is required; three or more independent sources are preferred when available.
- No direct quotations, quotation-marked source wording, or blockquotes.
- Any stated price must match the fetched source and be explained in the same paragraph: the product and plan, billing basis, and source-supported features, seats, usage, limits, support, and entitlements included. Do not infer missing inclusions.
- Include a dedicated **What to Check Before You Decide** or **Questions to Ask** section with 4–5 concrete buyer or operator checks.
- Originality review is separate from factual review. The configured originality target is 25%; there is no AI-writing detector gate.
- Topic uniqueness is checked against the full WordPress inventory and persistent topic history, including rejected concepts. Similar reader problems, angles, and outlines are not acceptable substitutes for new ideas.

## Run it

1. Open GitHub Actions → **SaaS Pricing Lab Articles** → **Run workflow**.
2. For a normal batch, choose the article count (1–25).
3. For the six-hour campaign, select **Continuous six-hour mode**. The workflow runs separate batches of five and saves drafts only.
4. After a campaign has saved its checkpoint to the `topic-history` branch, select **Resume campaign** to continue after the last fully completed batch.

If a five-article batch fails completely, the campaign stops instead of moving the checkpoint past that failed batch. The checkpoint and topic history are saved by the workflow's final recovery steps. Resuming retries the failed batch number. The normal full WordPress inventory check runs before each post write, so a draft accepted before an interruption is checked before any retry.

A fresh run without **Resume campaign** starts a new campaign batch sequence. The persistent topic history is still restored and used for duplicate protection.

## WordPress and publishing safety

- The automation targets only `https://saaspricinglab.com`.
- Generated articles are saved as drafts.
- Scheduling and automatic publishing remain disabled.
- A production permission test creates a clearly labelled test draft and test media item; do not run it without explicit approval and plan to remove both test items afterward.
- Code pushes and pull requests run syntax checks and tests only; they do not generate articles or write to WordPress.
- The automation does not create, edit, delete, or rotate repository secrets.

## Scale and storage

There is no lifetime article or draft ceiling. The system maintains an unbounded topic history and reports when the compressed archive reaches its 100 MiB monitoring threshold. WordPress remains the source of truth for existing posts and drafts.

## Verification and reports

Each production run verifies WordPress draft records through the REST API and uploads a run-report artifact containing batch outcomes, verified draft counts, topic-history status, storage warnings, and provider-reported Gemini token usage when available. Token usage is reported without logging prompts, article text, API keys, or response bodies.

## Local syntax check

```bash
python -m py_compile article_bot.py topic_history_store.py operations_guard.py ops_control.py wordpress_draft_verifier.py
python -m unittest discover -s tests -v
```
