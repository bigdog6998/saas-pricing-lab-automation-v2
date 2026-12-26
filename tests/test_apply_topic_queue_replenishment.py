import json

import pytest

from src import job_runner
from scripts.apply_topic_queue_replenishment import replenish_article_queue
from src.topic_idea_audit import append_audit_event
from src.topic_idea_catalog import save_catalog


def _pipeline_inputs(job):
    contract = job_runner.build_pipeline_contract(
        job["title"], job["research_prompt"], job["word_target"]
    )
    return {
        "title": job["title"],
        "research_prompt": job["research_prompt"],
        "source_url": job["source_url"],
        "additional_source_urls": job.get("additional_source_urls", []),
        "approved_domains": sorted(job_runner.expand_approved_domains(job["approved_domains"])),
        "vendor_domains": sorted(job_runner.normalize_approved_domains(job.get("vendor_domains", []))),
        "source_role_version": job_runner.SOURCE_ROLE_VERSION,
        "discovery_policy_version": job_runner.DISCOVERY_POLICY_VERSION,
        "primary_keyword": job["primary_keyword"],
        "word_target": job["word_target"],
        "pipeline_contract_id": contract["contract_id"],
        "research_policy_id": contract["research_policy_id"],
        "editorial_policy_id": contract["editorial_policy_id"],
    }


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
    job = json.loads(paths["queue_path"].read_text(encoding="utf-8"))[0]
    paths["progress_path"].write_text(json.dumps({
        "version": 1,
        "topics": {"hubspot-pricing": {
            "status": "completed", "completed_steps": [],
            "checkpoint_data": {"pipeline_inputs": _pipeline_inputs(job)},
        }},
    }), encoding="utf-8")
    before = paths["queue_path"].read_bytes()

    result = replenish_article_queue(
        **paths, target_size=5, apply=True, enabled_value="true",
        allow_wordpress_drafts=False,
    )

    assert paths["queue_path"].read_bytes() == before
    assert result["proposed_retired_topic_ids"] == ["hubspot-pricing"]
    assert result["empty_queue_write_blocked"] is True
    assert result["active_queue_written"] is False


def test_completed_job_with_changed_pipeline_inputs_is_not_retired(tmp_path):
    paths = _fixture(tmp_path)
    save_catalog({"version": 1, "ideas": []}, paths["catalog_path"])
    job = json.loads(paths["queue_path"].read_text(encoding="utf-8"))[0]
    inputs = _pipeline_inputs(job)
    inputs["title"] = "A different title"
    paths["progress_path"].write_text(json.dumps({
        "version": 1,
        "topics": {"hubspot-pricing": {
            "status": "completed", "completed_steps": [],
            "checkpoint_data": {"pipeline_inputs": inputs},
        }},
    }), encoding="utf-8")
    before = paths["queue_path"].read_bytes()

    result = replenish_article_queue(
        **paths, target_size=5, apply=True, enabled_value="true",
        allow_wordpress_drafts=False,
    )

    assert paths["queue_path"].read_bytes() == before
    assert result["proposed_retired_topic_ids"] == []
    assert result["unfinished_queue_count"] == 1


def test_completed_job_waiting_for_wordpress_draft_is_retained_when_drafts_enabled(tmp_path):
    paths = _fixture(tmp_path)
    save_catalog({"version": 1, "ideas": []}, paths["catalog_path"])
    job = json.loads(paths["queue_path"].read_text(encoding="utf-8"))[0]
    paths["progress_path"].write_text(json.dumps({
        "version": 1,
        "topics": {"hubspot-pricing": {
            "status": "completed", "completed_steps": [],
            "checkpoint_data": {"pipeline_inputs": _pipeline_inputs(job)},
        }},
    }), encoding="utf-8")
    before = paths["queue_path"].read_bytes()

    result = replenish_article_queue(
        **paths, target_size=5, apply=True, enabled_value="true",
        allow_wordpress_drafts=True,
    )

    assert paths["queue_path"].read_bytes() == before
    assert result["proposed_retired_topic_ids"] == []
    assert result["unfinished_queue_count"] == 1


def test_completed_job_with_verified_wordpress_draft_can_be_retired(tmp_path):
    paths = _fixture(tmp_path)
    save_catalog({"version": 1, "ideas": []}, paths["catalog_path"])
    job = json.loads(paths["queue_path"].read_text(encoding="utf-8"))[0]
    paths["progress_path"].write_text(json.dumps({
        "version": 1,
        "topics": {"hubspot-pricing": {
            "status": "completed", "completed_steps": [],
            "checkpoint_data": {
                "pipeline_inputs": _pipeline_inputs(job),
                "wordpress_draft": {
                    "post_id": 123,
                    "slug": "spl-hubspot-pricing",
                    "status": "draft",
                },
            },
        }},
    }), encoding="utf-8")
    before = paths["queue_path"].read_bytes()

    result = replenish_article_queue(
        **paths, target_size=5, apply=True, enabled_value="true",
        allow_wordpress_drafts=True,
    )

    assert paths["queue_path"].read_bytes() == before
    assert result["proposed_retired_topic_ids"] == ["hubspot-pricing"]
    assert result["unfinished_queue_count"] == 0



