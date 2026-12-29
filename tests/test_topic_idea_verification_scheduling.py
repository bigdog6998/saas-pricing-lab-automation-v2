from src.topic_idea_catalog import save_catalog, load_catalog
from src.topic_idea_audit import append_audit_event
from scripts.verify_topic_ideas import run_verification_pass


def _idea(idea_id, status, url="https://www.hubspot.com/pricing"):
    return {
        "idea_id": idea_id,
        "title": "HubSpot CRM Customer Relationship Management Pricing and Plans",
        "primary_keyword": "hubspot crm customer relationship management pricing",
        "category": "crm-sales",
        "discovered_at": "2026-12-25T00:00:00Z",
        "status": status,
        "candidate_source_urls": [url],
        "official_source_urls": [],
        "status_reason": "test",
    }


def _fetch(url, approved_domains):
    return {
        "source_url": url,
        "checked_at": "2026-12-25T12:00:00Z",
        "content": (
            "HubSpot CRM pricing plans include monthly and annual billing. "
            "Review customer relationship management features and seat limits."
        ),
    }


def _failure(audit_path, idea_id, checked_at):
    append_audit_event({
        "event_type": "idea_source_verification_failed",
        "idea_id": idea_id,
        "checked_at": checked_at,
        "failures": [{
            "url": "https://www.g2.com/categories/crm/pricing",
            "reason": "not official",
            "retryable": False,
        }],
    }, audit_path)


def _recent_success(audit_path, idea_id, checked_at):
    append_audit_event({
        "event_type": "idea_source_reverification_passed",
        "idea_id": idea_id,
        "checked_at": checked_at,
        "official_source_urls": ["https://www.hubspot.com/pricing"],
    }, audit_path)


def test_new_proposals_are_checked_before_recently_failed_ideas(tmp_path, monkeypatch):
    import scripts.verify_topic_ideas as runner

    catalog_path = tmp_path / "catalog.json"
    audit_path = tmp_path / "audit.json"
    old = _idea("hubspot-old-needs-sources-123456", "needs_sources")
    new = _idea("hubspot-new-proposal-123456", "proposed")
    save_catalog({"version": 1, "ideas": [old, new]}, catalog_path)
    _failure(audit_path, old["idea_id"], "2026-12-25T11:00:00Z")
    monkeypatch.setattr(runner, "MAX_IDEAS_PER_PASS", 1)

    result = run_verification_pass(
        catalog_path, audit_path, fetcher=_fetch,
        checked_at="2026-12-25T12:00:00Z",
    )
    saved = load_catalog(catalog_path)
    statuses = {idea["idea_id"]: idea["status"] for idea in saved["ideas"]}

    assert result["ideas_checked"] == 1
    assert result["ideas_validated"] == 1
    assert result["ideas_skipped_recent_failures"] == 1
    assert statuses[old["idea_id"]] == "needs_sources"
    assert statuses[new["idea_id"]] == "validated"


def test_recently_failed_idea_is_skipped_until_seven_day_cooldown_expires(tmp_path):
    catalog_path = tmp_path / "catalog.json"
    audit_path = tmp_path / "audit.json"
    old = _idea("hubspot-old-needs-sources-123456", "needs_sources")
    save_catalog({"version": 1, "ideas": [old]}, catalog_path)
    _failure(audit_path, old["idea_id"], "2026-12-20T12:00:00Z")

    result = run_verification_pass(
        catalog_path, audit_path, fetcher=_fetch,
        checked_at="2026-12-25T12:00:00Z",
    )

    assert result["ideas_checked"] == 0
    assert result["ideas_skipped_recent_failures"] == 1
    assert result["audit_events_added"] == 0


def test_failed_idea_is_eligible_after_cooldown(tmp_path):
    catalog_path = tmp_path / "catalog.json"
    audit_path = tmp_path / "audit.json"
    old = _idea("hubspot-old-needs-sources-123456", "needs_sources")
    save_catalog({"version": 1, "ideas": [old]}, catalog_path)
    _failure(audit_path, old["idea_id"], "2026-12-10T12:00:00Z")

    result = run_verification_pass(
        catalog_path, audit_path, fetcher=_fetch,
        checked_at="2026-12-25T12:00:00Z",
    )
    saved = load_catalog(catalog_path)
    assert result["ideas_checked"] == 1
    assert result["ideas_validated"] == 1
    assert saved["ideas"][0]["status"] == "validated"


def test_recently_validated_ideas_do_not_starve_unverified_candidates(tmp_path, monkeypatch):
    import scripts.verify_topic_ideas as runner

    catalog_path = tmp_path / "catalog.json"
    audit_path = tmp_path / "audit.json"
    validated = _idea("hubspot-validated-123456", "validated")
    pending = _idea("hubspot-pending-123456", "needs_sources")
    save_catalog({"version": 1, "ideas": [validated, pending]}, catalog_path)
    _recent_success(audit_path, validated["idea_id"], "2026-12-25T11:00:00Z")
    monkeypatch.setattr(runner, "MAX_IDEAS_PER_PASS", 1)

    result = run_verification_pass(
        catalog_path, audit_path, fetcher=_fetch,
        checked_at="2026-12-25T12:00:00Z",
    )
    saved = load_catalog(catalog_path)
    statuses = {idea["idea_id"]: idea["status"] for idea in saved["ideas"]}

    assert result["ideas_checked"] == 1
    assert result["ideas_validated"] == 1
    assert result["ideas_skipped_recent_reverifications"] == 1
    assert statuses[pending["idea_id"]] == "validated"
    assert statuses[validated["idea_id"]] == "validated"


def test_validated_idea_becomes_eligible_for_recheck_after_thirty_days(tmp_path):
    catalog_path = tmp_path / "catalog.json"
    audit_path = tmp_path / "audit.json"
    validated = _idea("hubspot-validated-123456", "validated")
    save_catalog({"version": 1, "ideas": [validated]}, catalog_path)
    _recent_success(audit_path, validated["idea_id"], "2026-11-20T12:00:00Z")

    result = run_verification_pass(
        catalog_path, audit_path, fetcher=_fetch,
        checked_at="2026-12-25T12:00:00Z",
    )

    assert result["ideas_checked"] == 1
    assert result["ideas_validated"] == 1
    assert result["ideas_skipped_recent_reverifications"] == 0


def test_transient_failure_is_eligible_after_six_hour_cooldown(tmp_path):
    catalog_path = tmp_path / "catalog.json"
    audit_path = tmp_path / "audit.json"
    idea = _idea("hubspot-transient-needs-sources-123456", "needs_sources")
    save_catalog({"version": 1, "ideas": [idea]}, catalog_path)
    append_audit_event({
        "event_type": "idea_source_verification_failed",
        "idea_id": idea["idea_id"],
        "checked_at": "2026-12-25T00:00:00Z",
        "failures": [{
            "url": "https://www.hubspot.com/pricing",
            "reason": "connection timed out",
            "retryable": True,
        }],
        "retryable_failures": 1,
    }, audit_path)

    result = run_verification_pass(
        catalog_path, audit_path, fetcher=_fetch,
        checked_at="2026-12-25T07:00:00Z",
    )

    assert result["ideas_checked"] == 1
    assert result["ideas_validated"] == 1


def test_verification_batch_limit_is_fifty():
    from scripts.verify_topic_ideas import MAX_IDEAS_PER_PASS

    assert MAX_IDEAS_PER_PASS == 50
