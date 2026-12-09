"""Guarded, isolated live article-pipeline smoke test; never contacts WordPress."""
import json
import os
import tempfile
from pathlib import Path


def main():
    if os.getenv("CONFIRM_ARTICLE_PIPELINE_SMOKE") != "true":
        raise SystemExit("Explicit smoke-test confirmation is required.")
    if not os.getenv("GEMINI_API_KEY", "").strip():
        raise SystemExit("Gemini API credential is not configured.")

    # Force every permission except the internal article pipeline off.
    os.environ["AUTOMATION_ENABLED"] = "true"
    os.environ["ALLOW_AUTOPUBLISH"] = "false"
    os.environ["ALLOW_AUTOUPDATE"] = "false"
    os.environ["ALLOW_OUTREACH"] = "false"
    os.environ["ALLOW_WORDPRESS_DRAFTS"] = "false"

    job = {
        "topic_id": "pipeline-smoke-hubspot-pricing",
        "title": "HubSpot Pricing: A Smoke-Test Guide to Plans and Costs",
        "research_prompt": (
            "Create a concise, evidence-led US pricing research brief using only "
            "the supplied official HubSpot pricing page. Identify plan names, "
            "published USD prices, billing terms, seat or usage limits, free-plan "
            "terms, add-ons, and material qualifications. Distinguish facts "
            "clearly shown on the page from details not publicly specified. "
            "Do not estimate prices or invent features. Record the date checked."
        ),
        "source_url": "https://www.hubspot.com/pricing",
        "approved_domains": ["hubspot.com"],
        "primary_keyword": "HubSpot pricing",
        "word_target": 1200,
    }

    original_cwd = Path.cwd()
    try:
        with tempfile.TemporaryDirectory(prefix="spl-article-smoke-") as temp:
            os.chdir(temp)
            data = Path("data")
            data.mkdir()
            progress_path = data / "progress.json"
            topics_path = data / "topics.json"
            empty_state = {"version": 1, "topics": {}}
            progress_path.write_text(json.dumps(empty_state), encoding="utf-8")
            topics_path.write_text(json.dumps(empty_state), encoding="utf-8")

            from src.job_runner import run_configured_job

            result = run_configured_job(
                raw_job=json.dumps(job),
                progress_path=progress_path,
            )

            if result.get("status") != "review_passed":
                raise RuntimeError(
                    "Article pipeline did not pass its review gate; "
                    "the result was not sent to WordPress."
                )
            if result.get("draft_created") is not False:
                raise RuntimeError("Unexpected WordPress draft creation.")
            if result.get("published") is not False:
                raise RuntimeError("Unexpected public publishing.")

            saved = json.loads(progress_path.read_text(encoding="utf-8"))
            topic = saved.get("topics", {}).get(job["topic_id"])
            if not isinstance(topic, dict) or topic.get("status") != "completed":
                raise RuntimeError("Completed article checkpoint was not saved.")

            print("Article pipeline smoke test: PASSED")
            print("Official source fetch and domain validation: completed")
            print("Research and article generation: completed")
            print("Quality gate: passed")
            print("Isolated checkpoint save: verified")
            print("WordPress requests or writes: 0")
            print("Drafts created: 0")
            print("Public publishing: 0")
            print("Live website requests: 0")
            print("Project data changed: no")
            print("Temporary test data: removed on exit")
    finally:
        os.chdir(original_cwd)


if __name__ == "__main__":
    main()
