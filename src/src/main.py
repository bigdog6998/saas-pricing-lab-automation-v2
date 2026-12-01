from . import config

def main() -> None:
    print("SaaS Pricing Lab starter check")
    print("No website actions were performed.")
    print(f"Automation enabled: {config.AUTOMATION_ENABLED}")
    print(f"Auto-publishing enabled: {config.ALLOW_AUTOPUBLISH}")
    print(f"Auto-updating enabled: {config.ALLOW_AUTOUPDATE}")
    print(f"Outreach enabled: {config.ALLOW_OUTREACH}")

if __name__ == "__main__":
    main()
