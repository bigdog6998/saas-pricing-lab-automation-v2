"""Fail-closed reviewed-article handoff to the dedicated live WordPress site."""
import hashlib
import os
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

from . import config
from .ai_controls import assert_not_stopped
from .article_pipeline import validate_quality_result
from .article_writer import validate_published_quotations
from .pipeline_contract import aggregate_gate_results, validate_pipeline_contract
from .progress_store import get_topic_progress, mark_published, save_progress
from .research_pipeline import validate_research_claim_ledger_snapshot
from .wordpress_client import WordPressConflictError, WordPressUncertainResult
from .wordpress_production_client import WordPressProductionClient
from .wordpress_publisher import render_markdown_for_wordpress, _reject_affiliate_links


def _reviewed_live_payload(article_result):
    """Repeat final evidence and quality checks at the public-write boundary."""
    if not isinstance(article_result, dict):
        raise ValueError("A reviewed article result is required.")

    quality = article_result.get("quality")
    gate_report = quality.get("gate_report") if isinstance(quality, dict) else None
    contract_id = quality.get("pipeline_contract_id") if isinstance(quality, dict) else None
    pipeline_contract = article_result.get("pipeline_contract")
    article = article_result.get("article")
    title = article.get("title") if isinstance(article, dict) else None
    markdown_text = article.get("article") if isinstance(article, dict) else None

    contract_valid = False
    try:
        validate_pipeline_contract(pipeline_contract)
        contract_valid = (
            pipeline_contract.get("contract_id") == contract_id
            and pipeline_contract.get("title") == article_result.get("title")
            and pipeline_contract.get("title") == title
        )
    except (TypeError, ValueError):
        contract_valid = False

    article_hash_valid = (
        isinstance(title, str) and bool(title.strip())
        and isinstance(markdown_text, str) and bool(markdown_text.strip())
        and isinstance(article_result.get("article_sha256"), str)
        and re.fullmatch(r"[0-9a-f]{64}", article_result["article_sha256"]) is not None
        and hashlib.sha256(
            title.encode("utf-8") + b"\\0" + markdown_text.encode("utf-8")
        ).hexdigest() == article_result["article_sha256"]
    )

    gates_valid = False
    if isinstance(gate_report, dict):
        try:
            validate_quality_result(
                quality,
                expected_contract_id=contract_id,
                expected_article_sha256=(
                    article_result.get("article_sha256") if article_hash_valid else None
                ),
            )
            recomputed = aggregate_gate_results(gate_report.get("gate_results", []))
            gates_valid = (
                gate_report.get("passed") is True
                and gate_report.get("disposition") == "PASS"
                and recomputed.get("passed") is True
                and recomputed.get("disposition") == "PASS"
                and gate_report.get("gate_results") == recomputed.get("gate_results")
            )
        except (TypeError, ValueError):
            gates_valid = False

    if (
        article_result.get("approved_for_review") is not True
        or article_result.get("published") is not False
        or not isinstance(quality, dict)
        or quality.get("passed") is not True
        or not isinstance(quality.get("evidence_audit"), dict)
        or quality["evidence_audit"].get("passed") is not True
        or not gates_valid or not contract_valid or not article_hash_valid
        or not isinstance(contract_id, str)
        or re.fullmatch(r"[0-9a-f]{64}", contract_id) is None
    ):
        raise ValueError(
            "Live publishing requires an unpublished article with a valid contract, "
            "article hash, evidence audit, and every review gate passed."
        )

    research = article_result.get("research")
    if not isinstance(research, dict):
        raise ValueError("Verified research evidence is required for live publishing.")
    sources = research.get("sources")
    if not isinstance(sources, list) or not sources:
        sources = [{
            "source_url": research.get("source_url"),
            "content": research.get("source_content"),
        }]
    claim_map = validate_research_claim_ledger_snapshot(research)
    validate_published_quotations(markdown_text, sources, claim_map)

    rendered = render_markdown_for_wordpress(markdown_text)
    _reject_affiliate_links(rendered)
    return title, rendered


