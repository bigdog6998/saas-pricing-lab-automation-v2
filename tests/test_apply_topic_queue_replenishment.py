import json

import pytest

from scripts.apply_topic_queue_replenishment import replenish_article_queue
from src.topic_idea_audit import append_audit_event
from src.topic_idea_catalog import save_catalog


def _fixture(tmp_path):
    idea_id = "salesforce-success-plans-123456789abc"
    source = "https://www.salesforce.com/services/pricing/"
    idea = {
        "idea_id": idea_id,
        "title": "Salesforce Success Plans and Professional Services Pricing",
        "primary_keyword": "salesforce success plans professional services pricing",
        "category": "customer-support",
        "discovered_at": "2026-12-25T00:00:00Z",
        "status": "validated",
        "candidate_source_urls": [source],
        "official_source_urls": [source],
        "status_reason": "verified",
    }
    catalog_path = tmp_path / "topic_ideas.json"
    audit_path = tmp_path / "audit.json"
    queue_path = tmp_path / "article_jobs.json"
    topics_path = tmp_path / "topics.json"
    progress_path = tmp_path / "progress.json"
    report_path = tmp_path / "report.json"

    save_catalog({"version": 1, "ideas": [idea]}, catalog_path)
    append_audit_event({
        "event_type": "idea_status_transition",
        "idea_id": idea_id,
        "from_status": "needs_sources",
        "to_status": "validated",
        "reason": "official source checked",
        "changed_at": "2026-12-25T12:00:00Z",
    }, audit_path)
    current = [{
        "topic_id": "hubspot-pricing",
        "title": "HubSpot Customer Platform Pricing",
        "research_prompt": "Use official HubSpot pricing evidence.",
        "source_url": "https://www.hubspot.com/pricing/suite",
        "approved_domains": ["hubspot.com"],
        "vendor_domains": ["hubspot.com"],
        "primary_keyword": "HubSpot pricing",
        "word_target": 2200,
    }]
    queue_path.write_text(json.dumps(current), encoding="utf-8")
    return {
        "catalog_path": catalog_path,
        "audit_path": audit_path,
        "queue_path": queue_path,
        "topics_path": topics_path,
        "progress_path": progress_path,
        "report_path": report_path,
    }


def test_queue_replenishment_is_dry_run_without_apply_flag(tmp_path):
    paths = _fixture(tmp_path)
    before = paths["queue_path"].read_bytes()

    result = replenish_article_queue(**paths, target_size=5, apply=False, enabled_value="true")

    assert paths["queue_path"].read_bytes() == before
    assert result["proposed_additions"] == 1
    assert result["active_queue_written"] is False
    assert result["article_jobs_executed"] == 0
    assert result["paid_model_calls"] == 0
    assert result["wordpress_actions"] == 0


def test_queue_replenishment_refuses_apply_without_explicit_gate(tmp_path):
    paths = _fixture(tmp_path)
    before = paths["queue_path"].read_bytes()

    with pytest.raises(PermissionError, match="TOPIC_QUEUE_AUTO_REPLENISH_ENABLED=true"):
        replenish_article_queue(**paths, target_size=5, apply=True, enabled_value="false")

    assert paths["queue_path"].read_bytes() == before


def test_queue_replenishment_applies_only_audited_validated_jobs_when_enabled(tmp_path):
    paths = _fixture(tmp_path)

    result = replenish_article_queue(**paths, target_size=5, apply=True, enabled_value="true")
    saved = json.loads(paths["queue_path"].read_text(encoding="utf-8"))
    report = json.loads(paths["report_path"].read_text(encoding="utf-8"))

    assert len(saved) == 2
    assert saved[1]["topic_id"] == "salesforce-success-plans-123456789abc"
    assert result["active_queue_written"] is True
    assert report["active_queue_written"] is True
    assert result["article_jobs_executed"] == 0
    assert result["wordpress_actions"] == 0

def test_replenishment_preserves_nonempty_queue_when_all_jobs_are_terminal_and_no_new_ideas_exist(tmp_path):
    paths = _fixture(tmp_path)
    save_catalog({"version": 1, "ideas": []}, paths["catalog_path"])
    paths["progress_path"].write_text(json.dumps({
        "version": 1,
        "topics": {"hubspot-pricing": {"status": "completed", "completed_steps": []}},
    }), encoding="utf-8")
    before = paths["queue_path"].read_bytes()

    result = replenish_article_queue(
        **paths, target_size=5, apply=True, enabled_value="true",
        allow_wordpress_drafts=False,
    )

    assert paths["queue_path"].read_bytes() == before
    assert result["retired_completed_topic_ids"] == ["hubspot-pricing"]
    assert result["empty_queue_write_blocked"] is True
    assert result["active_queue_written"] is False
