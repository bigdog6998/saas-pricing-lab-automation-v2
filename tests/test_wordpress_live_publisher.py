import hashlib

import pytest

from src import wordpress_live_publisher
from src.pipeline_contract import REQUIRED_GATES, aggregate_gate_results, build_pipeline_contract, make_gate_result
from src.progress_store import get_topic_progress
from src.wordpress_client import WordPressConflictError, WordPressUncertainResult


def reviewed_article():
    title = "CRM Pricing Guide"
    body = (
        "<h1>CRM Pricing Guide</h1><p>Verified content. This guide explains "
        "the main CRM pricing considerations and helps buyers compare plans "
        "using source-verified details.</p>"
    )
    digest = hashlib.sha256(title.encode("utf-8") + b"\\0" + body.encode("utf-8")).hexdigest()
    contract = build_pipeline_contract(title, "Research official CRM pricing and plan details.")
    gate_report = aggregate_gate_results([
        make_gate_result(name, "PASS") for name in REQUIRED_GATES
    ])
    quality = {
        "article_sha256": digest,
        "passed": True,
        "errors": [],
        "warnings": [],
        "unsupported_numbers": [],
        "evidence_audit": {"passed": True},
        "gate_report": gate_report,
        "pipeline_contract_id": contract["contract_id"],
    }
    return {
        "title": title,
        "primary_keyword": "CRM pricing",
        "article": {"title": title, "article": body},
        "quality": quality,
        "approved_for_review": True,
        "pipeline_contract": contract,
        "research": {
            "title": title,
            "prompt": "Research official CRM pricing and plan details.",
            "source_url": "https://example.com/pricing",
            "source_content": "Verified content.",
            "sources": [{
                "source_url": "https://example.com/pricing",
                "content": "Verified content.",
            }],
            "research": """## Claim-Level Evidence Map
Claim: Verified content.
Source URL: https://example.com/pricing
Exact quotation: Verified content.
Qualification: As stated on the official page.
Evidence status: DIRECT
## Research Readiness
Decision: READY
Core questions covered: pricing.
Critical gaps: none
""",
            "claim_evidence_map": [{
                "claim": "Verified content.",
                "source_url": "https://example.com/pricing",
                "quote": "Verified content.",
                "qualification": "As stated on the official page.",
                "evidence_status": "DIRECT",
            }],
        },
        "article_sha256": digest,
        "published": False,
    }


class LiveClient:
    api_root = "https://saaspricinglab.com/wp-json/wp/v2"
    username = "saas_publisher"

    def __init__(self):
        self.posts = {}
        self.create_calls = 0
        self.recovery_calls = 0
        self.uncertain_once = False

    def create_published_post(self, topic_id, title, content):
        self.create_calls += 1
        record = {
            "post_id": 731,
            "slug": "spl-" + topic_id,
            "status": "publish",
            "recovered": False,
        }
        self.posts[topic_id] = (title, content, record)
        if self.uncertain_once:
            self.uncertain_once = False
            raise WordPressUncertainResult("simulated uncertain response")
        return record

    def find_verified_published_post(self, topic_id, title, content):
        self.recovery_calls += 1
        found = self.posts.get(topic_id)
        if not found:
            return None
        if found[:2] != (title, content):
            raise WordPressConflictError("different content")
        return {**found[2], "recovered": True}


def enable_live_gates(monkeypatch):
    monkeypatch.setattr(wordpress_live_publisher.config, "ALLOW_AUTOPUBLISH", True)
    monkeypatch.setattr(wordpress_live_publisher.config, "ALLOW_PRODUCTION_PUBLISHING", True)


def test_live_publisher_requires_both_explicit_production_gates(monkeypatch, tmp_path):
    monkeypatch.setattr(wordpress_live_publisher.config, "ALLOW_AUTOPUBLISH", True)
    monkeypatch.setattr(wordpress_live_publisher.config, "ALLOW_PRODUCTION_PUBLISHING", False)
    client = LiveClient()
    with pytest.raises(PermissionError, match="both production publishing gates"):
        wordpress_live_publisher.create_wordpress_published_post(
            "crm-pricing", reviewed_article(), progress_path=tmp_path / "progress.json", client=client
        )
    assert client.create_calls == 0


def test_live_publisher_rejects_staging_or_wrong_account_injected_client(monkeypatch, tmp_path):
    enable_live_gates(monkeypatch)
    client = LiveClient()
    client.api_root = "https://staging.saaspricinglab.com/wp-json/wp/v2"
    with pytest.raises(PermissionError, match="dedicated production WordPress client"):
        wordpress_live_publisher.create_wordpress_published_post(
            "crm-pricing", reviewed_article(), progress_path=tmp_path / "progress.json", client=client
        )
    assert client.create_calls == 0


def test_live_publisher_requires_reviewed_article_before_any_write(monkeypatch, tmp_path):
    enable_live_gates(monkeypatch)
    result = reviewed_article()
    result["approved_for_review"] = False
    client = LiveClient()
    with pytest.raises(ValueError, match="valid contract, article hash"):
        wordpress_live_publisher.create_wordpress_published_post(
            "crm-pricing", result, progress_path=tmp_path / "progress.json", client=client
        )
    assert client.create_calls == 0


def test_live_publisher_records_only_confirmed_publication(monkeypatch, tmp_path):
    enable_live_gates(monkeypatch)
    path = tmp_path / "progress.json"
    client = LiveClient()
    result = wordpress_live_publisher.create_wordpress_published_post(
        "crm-pricing", reviewed_article(), progress_path=path, client=client
    )
    progress = get_topic_progress("crm-pricing", path)
    assert result["status"] == "publish"
    assert result["post_id"] == 731
    assert client.create_calls == 1
    assert progress["status"] == "published"
    assert progress["article_id"] == "731"
    assert progress["checkpoint_data"]["wordpress_production_post"]["post_id"] == 731
    assert "wordpress_production_publish_uncertain" not in progress["checkpoint_data"]


def test_live_publisher_uncertain_restart_uses_read_only_recovery(monkeypatch, tmp_path):
    enable_live_gates(monkeypatch)
    path = tmp_path / "progress.json"
    client = LiveClient()
    client.uncertain_once = True
    with pytest.raises(WordPressUncertainResult, match="simulated"):
        wordpress_live_publisher.create_wordpress_published_post(
            "crm-pricing", reviewed_article(), progress_path=path, client=client
        )
    pending = get_topic_progress("crm-pricing", path)
    assert "wordpress_production_publish_uncertain" in pending["checkpoint_data"]

    result = wordpress_live_publisher.create_wordpress_published_post(
        "crm-pricing", reviewed_article(), progress_path=path, client=client
    )
    assert result["recovered"] is True
    assert client.create_calls == 1
    assert client.recovery_calls == 1
    assert get_topic_progress("crm-pricing", path)["status"] == "published"
