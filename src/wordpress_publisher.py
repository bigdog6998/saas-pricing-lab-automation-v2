"""Explicitly gated, draft-only handoff from reviewed articles to WordPress."""
from .ai_controls import assert_not_stopped

import hashlib
import html
import os
import re
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlsplit
from datetime import datetime, timezone

import bleach
import markdown

from . import config
from .progress_store import get_topic_progress, save_progress
from .article_writer import validate_published_quotations
from .research_pipeline import validate_research_claim_ledger_snapshot
from .pipeline_contract import (
    aggregate_gate_results,
    validate_pipeline_contract,
)
from .article_pipeline import validate_quality_result
from .seo_metadata import build_seo_metadata
from .wordpress_client import (
    WordPressConflictError,
    WordPressDraftClient,
    WordPressUncertainResult,
)



EXPECTED_WORDPRESS_USERNAME = "saas_automation"

ALLOWED_HTML_TAGS = {
    "a", "blockquote", "br", "code", "del", "em", "h1", "h2",
    "h3", "h4", "h5", "h6", "hr", "li", "ol", "p", "pre",
    "strong", "table", "tbody", "td", "th", "thead", "tr", "ul",
}
ALLOWED_HTML_ATTRIBUTES = {
    "a": ["href", "title"],
    "td": ["align"],
    "th": ["align"],
}


_AFFILIATE_QUERY_KEYS = {
    "aff", "aff_id", "affid", "affiliate", "affiliate_id", "affiliateid",
    "ref", "ref_id", "refid", "referral", "referral_id",
    "partner", "partner_id", "partnerid", "tag", "ascsubtag",
    "irclickid", "clickid", "subid", "sub_id",
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "gclid", "dclid", "fbclid", "msclkid", "yclid",
}
_AFFILIATE_NETWORK_HOSTS = {
    "shareasale.com", "awin1.com", "commission-junction.com", "cj.com",
    "rakutenadvertising.com", "skimlinks.com", "viglink.com",
    "clickbank.net", "digistore24.com", "partnerize.com", "refersion.com",
    "flexoffers.com", "avantlink.com", "webgains.com", "tradedoubler.com",
    "linksynergy.com", "pepperjam.com", "impactradius.com",
}
_LINK_SHORTENER_HOSTS = {
    "bit.ly", "tinyurl.com", "t.co", "rebrand.ly", "cutt.ly",
    "shorturl.at", "goo.gl", "lnkd.in",
}


