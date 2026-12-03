from . import config
from .progress_store import load_progress


def main() -> None:
    print("SaaS Pricing Lab starter check")
    print("No website actions were performed.")

    progress = load_progress()
    topics = progress["topics"]

    print(f"Saved topics: {len(topics)}")

    published = sum(
        1 for topic in topics.values()
        if topic["status"] == "published"
    )

    unfinished = sum(
        1 for topic in topics.values()
        if topic["status"] == "in_progress"
    )

    print(f"Published topics recorded: {published}")
    print(f"Topics in progress: {unfinished}")

    print(f"Automation enabled: {config.AUTOMATION_ENABLED}")
    print(f"Auto-publishing enabled: {config.ALLOW_AUTOPUBLISH}")
    print(f"Auto-updating enabled: {config.ALLOW_AUTOUPDATE}")
    print(f"Outreach enabled: {config.ALLOW_OUTREACH}")


if __name__ == "__main__":
    main()
