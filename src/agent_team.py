"""Low-cost, permission-bounded agent team for SaaS Pricing Lab.

The roles below are deterministic coordinators over existing reports. They do
not create separate model calls. Only an explicitly approved content workflow
may use the existing Gemini evidence-audit path; this module itself is offline.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any


# Fifteen named roles are grouped into five execution pools to avoid duplicating
# prompts, model calls, state, and maintenance.
ROLE_TO_POOL = {
    "ceo_operations_manager": "executive",
    "chief_strategy_officer": "executive",
    "project_manager": "executive",
    "research_director": "content_intelligence",
    "content_strategy_manager": "content_intelligence",
    "seo_specialist": "content_intelligence",
    "article_writer": "content_production",
    "editorial_editor": "content_production",
    "independent_fact_checker": "content_production",
    "content_refresh_manager": "content_intelligence",
    "senior_engineer_debugger": "platform_reliability",
    "website_health_performance_engineer": "platform_reliability",
    "backup_disaster_recovery_manager": "platform_reliability",
    "security_privacy_officer": "platform_reliability",
    "adsense_growth_manager": "growth_compliance",
}
ROLE_DESCRIPTIONS = {
    "ceo_operations_manager": "Summarizes operations, assigns priorities, and coordinates departments.",
    "chief_strategy_officer": "Plans long-term site direction using verified performance and market evidence.",
    "project_manager": "Tracks tasks, dependencies, deadlines, blockers, and approvals.",
    "research_director": "Coordinates official-source research and source-quality review.",
    "content_strategy_manager": "Plans topic clusters, editorial coverage, and duplicate avoidance.",
    "seo_specialist": "Reviews search intent, on-page SEO, headings, and internal-link opportunities.",
    "article_writer": "Drafts from approved research without inventing missing facts.",
    "editorial_editor": "Reviews clarity, structure, readability, and usefulness.",
    "independent_fact_checker": "Checks claim-level evidence using the existing evidence-audit result.",
    "content_refresh_manager": "Flags aging or changed source records for human-reviewed refresh.",
    "senior_engineer_debugger": "Triage sanitized failures, prepare testable fix proposals, and create handoff reports.",
    "website_health_performance_engineer": "Reviews supplied uptime, speed, accessibility, and technical-health snapshots.",
    "backup_disaster_recovery_manager": "Reviews backup diagnostics, integrity, storage, and restore-drill results.",
    "security_privacy_officer": "Reviews security and privacy findings without accessing or revealing secrets.",
    "adsense_growth_manager": "Reviews policy readiness, Search Console, and AdSense metrics when connected.",
}
POOL_ROLES = {
    "executive": ("ceo_operations_manager", "chief_strategy_officer", "project_manager"),
    "content_intelligence": ("research_director", "content_strategy_manager", "seo_specialist", "content_refresh_manager"),
    "content_production": ("article_writer", "editorial_editor", "independent_fact_checker"),
    "platform_reliability": ("senior_engineer_debugger", "website_health_performance_engineer", "backup_disaster_recovery_manager", "security_privacy_officer"),
    "growth_compliance": ("adsense_growth_manager",),
}
# Explicitly advisory capabilities. No pool is allowed to merge, deploy,
# publish, modify WordPress, change budgets, or access secrets.
POOL_CAPABILITIES = {
    "executive": ("read_reports", "prioritize", "prepare_status_brief"),
    "content_intelligence": ("review_existing_research", "propose_topics", "review_seo"),
    "content_production": ("draft_from_approved_evidence", "review_content", "report_quality"),
    "platform_reliability": ("read_sanitized_diagnostics", "prepare_fix_proposal", "prepare_test_plan"),
    "growth_compliance": ("review_supplied_metrics", "review_policy_readiness", "report_missing_integrations"),
}
FORBIDDEN_CAPABILITIES = frozenset({
    "read_secrets", "print_secrets", "change_api_budget", "spend_money",
    "merge_pull_request", "deploy", "publish_publicly", "write_production_wordpress",
    "delete_backups", "disable_quality_gates", "override_safety_rejection",
    "send_outreach",
})
SECRET_PATTERNS = (
    re.compile(r"AIza[0-9A-Za-z_-]{20,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9_]{16,}"),
    re.compile(r"(?i)(?:password|api[_ -]?key|access[_ -]?token)\s*[:=]\s*[^\s,;]+"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
)
MAX_REPORT_CHARS = 12_000
MAX_ITEMS = 50


def sanitize_text(value: Any, limit: int = 1200) -> str:
    """Bound and redact text before it enters an engineering handoff."""
    if not isinstance(value, str):
        return ""
    result = value[:limit]
    for pattern in SECRET_PATTERNS:
        result = pattern.sub("[REDACTED]", result)
    return result


def sanitize_failure(failure: dict) -> dict:
    if not isinstance(failure, dict):
        raise ValueError("Failure record must be an object.")
    return {
        "topic_id": sanitize_text(failure.get("topic_id"), 100),
        "stage": sanitize_text(failure.get("stage"), 80),
        "error_type": sanitize_text(failure.get("error_type"), 100),
        "message": sanitize_text(failure.get("message"), 1000),
        "attempt_count": (
            failure.get("attempt_count")
            if isinstance(failure.get("attempt_count"), int)
            and not isinstance(failure.get("attempt_count"), bool)
            and 0 <= failure.get("attempt_count") <= 1000 else None
        ),
    }


def build_engineering_handoff(diagnostics: dict, test_summary: dict | None = None) -> dict:
    """Create a portable, redacted report; never executes code or changes GitHub."""
    if not isinstance(diagnostics, dict):
        raise ValueError("Diagnostics must be an object.")
    failures = diagnostics.get("failures", [])
    if not isinstance(failures, list) or len(failures) > MAX_ITEMS:
        raise ValueError("Failure inventory is invalid or exceeds the report limit.")
    errors = diagnostics.get("errors", [])
    if not isinstance(errors, list) or len(errors) > MAX_ITEMS:
        raise ValueError("Diagnostic errors are invalid or exceed the report limit.")
    report = {
        "schema_version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "report_type": "engineering_handoff",
        "source": "sanitized_local_diagnostics",
        "healthy": diagnostics.get("healthy") if isinstance(diagnostics.get("healthy"), bool) else None,
        "failures": [sanitize_failure(item) for item in failures],
        "diagnostic_errors": [sanitize_text(item.get("code") if isinstance(item, dict) else item, 100) for item in errors],
        "test_summary": {
            "status": sanitize_text(test_summary.get("status"), 40),
            "passed": test_summary.get("passed") if isinstance(test_summary.get("passed"), int) else None,
            "failed": test_summary.get("failed") if isinstance(test_summary.get("failed"), int) else None,
        } if isinstance(test_summary, dict) else None,
        "limitations": [
            "No secrets, credentials, raw environment variables, or full article bodies are included.",
            "This report does not access GitHub logs or open a pull request.",
            "A human must review any proposed patch before merge or deployment.",
        ],
        "permitted_next_steps": ["reproduce_with_offline_fixture", "write_regression_test", "prepare_patch_for_review"],
        "prohibited_actions": sorted(FORBIDDEN_CAPABILITIES),
    }
    encoded = json.dumps(report, sort_keys=True)
    if len(encoded) > MAX_REPORT_CHARS:
        raise ValueError("Engineering handoff exceeds its size limit.")
    return report


def validate_engineering_proposal(proposal: dict) -> dict:
    """Check a proposal's declared actions against the least-privilege policy."""
    if not isinstance(proposal, dict):
        raise ValueError("Engineering proposal must be an object.")
    actions = proposal.get("actions", [])
    if not isinstance(actions, list) or len(actions) > 30:
        raise ValueError("Proposal actions must be a bounded list.")
    # A malformed action must not disappear during normalization: silently
    # dropping it could make a mixed safe/unsafe proposal appear approved.
    malformed_action_count = sum(not isinstance(item, str) for item in actions)
    requested = sorted({item for item in actions if isinstance(item, str)})
    denied = sorted(set(requested) & FORBIDDEN_CAPABILITIES)
    unknown = sorted(set(requested) - {
        "read_reports", "read_sanitized_diagnostics", "reproduce_with_offline_fixture",
        "write_regression_test", "prepare_patch_for_review", "prepare_test_plan",
        "open_review_only_pull_request", "review_existing_research", "propose_topics",
        "review_seo", "draft_from_approved_evidence", "review_content", "report_quality",
        "prioritize", "prepare_status_brief", "review_supplied_metrics",
        "review_policy_readiness", "report_missing_integrations",
    })
    return {
        "approved_for_advisory_work": not denied and not unknown and malformed_action_count == 0,
        "denied_actions": denied,
        "unknown_actions": unknown,
        "malformed_action_count": malformed_action_count,
        "requires_human_approval": True,
        "may_merge_or_deploy": False,
    }


