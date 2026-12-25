import pytest

from src.topic_idea_lifecycle import transition_idea_status


def sample_idea(**overrides):
    idea = {
        "idea_id": "crm-seat-pricing",
        "title": "How CRM Seat Pricing Works",
        "primary_keyword": "CRM seat pricing",
        "category": "crm-sales",
        "discovered_at": "2026-12-25",
        "status": "proposed",
        "candidate_source_urls": ["https://vendor.example/pricing"],
        "official_source_urls": [],
        "status_reason": "",
    }
    idea.update(overrides)
    return idea


def sample_catalog(idea=None):
    return {"version": 1, "ideas": [idea or sample_idea()]}


def test_transition_returns_updated_catalogue_and_audit_event():
    updated, event = transition_idea_status(
        sample_catalog(),
        "crm-seat-pricing",
        "needs_sources",
        "Candidate page requires official ownership review.",
        "2026-12-25T12:00:00Z",
    )
    assert updated["ideas"][0]["status"] == "needs_sources"
    assert event == {
        "event_type": "idea_status_transition",
        "idea_id": "crm-seat-pricing",
        "from_status": "proposed",
        "to_status": "needs_sources",
        "reason": "Candidate page requires official ownership review.",
        "changed_at": "2026-12-25T12:00:00Z",
    }


def test_source_pending_ideas_can_enter_needs_sources_but_not_validate():
    pending, _ = transition_idea_status(
        sample_catalog(), "crm-seat-pricing", "needs_sources",
        "Need official sources.", "2026-12-25"
    )
    assert pending["ideas"][0]["status"] == "needs_sources"
    with pytest.raises(ValueError, match="official source URLs"):
        transition_idea_status(
            pending, "crm-seat-pricing", "validated",
            "No official sources.", "2026-12-25"
        )


def test_validated_idea_can_be_queued_only_after_official_source_attached():
    idea = sample_idea(
        status="validated",
        official_source_urls=["https://vendor.example/pricing"],
    )
    validated, _ = transition_idea_status(
        sample_catalog(sample_idea()),
        "crm-seat-pricing",
        "needs_sources",
        "Source review started.",
        "2026-12-25",
    )
    # A separate source-verification stage must supply a matching passed report.
    validated["ideas"][0]["official_source_urls"] = [
        "https://vendor.example/pricing"
    ]
    validated, _ = transition_idea_status(
        validated,
        "crm-seat-pricing",
        "validated",
        "Official vendor page ownership and relevance verified.",
        "2026-12-25",
        source_validation={
            "passed": True,
            "official_source_urls": ["https://vendor.example/pricing"],
            "checked_at": "2026-12-25T12:00:00Z",
        },
    )
    updated, event = transition_idea_status(
        validated, "crm-seat-pricing", "queued",
        "Validated job prepared.", "2026-12-25"
    )
    assert updated["ideas"][0]["status"] == "queued"
    assert event["from_status"] == "validated"


def test_terminal_statuses_cannot_be_reopened():
    for status in ("completed", "rejected"):
        with pytest.raises(ValueError, match="not allowed"):
            transition_idea_status(
                sample_catalog(sample_idea(status=status)),
                "crm-seat-pricing", "proposed", "Reopen", "2026-12-25"
            )


def test_transition_rejects_missing_idea_and_bad_metadata():
    with pytest.raises(ValueError, match="does not exist"):
        transition_idea_status(
            sample_catalog(), "missing", "held", "Hold", "2026-12-25"
        )
    with pytest.raises(ValueError, match="reason"):
        transition_idea_status(
            sample_catalog(), "crm-seat-pricing", "held", "", "2026-12-25"
        )
    with pytest.raises(ValueError, match="timestamp"):
        transition_idea_status(
            sample_catalog(), "crm-seat-pricing", "held", "Hold", "", 
        )


def test_transition_does_not_mutate_input_catalogue():
    original = sample_catalog()
    before = {"version": 1, "ideas": [dict(original["ideas"][0])]}
    transition_idea_status(
        original, "crm-seat-pricing", "held", "Needs manual review.",
        "2026-12-25"
    )
    assert original == before