def test_apply_prunes_catalogue_job_that_fails_current_pricing_validation(tmp_path):
    paths = _fixture(tmp_path)
    idea_id = "linksquares-security-stipulations-123456789abc"
    source = "https://linksquares.com/inhouse-insights/4-security-stipulations-to-demand/"
    invalid_idea = {
        "idea_id": idea_id,
        "title": "4 Security Stipulations to Demand - LinkSquares",
        "primary_keyword": "4 security stipulations linksquares",
        "category": "legal-contracts",
        "discovered_at": "2026-12-25T00:00:00Z",
        "status": "validated",
        "candidate_source_urls": [source],
        "official_source_urls": [source],
        "status_reason": "legacy validation",
    }
    save_catalog({"version": 1, "ideas": [invalid_idea]}, paths["catalog_path"])
    append_audit_event({
        "event_type": "idea_status_transition",
        "idea_id": idea_id,
        "from_status": "needs_sources",
        "to_status": "validated",
        "reason": "legacy validation",
        "changed_at": "2026-12-25T12:00:00Z",
    }, paths["audit_path"])

    queue = json.loads(paths["queue_path"].read_text(encoding="utf-8"))
    queue.append({
        "topic_id": idea_id,
        "title": invalid_idea["title"],
        "research_prompt": "Prepare a pricing guide from official LinkSquares evidence.",
        "source_url": source,
        "approved_domains": ["linksquares.com"],
        "vendor_domains": ["linksquares.com"],
        "primary_keyword": invalid_idea["primary_keyword"],
        "word_target": 2200,
    })
    paths["queue_path"].write_text(json.dumps(queue), encoding="utf-8")

    result = replenish_article_queue(
        **paths, target_size=5, apply=True, enabled_value="true",
        allow_wordpress_drafts=False,
    )
    saved = json.loads(paths["queue_path"].read_text(encoding="utf-8"))

    assert [job["topic_id"] for job in saved] == ["hubspot-pricing"]
    assert result["proposed_unvalidated_topic_ids_pruned"] == [idea_id]
    assert result["unvalidated_topic_prune_count"] == 1
    assert result["active_queue_written"] is True


def test_strict_pruning_preserves_catalogue_jobs_with_existing_progress(tmp_path):
    paths = _fixture(tmp_path)
    idea_id = "linksquares-security-stipulations-123456789abc"
    source = "https://linksquares.com/inhouse-insights/4-security-stipulations-to-demand/"
    invalid_idea = {
        "idea_id": idea_id,
        "title": "4 Security Stipulations to Demand - LinkSquares",
        "primary_keyword": "4 security stipulations linksquares",
        "category": "legal-contracts",
        "discovered_at": "2026-12-25T00:00:00Z",
        "status": "validated",
        "candidate_source_urls": [source],
        "official_source_urls": [source],
        "status_reason": "legacy validation",
    }
    save_catalog({"version": 1, "ideas": [invalid_idea]}, paths["catalog_path"])
    append_audit_event({
        "event_type": "idea_status_transition",
        "idea_id": idea_id,
        "from_status": "needs_sources",
        "to_status": "validated",
        "reason": "legacy validation",
        "changed_at": "2026-12-25T12:00:00Z",
    }, paths["audit_path"])
    queue = json.loads(paths["queue_path"].read_text(encoding="utf-8"))
    job = {
        "topic_id": idea_id,
        "title": invalid_idea["title"],
        "research_prompt": "Prepare a pricing guide from official LinkSquares evidence.",
        "source_url": source,
        "approved_domains": ["linksquares.com"],
        "vendor_domains": ["linksquares.com"],
        "primary_keyword": invalid_idea["primary_keyword"],
        "word_target": 2200,
    }
    queue.append(job)
    paths["queue_path"].write_text(json.dumps(queue), encoding="utf-8")
    paths["progress_path"].write_text(json.dumps({
        "version": 1,
        "topics": {idea_id: {
            "status": "in_progress",
            "completed_steps": ["research"],
            "checkpoint_data": {"pipeline_inputs": _pipeline_inputs(job)},
        }},
    }), encoding="utf-8")

    result = replenish_article_queue(
        **paths, target_size=5, apply=True, enabled_value="true",
        allow_wordpress_drafts=False,
    )
    saved = json.loads(paths["queue_path"].read_text(encoding="utf-8"))

    assert idea_id in [item["topic_id"] for item in saved]
    assert idea_id not in result["proposed_unvalidated_topic_ids_pruned"]
    assert result["active_queue_written"] is False
