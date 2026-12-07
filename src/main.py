from . import config
from .diagnostics import run_diagnostics


def main() -> None:
    print("SaaS Pricing Lab starter check")
    print("No website actions were performed.")

    diagnostics = run_diagnostics()
    print(f"Diagnostics healthy: {diagnostics['healthy']}")
    print(f"Saved topics: {diagnostics['saved_topic_count']}")
    print(f"Registered topics: {diagnostics['registered_topic_count']}")

    counts = diagnostics["status_counts"]
    print(f"Published topics recorded: {counts['published']}")
    print(f"Topics in progress: {counts['in_progress']}")
    print(f"Topics with failures: {len(diagnostics['failures'])}")

    for failure in diagnostics["failures"]:
        print(
            "Recorded failure: "
            f"topic={failure['topic_id']} "
            f"stage={failure.get('stage', 'unknown')} "
            f"type={failure.get('error_type', 'unknown')}"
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


if __name__ == "__main__":
    main()
