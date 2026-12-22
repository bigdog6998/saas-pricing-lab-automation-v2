import hashlib

import pytest

from src import wordpress_publisher
from src.progress_store import get_topic_progress, save_progress
from src.pipeline_contract import REQUIRED_GATES, make_gate_result, aggregate_gate_results, build_pipeline_contract
from src.wordpress_client import WordPressConflictError


class DraftClient:
    def __init__(self, result=None, api_root="https://staging.saaspricinglab.com/wp-json/wp/v2"):
        self.api_root = api_root
        self.username = "saas_automation"
        self.result = result or {
            "post_id": 321,
            "slug": "spl-crm-pricing",
            "status": "draft",
            "recovered": False,
        }
        self.calls = []

    def verify_current_user(self):
        return {
            "user_id": 7,
            "username": self.username,
            "roles": ["saas_automation"],
            "read_only": True,
        }

    def create_draft(self, topic_id, title, content, excerpt=None, featured_media=None, seo_metadata=None):
        self.calls.append((topic_id, title, content, excerpt, featured_media))
        return self.result


def reviewed_article():
    from src.article_pipeline import validate_quality_result

    title = "CRM Pricing Guide"
    text = (
        "<h1>CRM Pricing Guide</h1><p>Verified content. This guide explains "
        "the main CRM pricing considerations and helps buyers compare plans "
        "using source-verified details.</p>"
    )
    digest = hashlib.sha256(
        title.encode("utf-8") + b"\0" + text.encode("utf-8")
    ).hexdigest()
    contract = build_pipeline_contract(
        title, "Research official CRM pricing and plan details."
    )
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
    validate_quality_result(
        quality,
        expected_contract_id=contract["contract_id"],
        expected_article_sha256=digest,
    )
    return {
        "title": title,
        "primary_keyword": "CRM pricing",
        "article": {
            "title": title,
            "article": text,
        },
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


def test_publisher_rejects_non_dedicated_account_even_with_expected_role(monkeypatch):
    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    client = DraftClient()
    client.username = "site-user"
    with pytest.raises(PermissionError, match="dedicated SaaS Automation role"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", reviewed_article(), client=client
        )
    assert client.calls == []


def test_draft_creation_is_disabled_by_default(monkeypatch):
    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", False)
    with pytest.raises(PermissionError, match="disabled"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", reviewed_article(), client=DraftClient()
        )


@pytest.mark.parametrize(
    "result",
    [
        {**reviewed_article(), "approved_for_review": False},
        {**reviewed_article(), "quality": {"passed": False}},
        {**reviewed_article(), "published": True},
    ],
)
def test_only_unpublished_passing_review_can_be_drafted(monkeypatch, result):
    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    with pytest.raises(ValueError, match="passed review"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", result, client=DraftClient()
        )



def test_publisher_rejects_quality_report_reused_for_changed_article(monkeypatch):
    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    result = reviewed_article()
    result["article"]["article"] += "<p>New unreviewed content.</p>"
    result["article_sha256"] = hashlib.sha256(
        result["title"].encode("utf-8")
        + b"\0"
        + result["article"]["article"].encode("utf-8")
    ).hexdigest()
    client = DraftClient()
    with pytest.raises(ValueError, match="valid contract and every required review gate"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", result, client=client
        )
    assert client.calls == []


def test_publisher_rejects_missing_independent_evidence_gate(monkeypatch):
    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    result = reviewed_article()
    result["quality"] = {"passed": True}
    client = DraftClient()
    with pytest.raises(ValueError, match="valid contract and every required review gate"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", result, client=client
        )
    assert client.calls == []


def test_publisher_recomputes_gate_report_and_rejects_missing_required_gate(monkeypatch):
    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    result = reviewed_article()
    result["quality"]["gate_report"]["gate_results"] = [
        item for item in result["quality"]["gate_report"]["gate_results"]
        if item["gate"] != "fact_check_integrity"
    ]
    client = DraftClient()
    with pytest.raises(ValueError, match="valid contract and every required review gate"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", result, client=client
        )
    assert client.calls == []


def test_publisher_rejects_gate_report_with_false_passing_summary(monkeypatch):
    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    result = reviewed_article()
    result["quality"]["gate_report"]["gate_results"][0]["status"] = "BLOCKED"
    client = DraftClient()
    with pytest.raises(ValueError, match="valid contract and every required review gate"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", result, client=client
        )
    assert client.calls == []


def test_publisher_requires_pipeline_contract_identifier(monkeypatch):
    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    result = reviewed_article()
    result["quality"].pop("pipeline_contract_id")
    client = DraftClient()
    with pytest.raises(ValueError, match="valid contract and every required review gate"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", result, client=client
        )
    assert client.calls == []


def test_requires_protected_wordpress_secrets_when_no_client_injected(monkeypatch):
    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    monkeypatch.delenv("WP_URL", raising=False)
    monkeypatch.delenv("WP_USER", raising=False)
    monkeypatch.delenv("WP_APP_PASSWORD", raising=False)
    with pytest.raises(ValueError, match="protected secrets"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", reviewed_article()
        )



def test_refuses_live_wordpress_target_before_any_draft_request(monkeypatch):
    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    client = DraftClient(
        api_root="https://saaspricinglab.com/wp-json/wp/v2"
    )

    with pytest.raises(PermissionError, match="restricted to the staging site"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", reviewed_article(), client=client
        )

    assert client.calls == []


def test_saves_verified_draft_id_without_marking_article_published(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    path = tmp_path / "progress.json"
    save_progress(
        "crm-pricing", ["quality_check"], status="completed", path=path
    )
    client = DraftClient()

    result = wordpress_publisher.create_wordpress_draft(
        "crm-pricing", reviewed_article(), progress_path=path, client=client
    )

    saved = get_topic_progress("crm-pricing", path)
    assert result["post_id"] == 321
    assert client.calls[0][:2] == ("crm-pricing", "CRM Pricing Guide")
    assert "<h1>CRM Pricing Guide</h1>" in client.calls[0][2]
    assert "<p>Verified content. This guide explains" in client.calls[0][2]
    assert saved["status"] == "completed"
    assert saved["checkpoint_data"]["wordpress_draft"]["post_id"] == 321


def test_refuses_to_overwrite_different_saved_draft_id(monkeypatch, tmp_path):
    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    path = tmp_path / "progress.json"
    save_progress(
        "crm-pricing",
        [],
        status="completed",
        checkpoint_data={
            "wordpress_draft": {
                "post_id": 123,
                "slug": "spl-crm-pricing",
                "status": "draft",
                "recovered": False,
            }
        },
        path=path,
    )
    with pytest.raises(WordPressConflictError, match="different WordPress draft ID"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", reviewed_article(), progress_path=path,
            client=DraftClient(),
        )


def test_refuses_to_draft_a_topic_already_recorded_as_published(monkeypatch, tmp_path):
    from src.progress_store import mark_published

    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    path = tmp_path / "progress.json"
    save_progress("crm-pricing", [], path=path)
    mark_published("crm-pricing", 999, path=path)
    client = DraftClient()
    with pytest.raises(WordPressConflictError, match="publicly published"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", reviewed_article(), progress_path=path, client=client
        )
    assert client.calls == []


def test_rejects_a_wordpress_draft_with_the_wrong_topic_marker(monkeypatch, tmp_path):
    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    path = tmp_path / "progress.json"
    save_progress("crm-pricing", [], path=path)
    client = DraftClient({
        "post_id": 321,
        "slug": "spl-another-topic",
        "status": "draft",
        "recovered": False,
    })
    with pytest.raises(WordPressConflictError, match="verified draft record"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", reviewed_article(), progress_path=path, client=client
        )
    saved = get_topic_progress("crm-pricing", path)
    assert "wordpress_draft" not in saved.get("checkpoint_data", {})


def test_markdown_is_rendered_to_wordpress_html_and_sanitized():
    rendered = wordpress_publisher.render_markdown_for_wordpress(
        "# Pricing Guide\n\nThis is **important**.\n\n"
        "[Official source](https://example.com/pricing)"
    )
    assert "<h1>Pricing Guide</h1>" in rendered
    assert "<strong>important</strong>" in rendered
    assert '<a href="https://example.com/pricing">' in rendered


@pytest.mark.parametrize(
    "url",
    [
        "https://vendor.example/pricing?ref=abc123",
        "https://vendor.example/pricing?tag=associate-20",
        "https://vendor.example/pricing?utm_source=newsletter",
        "https://shareasale.com/r.cfm?b=123",
        "https://bit.ly/example",
        "https://vendor.example/affiliate-link",
        "https://vendor.example/referral/offer",
        "/pricing?ref=partner123",
        "/pricing?utm_source=newsletter",
        "/affiliate/offer",
        "?ref=affiliate",
    ],
)
def test_markdown_renderer_blocks_affiliate_referral_and_tracking_links(url):
    with pytest.raises(ValueError, match="affiliate, referral, or tracking link"):
        wordpress_publisher.render_markdown_for_wordpress(
            f"[Vendor link]({url})"
        )


def test_markdown_renderer_removes_script_and_unsafe_link_attributes():
    rendered = wordpress_publisher.render_markdown_for_wordpress(
        '<script>alert(1)</script>\n\n'
        '<a href="javascript:alert(1)" onclick="steal()">bad link</a>'
    )
    assert "<script" not in rendered.lower()
    assert "javascript:" not in rendered.lower()
    assert "onclick=" not in rendered.lower()




def test_contradictory_featured_image_checkpoint_states_are_rejected(monkeypatch, tmp_path):
    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    path = tmp_path / "progress.json"
    save_progress("crm-pricing", [], status="completed", path=path)
    progress = get_topic_progress("crm-pricing", path)
    checkpoint = dict(progress.get("checkpoint_data", {}))
    checkpoint["wordpress_featured_image_pending"] = {
        "media_id": 55,
        "input_sha256": "a" * 64,
        "record": {"media_id": 55},
    }
    checkpoint["wordpress_featured_image_upload_intent"] = {
        "input_sha256": "a" * 64,
        "recorded_at": "2026-12-21T00:00:00+00:00",
    }
    save_progress(
        "crm-pricing", [], status="completed", path=path,
        checkpoint_data=checkpoint, replace_checkpoint=True,
    )

    client = DraftClient()
    with pytest.raises(WordPressConflictError, match="contradictory"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", reviewed_article(), progress_path=path, client=client
        )
    assert client.calls == []


@pytest.mark.parametrize(
    "marker",
    [
        {"input_sha256": "bad", "recorded_at": "2026-12-21T00:00:00+00:00"},
        {"input_sha256": "a" * 64, "recorded_at": ""},
        "not-a-record",
    ],
)
def test_malformed_featured_image_upload_intent_is_rejected(monkeypatch, tmp_path, marker):
    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    path = tmp_path / "progress.json"
    save_progress(
        "crm-pricing", [], status="completed", path=path,
        checkpoint_data={"wordpress_featured_image_upload_intent": marker},
        replace_checkpoint=True,
    )
    with pytest.raises(WordPressConflictError, match="upload-intent checkpoint is invalid"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", reviewed_article(), progress_path=path, client=DraftClient()
        )


def test_malformed_uncertain_draft_checkpoint_is_rejected(monkeypatch, tmp_path):
    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    path = tmp_path / "progress.json"
    save_progress(
        "crm-pricing", [], status="completed", path=path,
        checkpoint_data={"wordpress_draft_uncertain": {"slug": "wrong-topic"}},
        replace_checkpoint=True,
    )
    with pytest.raises(WordPressConflictError, match="uncertain-draft checkpoint is invalid"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", reviewed_article(), progress_path=path, client=DraftClient()
        )


def test_uncertain_wordpress_result_is_checkpointed_for_read_only_recovery(
    monkeypatch, tmp_path
):
    from src.wordpress_client import WordPressUncertainResult

    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    path = tmp_path / "progress.json"
    save_progress("crm-pricing", ["quality_check"], status="completed", path=path)

    class UncertainClient:
        api_root = "https://staging.saaspricinglab.com/wp-json/wp/v2"

        def __init__(self):
            self.create_calls = 0
            self.lookup_calls = 0

        username = "saas_automation"

        def verify_current_user(self):
            return {
                "user_id": 7,
                "username": self.username,
                "roles": ["saas_automation"],
                "read_only": True,
            }

        def create_draft(self, topic_id, title, content, excerpt=None, featured_media=None, seo_metadata=None):
            self.create_calls += 1
            saved_before_post = get_topic_progress("crm-pricing", path)
            marker_before_post = saved_before_post["checkpoint_data"].get("wordpress_draft_uncertain")
            assert marker_before_post is not None
            assert marker_before_post["slug"] == "spl-crm-pricing"
            raise WordPressUncertainResult("verification could not be completed")

        def find_verified_draft(self, topic_id, title, content, excerpt=None, featured_media=None, seo_metadata=None):
            self.lookup_calls += 1
            return None

    client = UncertainClient()
    with pytest.raises(WordPressUncertainResult):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", reviewed_article(), progress_path=path, client=client
        )

    saved = get_topic_progress("crm-pricing", path)
    marker = saved["checkpoint_data"]["wordpress_draft_uncertain"]
    assert marker["slug"] == "spl-crm-pricing"
    assert len(marker["title_sha256"]) == 64
    assert len(marker["content_sha256"]) == 64
    assert client.create_calls == 1

    with pytest.raises(WordPressUncertainResult, match="manual verification"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", reviewed_article(), progress_path=path, client=client
        )

    assert client.create_calls == 1
    assert client.lookup_calls == 1


@pytest.mark.parametrize("roles", [["contributor"], ["saas_automation", "administrator"]])
def test_refuses_wordpress_draft_when_account_has_wrong_role(monkeypatch, tmp_path, roles):
    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    class WrongRoleClient(DraftClient):
        def verify_current_user(self):
            return {
                "user_id": 7,
                "username": self.username,
                "roles": roles,
                "read_only": True,
            }
    client = WrongRoleClient()
    with pytest.raises(PermissionError, match="account verification failed"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", reviewed_article(), progress_path=tmp_path / "progress.json", client=client
        )
    assert client.calls == []


def test_refuses_wordpress_draft_when_account_identity_does_not_match(monkeypatch, tmp_path):
    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    class WrongIdentityClient(DraftClient):
        def verify_current_user(self):
            return {
                "user_id": 7,
                "username": "different-account",
                "roles": ["saas_automation"],
                "read_only": True,
            }
    client = WrongIdentityClient()
    with pytest.raises(PermissionError, match="account verification failed"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", reviewed_article(), progress_path=tmp_path / "progress.json", client=client
        )
    assert client.calls == []



def test_wordpress_excerpt_is_plain_text_and_bounded():
    excerpt = wordpress_publisher.build_wordpress_excerpt(
        "# CRM Pricing Guide\n\nCompare **plans** and [official pricing](https://example.com)."
    )
    assert "<" not in excerpt and ">" not in excerpt
    assert "CRM Pricing Guide" in excerpt
    assert "Compare plans" in excerpt
    assert "https://example.com" not in excerpt


def test_wordpress_excerpt_truncates_long_content():
    excerpt = wordpress_publisher.build_wordpress_excerpt("A useful sentence. " * 100, max_length=100)
    assert len(excerpt) <= 101
    assert excerpt.endswith("…")



def test_featured_image_is_uploaded_and_attached_to_the_staging_draft(monkeypatch, tmp_path):
    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    path = tmp_path / "progress.json"
    save_progress("crm-pricing", ["quality_check"], status="completed", path=path)

    class FeaturedImageClient(DraftClient):
        def __init__(self):
            super().__init__()
            self.upload_calls = []

        def upload_image(self, filename, image_bytes, alt_text, content_type=None):
            self.upload_calls.append((filename, image_bytes, alt_text, content_type))
            return {
                "media_id": 55,
                "slug": "spl-img-test",
                "source_url": "https://staging.saaspricinglab.com/chart.png",
                "recovered": False,
            }

    client = FeaturedImageClient()
    result = wordpress_publisher.create_wordpress_draft(
        "crm-pricing", reviewed_article(), progress_path=path, client=client,
        featured_image={
            "filename": "chart.png",
            "image_bytes": b"image-bytes",
            "alt_text": "CRM pricing comparison chart",
            "content_type": "image/png",
        },
    )

    saved = get_topic_progress("crm-pricing", path)
    assert result["post_id"] == 321
    assert len(client.upload_calls) == 1
    assert client.calls[0][4] == 55
    assert saved["checkpoint_data"]["wordpress_featured_image"]["media_id"] == 55


def test_featured_image_requires_complete_input_before_wordpress_create(monkeypatch, tmp_path):
    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    client = DraftClient()
    with pytest.raises(ValueError, match="filename, image_bytes, and alt_text"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", reviewed_article(), progress_path=tmp_path / "progress.json",
            client=client, featured_image={"filename": "chart.png"},
        )
    assert client.calls == []


def test_published_topic_is_blocked_before_featured_image_upload(monkeypatch, tmp_path):
    from src.progress_store import mark_published

    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    path = tmp_path / "progress.json"
    save_progress("crm-pricing", [], path=path)
    mark_published("crm-pricing", 999, path=path)
    client = DraftClient()
    upload_calls = []
    client.upload_image = lambda *args, **kwargs: upload_calls.append(args)

    with pytest.raises(WordPressConflictError, match="publicly published"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", reviewed_article(), progress_path=path, client=client,
            featured_image={
                "filename": "chart.png", "image_bytes": b"image-bytes",
                "alt_text": "Pricing chart",
            },
        )

    assert upload_calls == []
    assert client.calls == []


def test_uncertain_draft_recovery_reuses_saved_featured_media_without_reupload(
    monkeypatch, tmp_path
):
    from src.wordpress_client import WordPressUncertainResult

    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    path = tmp_path / "progress.json"
    save_progress("crm-pricing", [], status="completed", path=path)

    class UncertainFeaturedClient(DraftClient):
        def __init__(self):
            super().__init__()
            self.upload_calls = 0
            self.lookup_media = []

        def upload_image(self, filename, image_bytes, alt_text, content_type=None):
            self.upload_calls += 1
            return {
                "media_id": 55,
                "slug": "spl-img-test",
                "source_url": "https://staging.saaspricinglab.com/chart.png",
                "recovered": False,
            }

        def create_draft(self, topic_id, title, content, excerpt=None, featured_media=None, seo_metadata=None):
            self.calls.append((topic_id, title, content, excerpt, featured_media))
            raise WordPressUncertainResult("ambiguous create result")

        def find_verified_draft(self, topic_id, title, content, excerpt=None, featured_media=None, seo_metadata=None):
            self.lookup_media.append(featured_media)
            return {
                "post_id": 321,
                "slug": "spl-crm-pricing",
                "status": "draft",
                "recovered": True,
            }

    client = UncertainFeaturedClient()
    image = {
        "filename": "chart.png",
        "image_bytes": b"image-bytes",
        "alt_text": "CRM pricing comparison chart",
        "content_type": "image/png",
    }
    with pytest.raises(WordPressUncertainResult):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", reviewed_article(), progress_path=path,
            client=client, featured_image=image,
        )

    saved = get_topic_progress("crm-pricing", path)
    assert saved["checkpoint_data"]["wordpress_featured_image_pending"]["media_id"] == 55
    assert client.upload_calls == 1

    result = wordpress_publisher.create_wordpress_draft(
        "crm-pricing", reviewed_article(), progress_path=path, client=client
    )
    assert result["post_id"] == 321
    assert client.upload_calls == 1
    assert client.lookup_media == [55]
    saved = get_topic_progress("crm-pricing", path)
    assert "wordpress_featured_image_pending" not in saved["checkpoint_data"]
    assert saved["checkpoint_data"]["wordpress_featured_image"]["media_id"] == 55



