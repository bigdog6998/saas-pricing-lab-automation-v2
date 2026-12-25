"""Explicit, auditable state transitions for inert topic ideas.

This pure helper never performs discovery, source fetching, queue writes, or
article execution. The returned event must be appended to a separate audit log
by a future persistence adapter; callers must not silently discard it.
"""
from copy import deepcopy

from .topic_idea_catalog import validate_catalog, IDEA_STATUSES


ALLOWED_TRANSITIONS = {
    "proposed": {"needs_sources", "held", "rejected"},
    "needs_sources": {"proposed", "validated", "held", "rejected"},
    "validated": {"queued", "held", "rejected"},
    "queued": {"completed", "held"},
    "held": {"proposed", "needs_sources", "validated", "rejected"},
    "completed": set(),
    "rejected": set(),
}


def transition_idea_status(
    catalog, idea_id, new_status, reason, changed_at, source_validation=None
):
    """Return an updated catalogue and an append-only transition event."""
    current = validate_catalog(catalog)
    if not isinstance(idea_id, str) or not idea_id.strip():
        raise ValueError("A topic idea ID is required.")
    if new_status not in IDEA_STATUSES:
        raise ValueError("The requested topic idea status is invalid.")
    if (
        not isinstance(reason, str)
        or not reason.strip()
        or len(reason) > 500
        or any(ord(char) < 32 for char in reason)
    ):
        raise ValueError("A bounded transition reason is required.")
    if (
        not isinstance(changed_at, str)
        or not changed_at.strip()
        or len(changed_at) > 80
        or any(ord(char) < 32 for char in changed_at)
    ):
        raise ValueError("A transition timestamp is required.")

    updated = deepcopy(current)
    matches = [
        idea for idea in updated["ideas"]
        if idea["idea_id"] == idea_id
    ]
    if len(matches) != 1:
        raise ValueError("The requested topic idea does not exist exactly once.")
    idea = matches[0]
    previous_status = idea["status"]

    if new_status not in ALLOWED_TRANSITIONS[previous_status]:
        raise ValueError(
            f"Transition from {previous_status} to {new_status} is not allowed."
        )
    if new_status == "validated":
        if not idea["official_source_urls"]:
            raise ValueError(
                "An idea cannot be validated without official source URLs."
            )
        if not isinstance(source_validation, dict) or set(source_validation) != {
            "passed", "official_source_urls", "checked_at"
        }:
            raise ValueError("A complete official source-validation report is required.")
        if source_validation.get("passed") is not True:
            raise ValueError("Official source validation did not pass.")
        if source_validation.get("official_source_urls") != idea["official_source_urls"]:
            raise ValueError("Validated official source URLs do not match the catalogue.")
        checked_at = source_validation.get("checked_at")
        if not isinstance(checked_at, str) or not checked_at.strip():
            raise ValueError("A source-validation timestamp is required.")
    if new_status == "queued" and previous_status != "validated":
        raise ValueError("Only validated ideas may be queued.")
    if new_status == "completed" and previous_status != "queued":
        raise ValueError("Only queued ideas may be completed.")

    idea["status"] = new_status
    idea["status_reason"] = reason.strip()
    updated = validate_catalog(updated)
    event = {
        "event_type": "idea_status_transition",
        "idea_id": idea_id,
        "from_status": previous_status,
        "to_status": new_status,
        "reason": reason.strip(),
        "changed_at": changed_at.strip(),
    }
    return updated, event
