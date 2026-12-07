# SaaS Pricing Lab Automation

A safe starter repository for the SaaS Pricing Lab website automation project.

## Current status

This is a starter scaffold only. It does not publish, update, email, or change the website.

All automation permissions are disabled by default. Keep them disabled until the research,
quality checks, backups, monitoring, and WordPress integration have been implemented and tested.

## Repository layout

- `src/` — application code
- `tests/` — safety tests
- `.github/workflows/` — GitHub Actions workflow
- `.env.example` — names of settings needed later (no real secrets)

## Local test

```bash
python -m pip install -r requirements.txt
python -m pytest -q
python -m src.main
```

## WordPress draft safety component

A draft-only WordPress client is available in `src/wordpress_client.py`, with a
separate guarded handoff in `src/wordpress_publisher.py`.

- Draft creation is disabled unless `ALLOW_WORDPRESS_DRAFTS=true` is explicitly set.
- WordPress credentials must be supplied through protected environment secrets:
  `WP_URL`, `WP_USER`, and `WP_APP_PASSWORD`.
- The client only sends posts with WordPress status `draft`; it has no public-publish operation.
- A deterministic topic slug is checked before creation. Existing content must match exactly.
- If a create request times out or returns an ambiguous server result, the client checks WordPress before taking any further action and never blindly repeats the create request.
- Generated Markdown is converted to HTML and sanitized with an allowlist before it is sent to WordPress.\n- A returned WordPress post ID is accepted only after a remote read-back verifies the ID, slug, title, and content.
- The normal GitHub Actions workflow does not call this component. The website remains untouched until a separately reviewed workflow and explicit approval are provided.

The component is tested with simulated WordPress responses; no live WordPress credentials or website requests are used by the test suite.
