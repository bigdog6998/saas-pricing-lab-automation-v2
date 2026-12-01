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