def test_uncertain_featured_image_upload_is_checkpointed_before_post_and_never_retried(
    monkeypatch, tmp_path
):
    from src.wordpress_client import WordPressUncertainResult

    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    path = tmp_path / "progress.json"
    save_progress("crm-pricing", [ "quality_check" ], status="completed", path=path)

    class UncertainUploadClient(DraftClient):
        def __init__(self):
            super().__init__()
            self.upload_calls = 0
            self.lookup_calls = 0

        def upload_image(self, filename, image_bytes, alt_text, content_type=None):
            self.upload_calls += 1
            raise WordPressUncertainResult("simulated lost media response")

        def find_verified_image(self, filename, image_bytes, alt_text, content_type=None):
            self.lookup_calls += 1
            return None

    client = UncertainUploadClient()
    image = {
        "filename": "chart.png", "image_bytes": b"image-bytes",
        "alt_text": "CRM pricing chart", "content_type": "image/png",
    }

    with pytest.raises(WordPressUncertainResult, match="simulated lost media response"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", reviewed_article(), progress_path=path,
            client=client, featured_image=image,
        )

    saved = get_topic_progress("crm-pricing", path)
    intent = saved["checkpoint_data"]["wordpress_featured_image_upload_intent"]
    assert len(intent["input_sha256"]) == 64
    assert client.upload_calls == 1

    with pytest.raises(WordPressUncertainResult, match="No second upload was sent"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", reviewed_article(), progress_path=path,
            client=client, featured_image=image,
        )

    assert client.upload_calls == 1
    assert client.lookup_calls == 1