def create_wordpress_published_post(topic_id, article_result, progress_path=None, client=None):
    """Publish one approved article; retain a recovery marker across uncertainty."""
    assert_not_stopped()
    if not config.ALLOW_AUTOPUBLISH or not config.ALLOW_PRODUCTION_PUBLISHING:
        raise PermissionError("Live WordPress publishing requires both production publishing gates.")
    if not isinstance(topic_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", topic_id):
        raise ValueError("A valid topic ID is required.")

    title, content = _reviewed_live_payload(article_result)

    if client is None:
        site_url = os.getenv("WP_PRODUCTION_URL", "").strip()
        username = os.getenv("WP_PRODUCTION_USERNAME", "").strip()
        password = os.getenv("WP_PRODUCTION_APP_PASSWORD", "").strip()
        if not all((site_url, username, password)):
            raise ValueError("Dedicated production WordPress credentials must be configured as protected secrets.")
        client = WordPressProductionClient(site_url, username, password)

    target = urlsplit(getattr(client, "api_root", ""))
    if (
        target.scheme != "https" or target.hostname != "saaspricinglab.com"
        or target.port not in (None, 443) or target.username is not None
        or target.password is not None
        or getattr(client, "username", None) != "saas_publisher"
    ):
        raise PermissionError("Live publishing requires the dedicated production WordPress client.")

    progress = get_topic_progress(topic_id, progress_path) if progress_path is not None else get_topic_progress(topic_id)
    if isinstance(progress, dict) and progress.get("status") == "published":
        raise WordPressConflictError("This topic is already recorded as publicly published.")

    previous = progress.get("checkpoint_data", {}) if isinstance(progress, dict) else {}
    if not isinstance(previous, dict):
        raise WordPressConflictError("The saved article checkpoint is invalid.")

    slug = "spl-" + topic_id
    marker = {
        "slug": slug,
        "title_sha256": hashlib.sha256(title.encode("utf-8")).hexdigest(),
        "content_sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
    }
    pending = previous.get("wordpress_production_publish_uncertain")
    if pending is not None:
        if not isinstance(pending, dict) or any(pending.get(key) != value for key, value in marker.items()):
            raise WordPressConflictError("A different article is associated with the pending live-publish attempt.")
        published = client.find_verified_published_post(topic_id, title, content)
        if published is None:
            raise WordPressUncertainResult(
                "The previous live-publish attempt is still unconfirmed. No new publish request was sent; manual verification is required."
            )
    else:
        intent = {
            **previous,
            "wordpress_production_publish_uncertain": {
                **marker, "recorded_at": datetime.now(timezone.utc).isoformat(),
            },
        }
        save_args = {
            "topic_id": topic_id, "completed_steps": [],
            "status": progress.get("status", "in_progress") if isinstance(progress, dict) else "in_progress",
            "checkpoint_data": intent, "expected_checkpoint_data": previous,
            "replace_checkpoint": True,
        }
        if progress_path is not None:
            save_args["path"] = progress_path
        save_progress(**save_args)
        published = client.create_published_post(topic_id, title, content)

    if (
        not isinstance(published, dict)
        or not isinstance(published.get("post_id"), int)
        or isinstance(published.get("post_id"), bool)
        or published["post_id"] <= 0
        or published.get("slug") != slug
        or published.get("status") != "publish"
        or not isinstance(published.get("recovered"), bool)
    ):
        raise WordPressUncertainResult("WordPress did not return a verified live publication record.")

    mark_args = {"topic_id": topic_id, "article_id": published["post_id"]}
    if progress_path is not None:
        mark_args["path"] = progress_path
    mark_published(**mark_args)

    latest = get_topic_progress(topic_id, progress_path) if progress_path is not None else get_topic_progress(topic_id)
    latest_checkpoint = latest.get("checkpoint_data", {}) if isinstance(latest, dict) else {}
    if isinstance(latest_checkpoint, dict):
        cleaned = {
            **{key: value for key, value in latest_checkpoint.items()
               if key != "wordpress_production_publish_uncertain"},
            "wordpress_production_post": published,
        }
        save_args = {
            "topic_id": topic_id, "completed_steps": ["wordpress_production_post_verified"],
            "status": "published", "checkpoint_data": cleaned,
            "expected_checkpoint_data": latest_checkpoint, "replace_checkpoint": True,
        }
        if progress_path is not None:
            save_args["path"] = progress_path
        save_progress(**save_args)

    return published
