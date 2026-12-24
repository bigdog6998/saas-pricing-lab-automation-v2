import os

def enabled(name: str) -> bool:
    return os.getenv(name, "false").strip().lower() == "true"

AUTOMATION_ENABLED = enabled("AUTOMATION_ENABLED")
ALLOW_AUTOPUBLISH = enabled("ALLOW_AUTOPUBLISH")
ALLOW_PRODUCTION_PUBLISHING = enabled("ALLOW_PRODUCTION_PUBLISHING")
ALLOW_AUTOUPDATE = enabled("ALLOW_AUTOUPDATE")
ALLOW_OUTREACH = enabled("ALLOW_OUTREACH")
ALLOW_WORDPRESS_DRAFTS = enabled("ALLOW_WORDPRESS_DRAFTS")