def test_pending_featured_media_rejects_changed_image_during_recovery(
    monkeypatch, tmp_path
):
    from src.wordpress_client import WordPressUncertainResult

    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    path = tmp_path / "progress.json"
    save_progress("crm-pricing", [], status="completed", path=path)

    class UncertainFeaturedClient(DraftClient):
        def __init__(self):
            super().__init__()
            self.upload_calls = 0

        def upload_image(self, filename, image_bytes, alt_text, content_type=None):
            self.upload_calls += 1
            return {"media_id": 55, "source_url": "https://staging.saaspricinglab.com/chart.png"}

        def create_draft(self, topic_id, title, content, excerpt=None, featured_media=None, seo_metadata=None):
            raise WordPressUncertainResult("ambiguous create result")

        def find_verified_draft(self, *args, **kwargs):
            return None

    client = UncertainFeaturedClient()
    original = {
        "filename": "chart.png", "image_bytes": b"image-bytes",
        "alt_text": "Pricing chart", "content_type": "image/png",
    }
    with pytest.raises(WordPressUncertainResult):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", reviewed_article(), progress_path=path,
            client=client, featured_image=original,
        )

    changed = {**original, "image_bytes": b"different-image"}
    with pytest.raises(WordPressConflictError, match="different featured image"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", reviewed_article(), progress_path=path,
            client=client, featured_image=changed,
        )
    assert client.upload_calls == 1