def build_operations_brief(diagnostics: dict, assistant_report: dict | None = None,
                           performance_report: dict | None = None,
                           backup_report: dict | None = None) -> dict:
    """CEO-style deterministic summary over reports already produced elsewhere."""
    if not isinstance(diagnostics, dict):
        raise ValueError("Operations diagnostics must be an object.")
    failures = diagnostics.get("failures", [])
    if not isinstance(failures, list):
        raise ValueError("Operations failure inventory is malformed.")
    assistant_report = assistant_report if isinstance(assistant_report, dict) else {}
    performance_report = performance_report if isinstance(performance_report, dict) else {}
    backup_report = backup_report if isinstance(backup_report, dict) else {}
    priorities = []
    if diagnostics.get("healthy") is False or failures:
        priorities.append({"priority": "high", "area": "reliability", "reason": "Diagnostics report failures; review the sanitized engineering handoff."})
    if assistant_report.get("passed") is False:
        priorities.append({"priority": "high", "area": "content_quality", "reason": "The existing quality suite did not approve the content."})
    if backup_report.get("status") not in (None, "success", "verified"):
        priorities.append({"priority": "high", "area": "backup", "reason": "Backup status is missing or not verified."})
    if performance_report.get("status") in (None, "not_configured"):
        priorities.append({"priority": "normal", "area": "analytics", "reason": "Traffic and revenue metrics are not connected; no growth conclusions can be drawn."})
    if not priorities:
        priorities.append({"priority": "normal", "area": "operations", "reason": "No supplied report currently identifies an urgent issue."})
    return {
        "schema_version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "status": "attention_required" if any(p["priority"] == "high" for p in priorities) else "informational",
        "priorities": priorities[:10],
        "metrics_available": bool(performance_report.get("status") == "pass"),
        "human_approval_required_for_changes": True,
        "limitations": [
            "Uses only supplied reports; it does not continuously monitor the website.",
            "Does not make external model calls or invent missing traffic, revenue, or policy data.",
            "Cannot override specialist quality, security, or publishing gates.",
        ],
    }


def agent_team_manifest() -> dict:
    return {
        "roles": [
            {"id": role, "pool": pool, "description": ROLE_DESCRIPTIONS[role]}
            for role, pool in ROLE_TO_POOL.items()
        ],
        "execution_pools": {name: list(roles) for name, roles in POOL_ROLES.items()},
        "pool_capabilities": {name: list(caps) for name, caps in POOL_CAPABILITIES.items()},
        "separate_model_calls_added": 0,
        "default_mode": "offline_advisory",
        "human_approval_required": True,
        "forbidden_capabilities": sorted(FORBIDDEN_CAPABILITIES),
    }
