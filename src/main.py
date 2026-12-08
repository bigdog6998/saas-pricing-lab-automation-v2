from . import config
from .diagnostics import run_diagnostics


def main() -> None:
    print("SaaS Pricing Lab starter check")

    diagnostics = run_diagnostics()
    print(f"Diagnostics healthy: {diagnostics['healthy']}")
    print(f"Saved topics: {diagnostics['saved_topic_count']}")
    print(f"Registered topics: {diagnostics['registered_topic_count']}")

    counts = diagnostics["status_counts"]
    print(f"Published topics recorded: {counts['published']}")
    print(f"Topics in progress: {counts['in_progress']}")
    print(f"Topics needing editorial review: {counts['needs_review']}")
    print(f"Topics with failures: {len(diagnostics['failures'])}")

    for failure in diagnostics["failures"]:
        print(
            "Recorded failure: "
            f"topic={failure['topic_id']} "
            f"stage={failure.get('stage', 'unknown')} "
            f"type={failure.get('error_type', 'unknown')} "
            f"attempts={failure.get('attempt_count', 0)}"
        )

    for error in diagnostics["errors"]:
        print(f"Diagnostic error: {error['code']}")

    print(f"Automation enabled: {config.AUTOMATION_ENABLED}")
    print(f"Auto-publishing enabled: {config.ALLOW_AUTOPUBLISH}")
    print(f"Auto-updating enabled: {config.ALLOW_AUTOUPDATE}")
    print(f"Outreach enabled: {config.ALLOW_OUTREACH}")
    print(f"WordPress draft creation enabled: {config.ALLOW_WORDPRESS_DRAFTS}")

    if not diagnostics["healthy"]:
        raise RuntimeError("Saved automation state failed diagnostics.")

    if not config.AUTOMATION_ENABLED:
        print("No website actions were performed.")
        return

    from .job_runner import run_configured_job

    result = run_configured_job()
    if result["status"] == "queue_empty":
        print("Article queue: all configured topics are complete.")
        return
    if result["status"] == "queue_needs_review":
        print("Article queue: manual review is required for exhausted topics.")
        held_topics = result["exhausted_topics"] + result["manual_review_topics"]
        print("Topics requiring review: " + ", ".join(held_topics))
        return

    print(f"Article job topic: {result['topic_id']}")
    print(f"Article job status: {result['status']}")
    print(f"WordPress draft created: {result['draft_created']}")
    if result.get("wordpress_post_id") is not None:
        print(f"Verified WordPress draft ID: {result['wordpress_post_id']}")
    print(f"Public publishing performed: {result['published']}")


if __name__ == "__main__":
    main()