@pytest.mark.parametrize(
    "saved_draft",
    [
        {},
        {"post_id": True, "slug": "spl-crm-pricing", "status": "draft", "recovered": False},
        {"post_id": 0, "slug": "spl-crm-pricing", "status": "draft", "recovered": False},
        {"post_id": 321, "slug": "spl-other-topic", "status": "draft", "recovered": False},
        {"post_id": 321, "slug": "spl-crm-pricing", "status": "publish", "recovered": False},
        {"post_id": 321, "slug": "spl-crm-pricing", "status": "draft"},
        {"post_id": 321, "slug": "spl-crm-pricing", "status": "draft", "recovered": "yes"},
    ],
)
def test_malformed_saved_wordpress_draft_checkpoint_is_rejected(
    monkeypatch, tmp_path, saved_draft
):
    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    path = tmp_path / "progress.json"
    save_progress(
        "crm-pricing", [], status="completed", path=path,
        checkpoint_data={"wordpress_draft": saved_draft},
    )
    client = DraftClient()

    with pytest.raises(WordPressConflictError, match="draft checkpoint is invalid"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", reviewed_article(), progress_path=path, client=client
        )

    assert client.calls == []



def test_publisher_rejects_article_modified_after_quality_approval(monkeypatch):
    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    result = reviewed_article()
    result["article"]["article"] += "<p>Unreviewed injected content.</p>"
    client = DraftClient()
    with pytest.raises(ValueError, match="valid contract and every required review gate"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", result, client=client
        )
    assert client.calls == []