class _AnchorHrefCollector(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hrefs = []

    def handle_starttag(self, tag, attrs):
        if tag.casefold() == "a":
            for name, value in attrs:
                if name.casefold() == "href" and isinstance(value, str):
                    self.hrefs.append(value)


def _is_affiliate_or_tracking_url(value):
    if not isinstance(value, str) or len(value) > 2048:
        return True
    try:
        parsed = urlsplit(value.strip())
        host = (parsed.hostname or "").casefold().rstrip(".")
        if host and any(
            host == domain or host.endswith("." + domain)
            for domain in _AFFILIATE_NETWORK_HOSTS | _LINK_SHORTENER_HOSTS
        ):
            return True
        if host and ("affiliate" in host or "referral" in host):
            return True
        query_keys = {
            key.casefold() for key, _ in parse_qsl(
                parsed.query, keep_blank_values=True, max_num_fields=100
            )
        }
        if query_keys & _AFFILIATE_QUERY_KEYS:
            return True
        path_segments = {
            segment.casefold() for segment in parsed.path.split("/") if segment
        }
        if any(
            "affiliate" in segment or "referral" in segment
            for segment in path_segments
        ):
            return True
    except (ValueError, UnicodeError):
        return True
    return False


def _reject_affiliate_links(rendered_html):
    collector = _AnchorHrefCollector()
    collector.feed(rendered_html)
    if any(_is_affiliate_or_tracking_url(href) for href in collector.hrefs):
        raise ValueError(
            "Article contains an affiliate, referral, or tracking link; "
            "WordPress draft handoff was blocked."
        )


def render_markdown_for_wordpress(article_markdown):
    """Render Markdown to safe HTML suitable for the WordPress content field."""
    if not isinstance(article_markdown, str) or not article_markdown.strip():
        raise ValueError("Article Markdown is required.")
    try:
        rendered = markdown.markdown(
            article_markdown,
            extensions=["extra", "sane_lists"],
            output_format="html5",
        )
        _reject_affiliate_links(rendered)
        sanitized = bleach.clean(
            rendered,
            tags=ALLOWED_HTML_TAGS,
            attributes=ALLOWED_HTML_ATTRIBUTES,
            protocols={"http", "https", "mailto"},
            strip=True,
            strip_comments=True,
        )
    except ValueError:
        raise
    except Exception as error:
        raise ValueError("Article Markdown could not be safely rendered.") from error
    if not sanitized.strip():
        raise ValueError("Rendered article content is empty.")
    return sanitized


def build_wordpress_excerpt(article_markdown, max_length=300):
    """Build a plain-text, bounded WordPress excerpt from reviewed Markdown."""
    if not isinstance(article_markdown, str) or not article_markdown.strip():
        raise ValueError("Article Markdown is required to build an excerpt.")
    if not isinstance(max_length, int) or isinstance(max_length, bool) or not 80 <= max_length <= 5000:
        raise ValueError("Excerpt length must be between 80 and 5000 characters.")
    rendered = markdown.markdown(article_markdown, extensions=["extra", "sane_lists"])
    plain = re.sub(r"<[^>]*>", " ", rendered)
    plain = html.unescape(plain)
    plain = " ".join(plain.split())
    if len(plain) > max_length:
        shortened = plain[:max_length].rsplit(" ", 1)[0].rstrip(" ,;:-")
        plain = (shortened or plain[:max_length]).rstrip() + "…"
    return plain


def create_wordpress_draft(
    topic_id,
    article_result,
    progress_path=None,
    client=None,
    featured_image=None,
):
    """Create a verified WordPress draft only after a passing review.

    This function is not called by the starter workflow. It requires the
    separate ALLOW_WORDPRESS_DRAFTS opt-in and never creates public posts.
    """
    assert_not_stopped()
    if not config.ALLOW_WORDPRESS_DRAFTS:
        raise PermissionError("WordPress draft creation is disabled.")
    if not isinstance(topic_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", topic_id):
        raise ValueError("A valid topic ID is required.")

    if not isinstance(article_result, dict):
        raise ValueError("A reviewed article result is required.")
    quality = article_result.get("quality")
    gate_report = quality.get("gate_report") if isinstance(quality, dict) else None
    contract_id = quality.get("pipeline_contract_id") if isinstance(quality, dict) else None
    pipeline_contract = article_result.get("pipeline_contract")
    contract_valid = False
    try:
        validate_pipeline_contract(pipeline_contract)
        contract_valid = (
            pipeline_contract.get("contract_id") == contract_id
            and pipeline_contract.get("title") == article_result.get("title")
        )
    except (TypeError, ValueError):
        contract_valid = False
    article_payload = article_result.get("article")
    article_title_for_hash = (
        article_payload.get("title") if isinstance(article_payload, dict) else None
    )
    article_text_for_hash = (
        article_payload.get("article") if isinstance(article_payload, dict) else None
    )
    article_hash_valid = (
        isinstance(article_title_for_hash, str)
        and article_title_for_hash == article_result.get("title")
        and isinstance(article_text_for_hash, str)
        and isinstance(article_result.get("article_sha256"), str)
        and re.fullmatch(r"[0-9a-f]{64}", article_result["article_sha256"]) is not None
        and hashlib.sha256(
            article_title_for_hash.encode("utf-8")
            + b"\0"
            + article_text_for_hash.encode("utf-8")
        ).hexdigest() == article_result["article_sha256"]
    )
    gates_valid = False
    if isinstance(gate_report, dict):
        try:
            validate_quality_result(
                quality,
                expected_contract_id=contract_id,
                expected_article_sha256=(
                    article_result.get("article_sha256")
                    if article_hash_valid else None
                ),
            )
            recomputed_gates = aggregate_gate_results(
                gate_report.get("gate_results", [])
            )
            gates_valid = (
                gate_report.get("passed") is True
                and gate_report.get("disposition") == "PASS"
                and recomputed_gates["passed"] is True
                and recomputed_gates["disposition"] == "PASS"
                and gate_report.get("gate_results") == recomputed_gates["gate_results"]
            )
        except (TypeError, ValueError):
            gates_valid = False
    if (
        article_result.get("approved_for_review") is not True
        or not isinstance(quality, dict)
        or quality.get("passed") is not True
        or not isinstance(quality.get("evidence_audit"), dict)
        or quality["evidence_audit"].get("passed") is not True
        or not gates_valid
        or not contract_valid
        or not article_hash_valid
        or not isinstance(contract_id, str)
        or not re.fullmatch(r"[0-9a-f]{64}", contract_id)
        or article_result.get("published") is not False
    ):
        raise ValueError(
            "Only an unpublished article that passed review, with a valid contract and every required review gate passed, can be drafted "
            f"(contract_valid={contract_valid}, article_hash_valid={article_hash_valid}, gates_valid={gates_valid})."
        )

    article = article_result.get("article")
    if not isinstance(article, dict):
        raise ValueError("Reviewed article content is missing.")
    title = article.get("title")
    content_markdown = article.get("article")
    if (
        not isinstance(title, str)
        or not title.strip()
        or not isinstance(content_markdown, str)
        or not content_markdown.strip()
    ):
        raise ValueError("Reviewed article content is invalid.")

    # Re-check quotation integrity at the final external handoff boundary.
    # Earlier review results are not a substitute for exact source, DIRECT
    # ledger, and clickable-citation validation on the actual draft payload.
    research_record = article_result.get("research")
    if not isinstance(research_record, dict):
        raise ValueError("Verified research evidence is required for WordPress handoff.")
    source_records = research_record.get("sources")
    if not isinstance(source_records, list) or not source_records:
        source_records = [{
            "source_url": research_record.get("source_url"),
            "content": research_record.get("source_content"),
        }]
    claim_evidence_map = validate_research_claim_ledger_snapshot(research_record)
    validate_published_quotations(
        content_markdown, source_records, claim_evidence_map
    )

    content = render_markdown_for_wordpress(content_markdown)
    excerpt = build_wordpress_excerpt(content_markdown)
    seo_metadata = build_seo_metadata(
        title, content_markdown, article_result.get("primary_keyword", "")
    )

    if client is None:
        site_url = os.getenv("WP_URL", "").strip()
        username = os.getenv("WP_USER", "").strip()
        application_password = os.getenv("WP_APP_PASSWORD", "").strip()
        if not all((site_url, username, application_password)):
            raise ValueError("WordPress credentials must be configured as protected secrets.")
        client = WordPressDraftClient(
            site_url, username, application_password
        )

    # Automated article handoff is staging-only. Keep this check here, above
    # every possible POST or recovery lookup, so injected clients and secret
    # misconfiguration cannot route drafts to the live site.
    api_root = getattr(client, "api_root", "")
    target = urlsplit(api_root)
    if (
        target.scheme != "https"
        or target.hostname != "staging.saaspricinglab.com"
        or target.port not in (None, 443)
        or target.username is not None
        or target.password is not None
    ):
        raise PermissionError(
            "Automated WordPress drafts are restricted to the staging site."
        )

    # Verify the authenticated account's identity and least-privilege role
    # before any create or recovery lookup. This is a read-only GET request.
    identity = client.verify_current_user()
    if (
        not isinstance(identity, dict)
        or identity.get("read_only") is not True
        or identity.get("username") != EXPECTED_WORDPRESS_USERNAME
        or identity.get("username") != getattr(client, "username", None)
        or identity.get("roles") != ["saas_automation"]
    ):
        raise PermissionError(
            "WordPress account verification failed; the dedicated SaaS Automation role is required."
        )

    progress = get_topic_progress(topic_id, progress_path) if progress_path else get_topic_progress(topic_id)
    if progress and progress.get("status") == "published":
        raise WordPressConflictError(
            "This topic is already recorded as publicly published."
        )

    previous_checkpoint = (
        progress.get("checkpoint_data", {}) if isinstance(progress, dict) else {}
    )
    if not isinstance(previous_checkpoint, dict):
        raise WordPressConflictError("The saved article checkpoint is invalid.")

    previous_draft = previous_checkpoint.get("wordpress_draft")
    if "wordpress_draft" in previous_checkpoint and (
        not isinstance(previous_draft, dict)
        or not isinstance(previous_draft.get("post_id"), int)
        or isinstance(previous_draft.get("post_id"), bool)
        or previous_draft["post_id"] <= 0
        or previous_draft.get("slug") != "spl-" + topic_id
        or previous_draft.get("status") != "draft"
        or not isinstance(previous_draft.get("recovered"), bool)
    ):
        raise WordPressConflictError("The saved WordPress draft checkpoint is invalid.")

    pending_image_marker = previous_checkpoint.get("wordpress_featured_image_pending")
    upload_intent_marker = previous_checkpoint.get("wordpress_featured_image_upload_intent")
    if pending_image_marker is not None and upload_intent_marker is not None:
        raise WordPressConflictError(
            "The saved WordPress image checkpoint contains contradictory pending and upload-intent states."
        )
    if upload_intent_marker is not None and (
        not isinstance(upload_intent_marker, dict)
        or not isinstance(upload_intent_marker.get("input_sha256"), str)
        or not re.fullmatch(r"[0-9a-f]{64}", upload_intent_marker["input_sha256"])
        or not isinstance(upload_intent_marker.get("recorded_at"), str)
        or not upload_intent_marker["recorded_at"].strip()
    ):
        raise WordPressConflictError(
            "The saved WordPress featured-image upload-intent checkpoint is invalid."
        )

    uncertain_marker = previous_checkpoint.get("wordpress_draft_uncertain")
    if uncertain_marker is not None and (
        not isinstance(uncertain_marker, dict)
        or uncertain_marker.get("slug") != "spl-" + topic_id
        or not isinstance(uncertain_marker.get("title_sha256"), str)
        or not re.fullmatch(r"[0-9a-f]{64}", uncertain_marker["title_sha256"])
        or not isinstance(uncertain_marker.get("content_sha256"), str)
        or not re.fullmatch(r"[0-9a-f]{64}", uncertain_marker["content_sha256"])
        or not isinstance(uncertain_marker.get("recorded_at"), str)
        or not uncertain_marker["recorded_at"].strip()
    ):
        raise WordPressConflictError("The saved WordPress uncertain-draft checkpoint is invalid.")

    featured_media = None
    featured_image_record = None
    pending_image = previous_checkpoint.get("wordpress_featured_image_pending")
    if pending_image is not None:
        if (
            not isinstance(pending_image, dict)
            or not isinstance(pending_image.get("media_id"), int)
            or isinstance(pending_image.get("media_id"), bool)
            or pending_image["media_id"] <= 0
            or not isinstance(pending_image.get("input_sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", pending_image["input_sha256"])
            or not isinstance(pending_image.get("record"), dict)
            or not isinstance(pending_image["record"].get("media_id"), int)
            or isinstance(pending_image["record"].get("media_id"), bool)
            or pending_image["record"].get("media_id") != pending_image["media_id"]
        ):
            raise WordPressConflictError("The pending WordPress featured-image checkpoint is invalid.")
        if featured_image is not None:
            if not isinstance(featured_image, dict) or not all(
                key in featured_image for key in ("filename", "image_bytes", "alt_text")
            ):
                raise ValueError("Featured image must include filename, image_bytes, and alt_text.")
            if (
                not isinstance(featured_image["filename"], str)
                or not featured_image["filename"].strip()
                or not isinstance(featured_image["alt_text"], str)
                or not featured_image["alt_text"].strip()
                or (featured_image.get("content_type") is not None and not isinstance(featured_image.get("content_type"), str))
                or not isinstance(featured_image["image_bytes"], bytes)
                or not featured_image["image_bytes"]
            ):
                raise ValueError("Featured image filename, bytes, alt text, and content type must be valid.")
            fingerprint_input = "\\0".join((
                featured_image["filename"],
                featured_image["alt_text"],
                featured_image.get("content_type") or "",
            )).encode("utf-8") + b"\0" + featured_image["image_bytes"]
            if hashlib.sha256(fingerprint_input).hexdigest() != pending_image["input_sha256"]:
                raise WordPressConflictError("A different featured image was supplied while draft recovery is pending.")
        featured_media = pending_image["media_id"]
        featured_image_record = pending_image["record"]
    elif featured_image is not None or "wordpress_featured_image_upload_intent" in previous_checkpoint:
        if not isinstance(featured_image, dict) or not all(
            key in featured_image for key in ("filename", "image_bytes", "alt_text")
        ):
            raise ValueError("Featured image must include filename, image_bytes, and alt_text.")
        if (
            not isinstance(featured_image["filename"], str)
            or not featured_image["filename"].strip()
            or not isinstance(featured_image["alt_text"], str)
            or not featured_image["alt_text"].strip()
            or (featured_image.get("content_type") is not None and not isinstance(featured_image.get("content_type"), str))
            or not isinstance(featured_image["image_bytes"], bytes)
            or not featured_image["image_bytes"]
        ):
            raise ValueError("Featured image filename, bytes, alt text, and content type must be valid.")
        if not callable(getattr(client, "upload_image", None)):
            raise ValueError("The configured WordPress client does not support safe media uploads.")
        fingerprint_input = "\\0".join((
            featured_image["filename"],
            featured_image["alt_text"],
            featured_image.get("content_type") or "",
        )).encode("utf-8") + b"\0" + featured_image["image_bytes"]
        input_sha256 = hashlib.sha256(fingerprint_input).hexdigest()
        upload_intent = previous_checkpoint.get("wordpress_featured_image_upload_intent")
        if upload_intent is not None:
            if (
                not isinstance(upload_intent, dict)
                or upload_intent.get("input_sha256") != input_sha256
            ):
                raise WordPressConflictError(
                    "A different featured image was supplied while image-upload recovery is pending."
                )
            lookup = getattr(client, "find_verified_image", None)
            if not callable(lookup):
                raise WordPressUncertainResult(
                    "A previous image upload is unresolved and this client cannot perform read-only recovery."
                )
            featured_image_record = lookup(
                featured_image["filename"], featured_image["image_bytes"],
                featured_image["alt_text"], featured_image.get("content_type"),
            )
            if featured_image_record is None:
                raise WordPressUncertainResult(
                    "A previous image upload remains unconfirmed. No second upload was sent."
                )
        else:
            # Persist intent BEFORE the non-idempotent media POST. If the
            # process stops or the response is lost, later runs only look up.
            intent_checkpoint = {
                **previous_checkpoint,
                "wordpress_featured_image_upload_intent": {
                    "input_sha256": input_sha256,
                    "recorded_at": datetime.now(timezone.utc).isoformat(),
                },
            }
            intent_status = progress.get("status", "in_progress") if isinstance(progress, dict) else "in_progress"
            intent_args = {
                "topic_id": topic_id, "completed_steps": [],
                "status": intent_status, "checkpoint_data": intent_checkpoint,
                "expected_checkpoint_data": previous_checkpoint,
                "replace_checkpoint": True,
            }
            if progress_path is not None:
                intent_args["path"] = progress_path
            save_progress(**intent_args)
            previous_checkpoint = intent_checkpoint
            featured_image_record = client.upload_image(
                featured_image["filename"], featured_image["image_bytes"],
                featured_image["alt_text"], featured_image.get("content_type"),
            )
        if not isinstance(featured_image_record, dict):
            raise WordPressConflictError("WordPress did not return a valid featured image record.")
        featured_media = featured_image_record.get("media_id")
        if not isinstance(featured_media, int) or isinstance(featured_media, bool) or featured_media <= 0:
            raise WordPressConflictError("WordPress did not return a verified featured image ID.")
        pending_image = {
            "media_id": featured_media,
            "input_sha256": input_sha256,
            "record": featured_image_record,
        }
        checkpoint = {
            **{
                key: value for key, value in previous_checkpoint.items()
                if key != "wordpress_featured_image_upload_intent"
            },
            "wordpress_featured_image_pending": pending_image,
        }
        status = progress.get("status", "in_progress") if isinstance(progress, dict) else "in_progress"
        save_args = {
            "topic_id": topic_id,
            "completed_steps": [],
            "status": status,
            "checkpoint_data": checkpoint,
            "expected_checkpoint_data": previous_checkpoint,
                "replace_checkpoint": True,
        }
        if progress_path is not None:
            save_args["path"] = progress_path
        save_progress(**save_args)
        previous_checkpoint = checkpoint

    uncertain_marker = previous_checkpoint.get("wordpress_draft_uncertain")
    if uncertain_marker is not None:
        # The marker is persisted before the first non-idempotent POST.
        # Any later run is read-only until the exact remote draft is found.
        if (
            uncertain_marker.get("slug") != "spl-" + topic_id
            or uncertain_marker.get("title_sha256") != hashlib.sha256(title.encode("utf-8")).hexdigest()
            or uncertain_marker.get("content_sha256") != hashlib.sha256(content.encode("utf-8")).hexdigest()
        ):
            raise WordPressConflictError(
                "A different article is associated with the pending WordPress create attempt."
            )
        draft = client.find_verified_draft(
            topic_id, title, content, excerpt, featured_media,
            seo_metadata=seo_metadata,
        )
        if draft is None:
            raise WordPressUncertainResult(
                "A previous WordPress create attempt is still unconfirmed. "
                "No new create request was sent; manual verification is required."
            )
    else:
        # Claim the topic's draft-create operation under the progress-store
        # lock before POST. Concurrent or restarted workers with a stale
        # checkpoint cannot pass this compare-and-swap and create duplicates.
        marker = {
            "slug": "spl-" + topic_id,
            "title_sha256": hashlib.sha256(title.encode("utf-8")).hexdigest(),
            "content_sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        }
        intent_checkpoint = {
            **previous_checkpoint,
            "wordpress_draft_uncertain": marker,
        }
        intent_status = progress.get("status", "in_progress") if isinstance(progress, dict) else "in_progress"
        intent_args = {
            "topic_id": topic_id,
            "completed_steps": [],
            "status": intent_status,
            "checkpoint_data": intent_checkpoint,
            "expected_checkpoint_data": previous_checkpoint,
            "replace_checkpoint": True,
        }
        if progress_path is not None:
            intent_args["path"] = progress_path
        save_progress(**intent_args)
        previous_checkpoint = intent_checkpoint

        # If the POST outcome is uncertain, leave the pre-write marker in
        # place. Recovery is read-only and never sends a second POST.
        draft = client.create_draft(
            topic_id, title, content, excerpt=excerpt,
            featured_media=featured_media,
            seo_metadata=seo_metadata,
        )

    if (
        not isinstance(draft, dict)
        or not isinstance(draft.get("post_id"), int)
        or isinstance(draft.get("post_id"), bool)
        or draft["post_id"] <= 0
        or draft.get("status") != "draft"
        or draft.get("slug") != "spl-" + topic_id
    ):
        raise WordPressConflictError(
            "WordPress did not confirm a verified draft record."
        )

    if isinstance(previous_draft, dict):
        if (
            previous_draft.get("post_id") != draft["post_id"]
            or previous_draft.get("slug") != draft["slug"]
        ):
            raise WordPressConflictError(
                "A different WordPress draft ID is already recorded for this topic."
            )

    status = progress.get("status", "in_progress") if isinstance(progress, dict) else "in_progress"
    save_args = {
        "topic_id": topic_id,
        "completed_steps": ["wordpress_draft_verified"],
        "status": status,
        "checkpoint_data": {
            **{
                key: value for key, value in previous_checkpoint.items()
                if key not in {"wordpress_draft_uncertain", "wordpress_featured_image_pending"}
            },
            "wordpress_draft": draft,
            **({"wordpress_featured_image": featured_image_record} if featured_image_record else {}),
        },
        "expected_checkpoint_data": previous_checkpoint,
                "replace_checkpoint": True,
    }
    if progress_path is not None:
        save_args["path"] = progress_path
    save_progress(**save_args)

    return draft