def test_publisher_rejects_pipeline_contract_that_does_not_match_quality_id(monkeypatch):
    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    result = reviewed_article()
    result["pipeline_contract"] = build_pipeline_contract(
        "CRM Pricing Guide", "A different research scope."
    )
    client = DraftClient()
    with pytest.raises(ValueError, match="valid contract and every required review gate"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", result, client=client
        )
    assert client.calls == []



def test_publisher_rejects_title_modified_after_quality_approval(monkeypatch):
    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    result = reviewed_article()
    result["article"]["title"] = "A different title"
    client = DraftClient()
    with pytest.raises(ValueError, match="valid contract and every required review gate"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", result, client=client
        )
    assert client.calls == []


def test_publisher_rejects_quotation_without_matching_source_evidence(monkeypatch):
    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    result = reviewed_article()
    result["article"]["article"] = (
        'The vendor states “Price is $10 per user.” '
        '[Official pricing](https://example.com/pricing)'
    )
    result["article_sha256"] = hashlib.sha256(
        b"CRM Pricing Guide\0" + result["article"]["article"].encode("utf-8")
    ).hexdigest()
    result["quality"]["article_sha256"] = result["article_sha256"]
    result["research"]["sources"][0]["content"] = "Price is $12 per user."
    result["research"]["claim_evidence_map"] = [{
        "source_url": "https://example.com/pricing",
        "quote": "Price is $10 per user.",
        "evidence_status": "DIRECT",
    }]
    client = DraftClient()
    with pytest.raises(ValueError, match="claim-level evidence map cannot be rebuilt"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", result, client=client
        )
    assert client.calls == []


def test_publisher_rejects_uncited_verified_quotation(monkeypatch):
    monkeypatch.setattr(wordpress_publisher.config, "ALLOW_WORDPRESS_DRAFTS", True)
    result = reviewed_article()
    result["article"]["article"] = 'The vendor states “Verified content.”'
    result["article_sha256"] = hashlib.sha256(
        b"CRM Pricing Guide\0" + result["article"]["article"].encode("utf-8")
    ).hexdigest()
    result["quality"]["article_sha256"] = result["article_sha256"]
    client = DraftClient()
    with pytest.raises(ValueError, match="clickable reference is missing"):
        wordpress_publisher.create_wordpress_draft(
            "crm-pricing", result, client=client
        )
    assert client.calls == []
