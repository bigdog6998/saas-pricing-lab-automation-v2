import pytest
from datetime import datetime, timezone


from src import article_pipeline
from src.run_deadline import ArticleDeadlineExceeded
from src.research_pipeline import InsufficientResearchEvidenceError
from src.approved_sources import expand_approved_domains, SOURCE_ROLE_VERSION
from src.source_discovery import DISCOVERY_POLICY_VERSION
from src.research_policy import build_research_policy
from src.pipeline_contract import (
    build_pipeline_contract,
    REQUIRED_GATES,
    make_gate_result,
    aggregate_gate_results,
)
from src import research_guardrails
from src.research_guardrails import evaluate_research_sources
from src.evidence_assistant import article_sentences


@pytest.fixture(autouse=True)
def _stub_independent_evidence_audit(monkeypatch):
    """Keep pipeline unit tests offline; the auditor has its own focused tests."""
    monkeypatch.setattr(article_pipeline, "MIN_DISTINCT_SOURCE_DOMAINS", 1)
    monkeypatch.setattr(research_guardrails, "MIN_DISTINCT_SOURCE_DOMAINS", 1)
    monkeypatch.setattr(
        article_pipeline,
        "repair_article",
        lambda article, research_record, diagnostics, title, primary_keyword, word_target=800: {
            "article": article,
            "model": "test-repair-agent",
            "word_count": len(article.split()),
            "attempts": 1,
            "approval_granted": False,
        },
    )
    monkeypatch.setattr(
        article_pipeline,
        "audit_article_claims",
        lambda article, research_record, preflight_report=None: {
            "passed": True,
            "errors": [],
            "sentence_count": len(article_sentences(article)),
            "reviewed_count": len(article_sentences(article)),
            "supported_count": len(article_sentences(article)),
            "non_factual_count": 0,
            "model": "test-auditor",
            "checked_at": "2026-12-10T00:00:00+00:00",
            "sentences": [{
                "text": sentence,
                "verdict": "supported",
                "source_url": research_record["source_url"],
                "quote": research_record["claim_evidence_map"][0]["quote"],
            } for sentence in article_sentences(article)],
        },
    )
    monkeypatch.setattr(
        article_pipeline,
        "audit_article_claims_incremental",
        lambda article, research_record, previous_audit, preflight_report=None:
            article_pipeline.audit_article_claims(article, research_record, preflight_report),
    )
    monkeypatch.setattr(
        article_pipeline,
        "run_assistant_suite",
        lambda **kwargs: {
            "passed": True,
            "disposition": "pass",
            "citation_integrity": {"status": "pass", "errors": []},
            "assistants": [],
        },
    )
from src.progress_store import get_topic_progress, save_progress



def test_pricing_review_passes_final_gate_only_when_disputed_prices_are_omitted(monkeypatch):
    audit = {
        "status": "review",
        "source_count": 1,
        "minimum_source_count": 1,
        "distinct_domain_count": 1,
        "minimum_domain_count": 1,
        "independent_domain_count": 0,
        "minimum_independent_domain_count": 0,
        "prompt_injection": {"detected": False, "findings": []},
        "pricing_verification": {
            "stale_retrieval_sources": [],
            "stale_publisher_date_signal_sources": [],
            "future_publisher_date_signal_sources": [],
        },
        "product_version_verification": {"conflict_detected": False},
        "contradictions": [{
            "plan": "Pro",
            "currency": "USD",
            "billing_period": "monthly",
            "product_scope": "base_subscription",
            "amounts": [20, 25],
            "source_urls": ["https://vendor.example/pricing"],
        }],
        "errors": [],
    }
    article_without_disputed_price = (
        "# Pro plan overview\\n\\n"
        "The Pro plan includes collaboration features. "
        "The vendor page does not provide one unambiguous monthly base price."
    )
    article_with_disputed_price = (
        "# Pro plan pricing\\n\\n"
        "The Pro plan costs $20 per month."
    )

    assert article_pipeline._pricing_conflicts_omitted_from_article(
        article_without_disputed_price, audit
    ) is True
    assert article_pipeline._pricing_conflicts_omitted_from_article(
        article_with_disputed_price, audit
    ) is False

    monkeypatch.setattr(
        article_pipeline,
        "validate_research_claim_ledger_snapshot",
        lambda research_record: None,
    )
    report = article_pipeline._build_pipeline_gate_report(
        research_record={"research_readiness": {"decision": "READY"}},
        source_quality_audit=audit,
        preflight_report={"status": "pass", "errors": []},
        evidence_audit={"passed": True, "errors": []},
        fact_check_report={"passed": True, "audit_issues": [], "audit_errors": []},
        assistant_report={
            "disposition": "pass",
            "citation_integrity": {"status": "pass", "errors": []},
        },
        quality_result={"duplicate_article_ids": [], "errors": []},
        editorial_quality_passed=True,
        article_text=article_without_disputed_price,
    )

    assert report["passed"] is True
    source_gate = next(
        item for item in report["gate_results"]
        if item["gate"] == "source_evidence"
    )
    assert source_gate["status"] == "PASS"
    assert "disputed price claims were omitted" in source_gate["warnings"][0]



def test_invalid_original_quote_becomes_actionable_repair_finding():
    quotation = "A fabricated source quotation"
    article = f'The vendor states “{quotation}”.'
    audit = {
        "passed": True,
        "errors": [],
        "sentences": [{
            "text": article_sentences(article)[0],
            "verdict": "supported",
            "source_url": "https://example.com/pricing",
            "quote": "The vendor states the pricing terms.",
            "reason": "Claim otherwise supported.",
        }],
    }
    error = article_pipeline.PublishedQuotationLedgerMismatchError(
        quotation, "not_found_in_fetched_source"
    )

    result = article_pipeline._attach_quote_integrity_failure(article, audit, error)

    assert result["passed"] is False
    assert result["sentences"][0]["verdict"] == "unsupported"
    assert result["sentences"][0]["source_url"] == ""
    assert result["failure_issue_counts"]["quote_integrity_failure"] == 1
    report = article_pipeline.build_fact_check_report(
        article, result, make_research_record()
    )
    assert report["passed"] is False
    assert report["findings"][0]["verdict"] == "unsupported"
    assert report["findings"][0]["sentence"] == article_sentences(article)[0]



def test_quote_repair_fails_closed_when_audit_sentence_mapping_is_wrong():
    article = 'The vendor states “fabricated quotation”.'
    audit = {
        "passed": True,
        "errors": [],
        "sentences": [{
            "text": "A different sentence was reviewed.",
            "verdict": "supported",
            "source_url": "https://example.com/pricing",
            "quote": "Official pricing details.",
        }],
    }
    error = article_pipeline.PublishedQuotationLedgerMismatchError(
        "fabricated quotation", "not_found_in_fetched_source"
    )

    with pytest.raises(ValueError, match="sentence mapping is inconsistent"):
        article_pipeline._attach_quote_integrity_failure(article, audit, error)


def test_all_invalid_original_quotes_are_mapped_for_one_repair_attempt():
    article = (
        'The vendor states “fabricated quotation alpha”. '
        'The vendor states “fabricated quotation beta”.'
    )
    research = make_research_record()

    quote_errors = article_pipeline._collect_quote_integrity_errors(
        article, research
    )
    audit = {
        "passed": True,
        "errors": [],
        "sentences": [{
            "text": sentence,
            "verdict": "supported",
            "source_url": "https://example.com/pricing",
            "quote": "Official pricing details.",
        } for sentence in article_sentences(article)],
    }

    result = article_pipeline._attach_quote_integrity_failure(
        article, audit, quote_errors
    )

    assert len(quote_errors) == 2
    assert len(result["sentences"]) == 2
    assert all(item["verdict"] == "unsupported" for item in result["sentences"])
    assert result["failure_issue_counts"]["quote_integrity_failure"] == 2


def make_article():
    paragraphs = [
        (
            "A pricing review begins with a clear description of the work a team expects the "
            "software to support. Buyers can list the people who will use the system, the "
            "records they need to manage, and the activities that should become easier. "
            "This preparation makes later comparisons more useful because every plan is "
            "measured against the same practical requirements."
        ),
        (
            "The Basic plan costs $10 per month. The Pro plan costs $20 per month. "
            "A buyer should still confirm the billing period, eligible user count, renewal "
            "terms, and any taxes or additional charges on the official pricing page. "
            "A displayed monthly amount may depend on annual prepayment or a minimum seat "
            "commitment, so the checkout terms deserve a separate review."
        ),
        (
            "Feature comparisons should focus on capabilities that affect daily work. "
            "A small team may value contact management and a simple activity history, "
            "while a larger group may need role controls, reporting, and data exports. "
            "A feature list is most useful when each item is connected to a real workflow "
            "rather than treated as a box to tick."
        ),
        (
            "Usage limits can change the effective value of a plan. Teams should check "
            "whether limits apply to stored records, monthly actions, automation runs, "
            "file uploads, or the number of connected accounts. If the official page does "
            "not explain a limit, the comparison should identify that gap instead of "
            "assuming that a higher tier removes every restriction."
        ),
        (
            "Billing conditions deserve attention before a purchase decision. Review "
            "whether subscriptions renew automatically, whether downgrades take effect "
            "immediately, and how unused time is handled after cancellation. A team can "
            "also record who is authorized to approve renewals and where invoices will "
            "be stored for later reconciliation."
        ),
        (
            "Support and implementation requirements may influence the total effort of "
            "adopting a product. Buyers can compare the support channels that are actually "
            "listed, the availability of onboarding resources, and the work required to "
            "move existing records. These questions help expose costs that are not visible "
            "in the headline subscription amount."
        ),
        (
            "Integration planning should start with the systems a team already depends on. "
            "List the calendars, communication tools, accounting platforms, and data stores "
            "that need to exchange information with the CRM. For each connection, identify "
            "whether it is native, requires a third-party service, or needs custom work. "
            "This inventory helps teams avoid assuming that every advertised connection "
            "works in the same way for every subscription level."
        ),
        (
            "Access and security questions should be documented alongside feature needs. "
            "Review how administrators assign roles, remove former users, and control access "
            "to sensitive records. Teams should also confirm whether audit history, export "
            "controls, and account recovery procedures are described in the official "
            "documentation. If a detail is absent, record it as an open question rather "
            "than filling the gap with an assumption."
        ),
        (
            "A useful final comparison separates confirmed details from unanswered "
            "questions. Keep the source link beside each verified price or plan condition, "
            "record the date the page was checked, and mark unclear items for follow-up. "
            "That process gives decision-makers a concise record without turning estimates "
            "or assumptions into published facts."
        ),
    ]
    return f"""# CRM Software Pricing Guide

## Introduction

{paragraphs[0]}

## Pricing Details

{paragraphs[1]}

## Features and Limitations

{paragraphs[2]}

{paragraphs[3]}

{paragraphs[7]}

## Billing and Support

{paragraphs[4]}

{paragraphs[5]}

{paragraphs[6]}

## Conclusion

{paragraphs[8]}
"""

def make_research_record(title="CRM Software Pricing Guide", research_prompt="Research official CRM pricing.", contract_id=None):
    primary_url = "https://example.com/pricing"
    urls = [
        primary_url,
        "https://example.com/features",
        "https://example.com/limits",
        "https://example.com/billing",
        "https://example.com/credits",
    ]
    contents = [
        "The Basic plan costs $10 per month. The Pro plan costs $20 per month. Both plans include customer support.",
        "Official feature comparison details for CRM plans.",
        "Official usage limits and account restrictions for CRM plans.",
        "Official billing terms and renewal conditions for CRM plans.",
        "Official credit and add-on terms for CRM plans.",
    ]
    checked = datetime.now(timezone.utc).isoformat()
    sources = [
        {
            "requested_source_url": url,
            "source_url": url,
            "checked_at": checked,
            "publisher_date_signals": [],
            "publisher_date_signals_verified": False,
            "source_role": "unclassified_publisher",
            "content": content,
        }
        for url, content in zip(urls, contents)
    ]
    source_content = "\n\n".join(
        f"VERIFIED SOURCE {index + 1}: {item['source_url']}\n"
        f"SOURCE ROLE: {item.get('source_role', 'unclassified_publisher')}\n"
        f"FETCHED AT (UTC; retrieval time only, not publisher publication date): {item['checked_at']}\n{item['content']}"
        for index, item in enumerate(sources)
    )
    record = {
        "topic_id": "crm-pricing",
        "title": title,
        "prompt": research_prompt,
        "requested_source_url": primary_url,
        "requested_source_urls": urls,
        "seed_source_urls": [primary_url],
        "source_url": primary_url,
        "source_urls": urls,
        "sources": sources,
        "approved_domains": expand_approved_domains(["example.com"]),
        "vendor_domains": [],
        "source_role_version": SOURCE_ROLE_VERSION,
        "discovery_policy_version": DISCOVERY_POLICY_VERSION,
        "checked_at": checked,
        "research": (
            "## Claim-Level Evidence Map\n"
            "Claim: The Basic plan costs $10 per month.\n"
            "Source URL: https://example.com/pricing\n"
            "Exact quotation: The Basic plan costs $10 per month.\n"
            "Qualification: Monthly price as stated.\n"
            "Evidence status: DIRECT\n"
            "## Source-Based Findings\nVerified pricing facts.\n"
            "## Pricing and Plans\nThe Basic plan costs $10 per month. "
            "The Pro plan costs $20 per month.\n"
            "## Features and Limitations\nThe plans include customer support.\n"
            "## Missing Information\nNo additional details stated.\n"
            "## Conflicting Information\nNo conflicts found.\n"
            "## General Observations\nCompare plans before choosing.\n"
            "## Research Readiness\nDecision: READY\n"
            "Core questions covered: pricing, plan features, limits, billing.\n"
            "Critical gaps: none"
        ),
        "model": "test-model",
        "source_content": source_content,
        "source_content_length": len(source_content),
        "research_policy": build_research_policy(
            title=title,
            prompt=research_prompt,
        ),
        "research_readiness": {
            "decision": "READY",
            "core_questions_covered": "pricing, plan features, limits, billing.",
            "critical_gaps": "none",
        },
        "claim_evidence_map": [{
            "claim": "The Basic plan costs $10 per month.",
            "source_url": primary_url,
            "quote": "The Basic plan costs $10 per month.",
            "qualification": "Monthly price as stated.",
            "evidence_status": "DIRECT",
        }],
    }
    record["pipeline_contract_id"] = contract_id or build_pipeline_contract(
        title, research_prompt
    )["contract_id"]
    record["source_quality_audit"] = evaluate_research_sources(record)
    return record

def make_article_record():
    article_text = make_article()

    return {
        "title": "CRM Software Pricing Guide",
        "primary_keyword": "CRM software",
        "article": article_text,
        "model": "test-model",
        "source_url": "https://example.com/pricing",
        "source_urls": make_research_record()["source_urls"],
        "word_count": len(article_text.split()),
    }


def configure_new_topic(monkeypatch):
    calls = {"registration": 0}

    monkeypatch.setattr(
        article_pipeline,
        "find_duplicate_topic",
        lambda title, remote_topics=None: False,
    )

    def fake_register(title):
        calls["registration"] += 1
        return {
            "topic_id": "crm-software-pricing-guide",
            "title": title,
            "status": "new",
        }

    monkeypatch.setattr(
        article_pipeline,
        "register_topic",
        fake_register,
    )

    return calls


def test_article_pipeline_runs_all_stages(monkeypatch, tmp_path):
    research_record = make_research_record()
    article_text = make_article()
    registration_calls = configure_new_topic(monkeypatch)

    calls = {"research": 0, "writing": 0}

    def fake_research(**kwargs):
        calls["research"] += 1
        return research_record

    def fake_writer(**kwargs):
        calls["writing"] += 1
        return {
            "title": kwargs["title"],
            "primary_keyword": kwargs["primary_keyword"],
            "article": article_text,
            "model": "test-model",
            "source_url": research_record["source_url"],
            "word_count": len(article_text.split()),
        }

    monkeypatch.setattr(
        article_pipeline,
        "research_official_source",
        fake_research,
    )
    monkeypatch.setattr(
        article_pipeline,
        "write_article",
        fake_writer,
    )

    result = article_pipeline.create_article(
        topic_id="crm-pricing",
        title="CRM Software Pricing Guide",
        research_prompt="Research official CRM pricing.",
        source_url="https://example.com/pricing",
        approved_domains=["example.com"],
        primary_keyword="CRM software",
        progress_path=tmp_path / "progress.json",
    )

    assert calls["research"] == 1
    assert calls["writing"] == 1
    assert registration_calls["registration"] == 1
    assert result["registration"]["status"] == "new"
    assert result["published"] is False
    assert result["approved_for_review"] is True
    assert result["quality"]["passed"] is True
    assert result["quality"]["gate_report"]["disposition"] == "PASS"
    assert result["quality"]["pipeline_contract_id"]


def test_pipeline_rejects_word_target_above_safe_processing_limit_before_research(monkeypatch, tmp_path):
    configure_new_topic(monkeypatch)
    research_calls = []
    monkeypatch.setattr(
        article_pipeline,
        "research_official_source",
        lambda **kwargs: research_calls.append(kwargs),
    )
    with pytest.raises(ValueError, match="no greater than 4000"):
        article_pipeline.create_article(
            topic_id="crm-pricing",
            title="CRM Software Pricing Guide",
            research_prompt="Research official CRM pricing.",
            source_url="https://example.com/pricing",
            approved_domains=["example.com"],
            primary_keyword="CRM software",
            word_target=4001,
            progress_path=tmp_path / "progress.json",
        )
    assert research_calls == []


def test_article_pipeline_stops_after_one_independently_rejected_repair(
    monkeypatch, tmp_path
):
    research_record = make_research_record()
    article_text = make_article()
    registration_calls = configure_new_topic(monkeypatch)
    repair_calls = []
    audit_calls = []

    monkeypatch.setattr(
        article_pipeline, "research_official_source",
        lambda **kwargs: research_record,
    )
    monkeypatch.setattr(
        article_pipeline, "write_article",
        lambda **kwargs: {
            "title": kwargs["title"],
            "primary_keyword": kwargs["primary_keyword"],
            "article": article_text,
            "model": "test-model",
            "source_url": research_record["source_url"],
            "word_count": len(article_text.split()),
        },
    )

    def reject_audit(article, research_record, preflight_report=None):
        audit_calls.append(article)
        return {
            "passed": False,
            "errors": ["An article sentence was not verified: unsupported"],
            "sentence_count": 12,
            "reviewed_count": 12,
            "supported_count": 11,
            "non_factual_count": 0,
            "model": "test-auditor",
            "checked_at": "2026-12-10T00:00:00+00:00",
            "sentences": [],
        }

    def repair_once_per_call(article, research_record, diagnostics, title,
                             primary_keyword, word_target=800):
        repair_calls.append(diagnostics)
        return {
            "article": article,
            "model": "test-repair-agent",
            "word_count": len(article.split()),
            "attempts": len(repair_calls),
            "approval_granted": False,
        }

    monkeypatch.setattr(article_pipeline, "audit_article_claims", reject_audit)
    monkeypatch.setattr(article_pipeline, "repair_article", repair_once_per_call)

    result = article_pipeline.create_article(
        topic_id="crm-pricing",
        title="CRM Software Pricing Guide",
        research_prompt="Research official CRM pricing.",
        source_url="https://example.com/pricing",
        approved_domains=["example.com"],
        primary_keyword="CRM software",
        progress_path=tmp_path / "progress.json",
    )

    # The mock deliberately returns the unchanged article, so the
    # no-progress safeguard must stop after the first repair attempt.
    assert len(repair_calls) == 1
    # The no-progress safeguard stops before another independent audit.
    assert len(audit_calls) == 1
    assert result["article"]["repair"]["attempts"] == 1
    assert len(result["article"]["repair"]["history"]) == 1
    assert result["article"]["repair"]["history"][0]["no_progress"] is True
    assert result["article"]["repair"]["approval_granted"] is False
    assert result["approved_for_review"] is False
    assert result["published"] is False
    assert registration_calls["registration"] == 0
    assert result["registration"] is None


def test_unsupported_number_prevents_review_approval(monkeypatch, tmp_path):
    research_record = make_research_record()
    article_text = make_article().replace(
        "The Pro plan costs $20 per month.",
        "The Pro plan costs $20 per month and supports 500 users.",
    )
    registration_calls = configure_new_topic(monkeypatch)

    monkeypatch.setattr(
        article_pipeline,
        "research_official_source",
        lambda **kwargs: research_record,
    )

    monkeypatch.setattr(
        article_pipeline,
        "write_article",
        lambda **kwargs: {
            "title": kwargs["title"],
            "primary_keyword": kwargs["primary_keyword"],
            "article": article_text,
            "model": "test-model",
            "source_url": research_record["source_url"],
            "word_count": len(article_text.split()),
        },
    )

    progress_path = tmp_path / "progress.json"
    result = article_pipeline.create_article(
        topic_id="crm-pricing",
        title="CRM Software Pricing Guide",
        research_prompt="Research official CRM pricing.",
        source_url="https://example.com/pricing",
        approved_domains=["example.com"],
        primary_keyword="CRM software",
        progress_path=progress_path,
    )

    from src.progress_store import get_topic_progress
    assert get_topic_progress("crm-pricing", progress_path)["status"] == "needs_review"
    assert result["approved_for_review"] is False
    assert result["published"] is False
    assert "500" in result["quality"]["unsupported_numbers"]
    assert registration_calls["registration"] == 0
    assert result["registration"] is None


def test_missing_approved_domains_fails_before_research(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(
        article_pipeline,
        "research_official_source",
        lambda **kwargs: pytest.fail("Research should not run."),
    )

    with pytest.raises(
        ValueError,
        match="Approved source domains are required.",
    ):
        article_pipeline.create_article(
            topic_id="crm-pricing",
            title="CRM Software Pricing Guide",
            research_prompt="Research official CRM pricing.",
            source_url="https://example.com/pricing",
            approved_domains=[],
            primary_keyword="CRM software",
            progress_path=tmp_path / "progress.json",
        )


def test_duplicate_topic_stops_before_research(monkeypatch, tmp_path):
    monkeypatch.setattr(
        article_pipeline,
        "find_duplicate_topic",
        lambda title, remote_topics=None: True,
    )

    monkeypatch.setattr(
        article_pipeline,
        "research_official_source",
        lambda **kwargs: pytest.fail(
            "Duplicate topics must not be researched."
        ),
    )

    with pytest.raises(
        ValueError,
        match="This topic has already been registered.",
    ):
        article_pipeline.create_article(
            topic_id="crm-pricing",
            title="CRM Software Pricing Guide",
            research_prompt="Research official CRM pricing.",
            source_url="https://example.com/pricing",
            approved_domains=["example.com"],
            primary_keyword="CRM software",
            progress_path=tmp_path / "progress.json",
        )


def test_reuses_saved_research_without_researching(
    monkeypatch,
    tmp_path,
):
    research_record = make_research_record()
    calls = {"research": 0, "writing": 0}

    save_progress(
        "crm-pricing",
        ["research"],
        checkpoint_data={"research": research_record},
        path=tmp_path / "progress.json",
    )

    configure_new_topic(monkeypatch)

    def unexpected_research(**kwargs):
        calls["research"] += 1
        raise AssertionError("Saved research should be reused.")

    def fake_writer(**kwargs):
        calls["writing"] += 1
        return make_article_record()

    monkeypatch.setattr(
        article_pipeline,
        "research_official_source",
        unexpected_research,
    )
    monkeypatch.setattr(
        article_pipeline,
        "write_article",
        fake_writer,
    )

    result = article_pipeline.create_article(
        topic_id="crm-pricing",
        title="CRM Software Pricing Guide",
        research_prompt="Research official CRM pricing.",
        source_url="https://example.com/pricing",
        approved_domains=["example.com"],
        primary_keyword="CRM software",
        progress_path=tmp_path / "progress.json",
    )

    assert calls["research"] == 0
    assert calls["writing"] == 1
    research_without_contract = dict(result["research"])
    assert research_without_contract.pop("pipeline_contract")["contract_id"]
    assert research_without_contract == research_record
    assert result["approved_for_review"] is True


def test_reuses_saved_article_without_rewriting(
    monkeypatch,
    tmp_path,
):
    research_record = make_research_record()
    article_record = make_article_record()
    registration_calls = configure_new_topic(monkeypatch)

    save_progress(
        "crm-pricing",
        ["research", "draft"],
        checkpoint_data={
            "research": research_record,
            "article": article_record,
        },
        path=tmp_path / "progress.json",
    )

    monkeypatch.setattr(
        article_pipeline,
        "research_official_source",
        lambda **kwargs: pytest.fail("Saved research should be reused."),
    )
    monkeypatch.setattr(
        article_pipeline,
        "write_article",
        lambda **kwargs: pytest.fail("Saved article should be reused."),
    )

    result = article_pipeline.create_article(
        topic_id="crm-pricing",
        title="CRM Software Pricing Guide",
        research_prompt="Research official CRM pricing.",
        source_url="https://example.com/pricing",
        approved_domains=["example.com"],
        primary_keyword="CRM software",
        progress_path=tmp_path / "progress.json",
    )

    research_without_contract = dict(result["research"])
    assert research_without_contract.pop("pipeline_contract")["contract_id"]
    assert research_without_contract == research_record
    assert result["article"] == article_record
    assert result["approved_for_review"] is True
    assert registration_calls["registration"] == 1
    assert result["published"] is False


def test_saved_registration_is_not_repeated(
    monkeypatch,
    tmp_path,
):
    # This test exercises local checkpoint/registry behavior only. Keep the
    # live WordPress inventory out of unit tests to avoid external-site coupling.
    monkeypatch.setattr(article_pipeline.config, "AUTOMATION_ENABLED", False)
    research_record = make_research_record()
    article_record = make_article_record()
    registration = {
        "topic_id": "crm-software-pricing-guide",
        "title": "CRM Software Pricing Guide",
        "status": "new",
    }

    save_progress(
        "crm-pricing",
        ["research", "draft", "quality_check"],
        status="completed",
        checkpoint_data={
            "research": research_record,
            "article": article_record,
            "registration": registration,
        },
        path=tmp_path / "progress.json",
    )

    monkeypatch.setattr(
        article_pipeline,
        "find_duplicate_topic",
        lambda title, remote_topics=None: True,
    )
    monkeypatch.setattr(
        article_pipeline,
        "research_official_source",
        lambda **kwargs: pytest.fail("Saved work should be reused."),
    )
    monkeypatch.setattr(
        article_pipeline,
        "write_article",
        lambda **kwargs: pytest.fail("Saved work should be reused."),
    )
    monkeypatch.setattr(
        article_pipeline,
        "register_topic",
        lambda title: pytest.fail("Registration should not repeat."),
    )

    result = article_pipeline.create_article(
        topic_id="crm-pricing",
        title="CRM Software Pricing Guide",
        research_prompt="Research official CRM pricing.",
        source_url="https://example.com/pricing",
        approved_domains=["example.com"],
        primary_keyword="CRM software",
        progress_path=tmp_path / "progress.json",
    )

    assert result["registration"] == registration
    assert result["approved_for_review"] is True
    assert result["published"] is False


def test_recovers_existing_registration_without_registering_again(
    monkeypatch,
    tmp_path,
):
    # This test exercises local checkpoint/registry behavior only. Keep the
    # live WordPress inventory out of unit tests to avoid external-site coupling.
    monkeypatch.setattr(article_pipeline.config, "AUTOMATION_ENABLED", False)
    research_record = make_research_record()
    article_record = make_article_record()

    registration = {
        "topic_id": "crm-software-pricing-guide",
        "title": "CRM Software Pricing Guide",
        "status": "new",
    }

    save_progress(
        "crm-pricing",
        ["research", "draft"],
        checkpoint_data={
            "research": research_record,
            "article": article_record,
        },
        path=tmp_path / "progress.json",
    )

    monkeypatch.setattr(
        article_pipeline,
        "find_duplicate_topic",
        lambda title, remote_topics=None: True,
    )
    monkeypatch.setattr(
        article_pipeline,
        "get_registered_topic",
        lambda title: registration,
    )
    monkeypatch.setattr(
        article_pipeline,
        "research_official_source",
        lambda **kwargs: pytest.fail("Saved research should be reused."),
    )
    monkeypatch.setattr(
        article_pipeline,
        "write_article",
        lambda **kwargs: pytest.fail("Saved article should be reused."),
    )
    monkeypatch.setattr(
        article_pipeline,
        "register_topic",
        lambda title: pytest.fail("Existing registration should be reused."),
    )

    result = article_pipeline.create_article(
        topic_id="crm-pricing",
        title="CRM Software Pricing Guide",
        research_prompt="Research official CRM pricing.",
        source_url="https://example.com/pricing",
        approved_domains=["example.com"],
        primary_keyword="CRM software",
        progress_path=tmp_path / "progress.json",
    )

    assert result["registration"] == registration
    assert result["approved_for_review"] is True
    assert result["published"] is False


def test_published_status_is_preserved_when_article_is_reprocessed(
    monkeypatch,
    tmp_path,
):
    # This test exercises local checkpoint/registry behavior only. Keep the
    # live WordPress inventory out of unit tests to avoid external-site coupling.
    monkeypatch.setattr(article_pipeline.config, "AUTOMATION_ENABLED", False)
    from src.progress_store import mark_published, get_topic_progress

    research_record = make_research_record()
    article_record = make_article_record()
    registration = {
        "topic_id": "crm-software-pricing-guide",
        "title": "CRM Software Pricing Guide",
        "status": "new",
    }

    progress_path = tmp_path / "progress.json"

    save_progress(
        "crm-pricing",
        ["research", "draft", "quality_check"],
        status="completed",
        checkpoint_data={
            "research": research_record,
            "article": article_record,
            "registration": registration,
        },
        path=progress_path,
    )

    mark_published("crm-pricing", 123, path=progress_path)

    monkeypatch.setattr(
        article_pipeline,
        "find_duplicate_topic",
        lambda title, remote_topics=None: True,
    )
    monkeypatch.setattr(
        article_pipeline,
        "get_registered_topic",
        lambda title: registration,
    )

    result = article_pipeline.create_article(
        topic_id="crm-pricing",
        title="CRM Software Pricing Guide",
        research_prompt="Research official CRM pricing.",
        source_url="https://example.com/pricing",
        approved_domains=["example.com"],
        primary_keyword="CRM software",
        progress_path=progress_path,
    )

    saved = get_topic_progress("crm-pricing", progress_path)

    assert result["published"] is False
    assert saved["status"] == "published"
    assert saved["article_id"] == "123"


def test_changed_title_refreshes_research_and_article_checkpoint(
    monkeypatch,
    tmp_path,
):
    research_record = make_research_record()
    old_article_record = make_article_record()

    progress_path = tmp_path / "progress.json"

    save_progress(
        "crm-pricing",
        ["research", "draft"],
        checkpoint_data={
            "research": research_record,
            "article": old_article_record,
            "pipeline_inputs": {
                "title": "Old CRM Pricing Guide",
                "research_prompt": "Research official CRM pricing.",
                "source_url": "https://example.com/pricing",
                "additional_source_urls": [],
                "approved_domains": expand_approved_domains(["example.com"]),
                "vendor_domains": [],
                "source_role_version": SOURCE_ROLE_VERSION,
                "discovery_policy_version": DISCOVERY_POLICY_VERSION,
                "primary_keyword": "CRM software",
                "word_target": 1800,
            },
        },
        path=progress_path,
    )

    calls = {"research": 0, "writing": 0}

    monkeypatch.setattr(
        article_pipeline,
        "find_duplicate_topic",
        lambda title, remote_topics=None: False,
    )
    monkeypatch.setattr(
        article_pipeline,
        "research_official_source",
        lambda **kwargs: calls.update(
            research=calls["research"] + 1
        ) or make_research_record(
            title=kwargs["pipeline_contract"]["title"],
            research_prompt=kwargs["prompt"],
            contract_id=kwargs["pipeline_contract"]["contract_id"],
        ),
    )

    def fake_writer(**kwargs):
        calls["writing"] += 1
        article_text = make_article()

        return {
            "title": kwargs["title"],
            "primary_keyword": kwargs["primary_keyword"],
            "article": article_text,
            "model": "test-model",
            "source_url": research_record["source_url"],
            "word_count": len(article_text.split()),
        }

    monkeypatch.setattr(
        article_pipeline,
        "write_article",
        fake_writer,
    )

    result = article_pipeline.create_article(
        topic_id="crm-pricing",
        title="Updated CRM Pricing Guide",
        research_prompt="Research official CRM pricing.",
        source_url="https://example.com/pricing",
        approved_domains=["example.com"],
        primary_keyword="CRM software",
        progress_path=progress_path,
    )

    assert calls["research"] == 1
    assert calls["writing"] == 1
    assert result["title"] == "Updated CRM Pricing Guide"


def test_changed_research_prompt_refreshes_research_and_article(
    monkeypatch,
    tmp_path,
):
    old_research = make_research_record()
    old_article = make_article_record()

    progress_path = tmp_path / "progress.json"

    save_progress(
        "crm-pricing",
        ["research", "draft"],
        checkpoint_data={
            "research": old_research,
            "article": old_article,
            "pipeline_inputs": {
                "title": "CRM Software Pricing Guide",
                "research_prompt": "Old research prompt.",
                "source_url": "https://example.com/pricing",
                "additional_source_urls": [],
                "approved_domains": expand_approved_domains(["example.com"]),
                "vendor_domains": [],
                "source_role_version": SOURCE_ROLE_VERSION,
                "discovery_policy_version": DISCOVERY_POLICY_VERSION,
                "primary_keyword": "CRM software",
                "word_target": 1800,
            },
        },
        path=progress_path,
    )

    calls = {"research": 0, "writing": 0}
    configure_new_topic(monkeypatch)

    def fake_research(**kwargs):
        calls["research"] += 1
        assert kwargs["prompt"] == "Updated research prompt."
        return make_research_record(
            title=kwargs["pipeline_contract"]["title"],
            research_prompt=kwargs["prompt"],
            contract_id=kwargs["pipeline_contract"]["contract_id"],
        )

    def fake_writer(**kwargs):
        calls["writing"] += 1
        return make_article_record()

    monkeypatch.setattr(
        article_pipeline,
        "research_official_source",
        fake_research,
    )
    monkeypatch.setattr(
        article_pipeline,
        "write_article",
        fake_writer,
    )

    result = article_pipeline.create_article(
        topic_id="crm-pricing",
        title="CRM Software Pricing Guide",
        research_prompt="Updated research prompt.",
        source_url="https://example.com/pricing",
        approved_domains=["example.com"],
        primary_keyword="CRM software",
        progress_path=progress_path,
    )

    assert calls["research"] == 1
    assert calls["writing"] == 1
    saved = get_topic_progress("crm-pricing", progress_path)
    assert saved["checkpoint_data"]["previous_research"] == old_research
    assert result["approved_for_review"] is True


def test_stale_research_refresh_preserves_existing_failure_attempt_count(
    monkeypatch,
    tmp_path,
):
    configure_new_topic(monkeypatch)
    progress_path = tmp_path / "progress.json"
    title = "CRM Software Pricing Guide"
    prompt = "Research official CRM pricing."
    contract = build_pipeline_contract(title, prompt, 2200)
    current_inputs = {
        "title": title,
        "research_prompt": prompt,
        "source_url": "https://example.com/pricing",
        "additional_source_urls": [],
        "approved_domains": expand_approved_domains(["example.com"]),
        "vendor_domains": [],
        "source_role_version": SOURCE_ROLE_VERSION,
        "discovery_policy_version": DISCOVERY_POLICY_VERSION,
        "primary_keyword": "CRM software",
        "word_target": 2200,
        "pipeline_contract_id": contract["contract_id"],
        "research_policy_id": contract["research_policy_id"],
        "editorial_policy_id": contract["editorial_policy_id"],
    }
    stale_research = make_research_record()
    stale_research["checked_at"] = "2020-01-01T00:00:00+00:00"
    save_progress(
        "crm-pricing",
        [],
        status="failed",
        checkpoint_data={
            "research": stale_research,
            "failure": {"attempt_count": 2, "stage": "research"},
            "pipeline_inputs": current_inputs,
        },
        path=progress_path,
    )

    def fail_fresh_research(**kwargs):
        raise RuntimeError("simulated fresh research outage")

    monkeypatch.setattr(
        article_pipeline,
        "research_official_source",
        fail_fresh_research,
    )

    with pytest.raises(RuntimeError, match="simulated fresh research outage"):
        article_pipeline.create_article(
            topic_id="crm-pricing",
            title=title,
            research_prompt=prompt,
            source_url="https://example.com/pricing",
            approved_domains=["example.com"],
            primary_keyword="CRM software",
            progress_path=progress_path,
        )

    saved = get_topic_progress("crm-pricing", progress_path)
    assert saved["status"] == "failed"
    assert saved["checkpoint_data"]["failure"]["attempt_count"] == 3
    assert "research" not in saved["checkpoint_data"]


def test_research_checkpoint_rejects_stale_source_evidence():
    record = make_research_record()
    record["checked_at"] = "2020-01-01T00:00:00+00:00"

    with pytest.raises(ValueError, match="24-hour evidence freshness window"):
        article_pipeline.validate_research_checkpoint(
            record,
            "crm-pricing",
            "Research official CRM pricing.",
            "https://example.com/pricing",
        )


def test_research_checkpoint_rejects_invalid_source_url():
    record = make_research_record()
    record["requested_source_url"] = "https://example.com/pricing"
    record["source_url"] = "http://example.com/pricing"

    with pytest.raises(ValueError, match="invalid source URL"):
        article_pipeline.validate_research_checkpoint(
            record,
            "crm-pricing",
            "Research official CRM pricing.",
            "https://example.com/pricing",
        )


def test_research_checkpoint_rejects_unapproved_source_domain():
    record = make_research_record()

    with pytest.raises(
        ValueError,
        match="not currently approved",
    ):
        article_pipeline.validate_research_checkpoint(
            record,
            "crm-pricing",
            "Research official CRM pricing.",
            "https://example.com/pricing",
            approved_domains=["trusted-example.com"],
        )


def test_research_checkpoint_rejects_changed_approved_domains():
    record = make_research_record()
    record["approved_domains"] = [
        "example.com",
        "another-example.com",
    ]

    with pytest.raises(
        ValueError,
        match="not currently approved",
    ):
        article_pipeline.validate_research_checkpoint(
            record,
            "crm-pricing",
            "Research official CRM pricing.",
            "https://example.com/pricing",
            approved_domains=["example.com"],
        )


def test_research_checkpoint_accepts_current_approved_domain():
    record = make_research_record()
    record["approved_domains"] = expand_approved_domains(["example.com"])

    result = article_pipeline.validate_research_checkpoint(
        record,
        "crm-pricing",
        "Research official CRM pricing.",
        "https://example.com/pricing",
        approved_domains=["example.com"],
    )

    assert result is None


def test_research_checkpoint_rejects_individually_stale_source_evidence():
    record = make_research_record()
    record["sources"][0]["checked_at"] = "2020-01-01T00:00:00+00:00"

    with pytest.raises(ValueError, match="invalid additional source evidence"):
        article_pipeline.validate_research_checkpoint(
            record,
            "crm-pricing",
            "Research official CRM pricing.",
            "https://example.com/pricing",
            approved_domains=["example.com"],
        )


def test_research_checkpoint_rejects_verified_publisher_date_signals():
    record = make_research_record()
    record["sources"][0]["publisher_date_signals_verified"] = True

    with pytest.raises(ValueError, match="invalid additional source evidence"):
        article_pipeline.validate_research_checkpoint(
            record,
            "crm-pricing",
            "Research official CRM pricing.",
            "https://example.com/pricing",
            approved_domains=["example.com"],
        )


def test_research_checkpoint_rejects_malformed_publisher_date_signals():
    record = make_research_record()
    record["sources"][0]["publisher_date_signals"] = [
        {"signal_type": "invented", "value": "2026-12-01",
         "source": "html_meta:date", "verification_status": "unverified"}
    ]

    with pytest.raises(ValueError, match="invalid additional source evidence"):
        article_pipeline.validate_research_checkpoint(
            record,
            "crm-pricing",
            "Research official CRM pricing.",
            "https://example.com/pricing",
            approved_domains=["example.com"],
        )


def test_research_checkpoint_rejects_forged_independent_publisher_role():
    record = make_research_record()
    record["sources"][0]["source_role"] = "industry_reporting"
    record["source_content"] = record["source_content"].replace(
        "SOURCE ROLE: unclassified_publisher",
        "SOURCE ROLE: industry_reporting",
        1,
    )
    record["source_content_length"] = len(record["source_content"])

    with pytest.raises(ValueError, match="invalid additional source evidence") as error:
        article_pipeline.validate_research_checkpoint(
            record,
            "crm-pricing",
            "Research official CRM pricing.",
            "https://example.com/pricing",
            approved_domains=["example.com"],
        )
    assert "publisher role does not match" in str(error.value.__cause__)


def test_research_checkpoint_rejects_changed_vendor_identity():
    record = make_research_record()
    with pytest.raises(ValueError, match="vendor identity does not match"):
        article_pipeline.validate_research_checkpoint(
            record,
            "crm-pricing",
            "Research official CRM pricing.",
            "https://example.com/pricing",
            approved_domains=["example.com"],
            vendor_domains=["other.example"],
        )


@pytest.mark.parametrize(
    "timestamp",
    [
        "",
        "not-a-date",
        "2026-12-04T12:00:00",
    ],
)
def test_research_checkpoint_rejects_invalid_timestamp(timestamp):
    record = make_research_record()
    record["checked_at"] = timestamp

    with pytest.raises(ValueError, match="verification date"):
        article_pipeline.validate_research_checkpoint(
            record,
            "crm-pricing",
            "Research official CRM pricing.",
            "https://example.com/pricing",
        )



def test_research_checkpoint_rejects_missing_topic_policy():
    record = make_research_record()
    record.pop("research_policy")
    with pytest.raises(ValueError, match="missing or invalid topic-adaptive evidence policy"):
        article_pipeline.validate_research_checkpoint(
            record,
            "crm-pricing",
            "Research official CRM pricing.",
            "https://example.com/pricing",
        )


def test_research_checkpoint_rejects_mismatched_readiness_snapshot():
    record = make_research_record()
    record["research_readiness"]["core_questions_covered"] = "pricing only"
    with pytest.raises(ValueError, match="Research Readiness snapshot is missing or inconsistent"):
        article_pipeline.validate_research_checkpoint(
            record,
            "crm-pricing",
            "Research official CRM pricing.",
            "https://example.com/pricing",
        )


def test_research_checkpoint_rejects_missing_readiness_snapshot():
    record = make_research_record()
    record.pop("research_readiness")
    with pytest.raises(ValueError, match="Research Readiness snapshot is missing or inconsistent"):
        article_pipeline.validate_research_checkpoint(
            record,
            "crm-pricing",
            "Research official CRM pricing.",
            "https://example.com/pricing",
        )

def test_research_checkpoint_rejects_oversized_research():
    record = make_research_record()
    record["research"] = "x" * (
        article_pipeline.MAX_RESEARCH_CONTENT + 1
    )

    with pytest.raises(ValueError, match="research content"):
        article_pipeline.validate_research_checkpoint(
            record,
            "crm-pricing",
            "Research official CRM pricing.",
            "https://example.com/pricing",
        )


def test_article_checkpoint_rejects_wrong_title():
    with pytest.raises(ValueError, match="current title"):
        article_pipeline.validate_article_checkpoint(
            make_article_record(),
            title="Different CRM Article",
            primary_keyword="CRM software",
            research_record=make_research_record(),
        )


def test_article_checkpoint_rejects_wrong_keyword():
    with pytest.raises(ValueError, match="current keyword"):
        article_pipeline.validate_article_checkpoint(
            make_article_record(),
            title="CRM Software Pricing Guide",
            primary_keyword="Different keyword",
            research_record=make_research_record(),
        )


def test_article_checkpoint_rejects_wrong_research_source():
    record = make_article_record()
    record["source_url"] = "https://another-example.com/pricing"

    with pytest.raises(ValueError, match="research source"):
        article_pipeline.validate_article_checkpoint(
            record,
            title="CRM Software Pricing Guide",
            primary_keyword="CRM software",
            research_record=make_research_record(),
        )


def test_article_checkpoint_rejects_invalid_word_count():
    record = make_article_record()
    record["word_count"] = 1

    with pytest.raises(ValueError, match="word count"):
        article_pipeline.validate_article_checkpoint(
            record,
            title="CRM Software Pricing Guide",
            primary_keyword="CRM software",
            research_record=make_research_record(),
        )


def test_quality_result_rejects_missing_fields():
    with pytest.raises(ValueError, match="invalid errors"):
        article_pipeline.validate_quality_result(
            {"passed": True}
        )


def _valid_quality_result_for_validator():
    gate_results = [
        make_gate_result(gate, "PASS")
        for gate in REQUIRED_GATES
    ]
    return {
        "passed": True,
        "errors": [],
        "warnings": [],
        "unsupported_numbers": [],
        "pipeline_contract_id": "a" * 64,
        "article_sha256": "c" * 64,
        "gate_report": aggregate_gate_results(gate_results),
    }


def test_quality_result_requires_final_gate_report():
    quality = _valid_quality_result_for_validator()
    quality.pop("gate_report")

    with pytest.raises(ValueError, match="missing or invalid gate report"):
        article_pipeline.validate_quality_result(quality)


def test_quality_result_rejects_missing_required_gate():
    quality = _valid_quality_result_for_validator()
    quality["gate_report"]["gate_results"].pop()

    with pytest.raises(ValueError, match="incomplete or inconsistent gate results"):
        article_pipeline.validate_quality_result(quality)


def test_quality_result_allows_intermediate_report_before_article_hash_is_attached():
    quality = _valid_quality_result_for_validator()
    quality.pop("article_sha256")

    article_pipeline.validate_quality_result(quality)


def test_quality_result_requires_article_hash_when_expected_digest_is_supplied():
    quality = _valid_quality_result_for_validator()
    quality.pop("article_sha256")

    with pytest.raises(ValueError, match="not bound to the exact reviewed article"):
        article_pipeline.validate_quality_result(
            quality,
            expected_article_sha256="c" * 64,
        )


def test_quality_result_rejects_article_hash_mismatch():
    quality = _valid_quality_result_for_validator()

    with pytest.raises(ValueError, match="not bound to the exact reviewed article"):
        article_pipeline.validate_quality_result(
            quality,
            expected_article_sha256="d" * 64,
        )


def test_quality_result_rejects_stale_pipeline_contract_id():
    quality = _valid_quality_result_for_validator()

    with pytest.raises(ValueError, match="missing or stale pipeline contract ID"):
        article_pipeline.validate_quality_result(
            quality,
            expected_contract_id="b" * 64,
        )


def test_quality_result_accepts_complete_current_gate_report():
    quality = _valid_quality_result_for_validator()

    article_pipeline.validate_quality_result(
        quality,
        expected_contract_id="a" * 64,
    )


def test_quality_result_rejects_contradictory_pass():
    with pytest.raises(ValueError, match="inconsistent"):
        article_pipeline.validate_quality_result(
            {
                "passed": True,
                "errors": ["A factual error was found."],
                "warnings": [],
                "unsupported_numbers": [],
            }
        )


def test_quality_result_rejects_pass_with_missing_evidence_sections():
    with pytest.raises(ValueError, match="inconsistent"):
        article_pipeline.validate_quality_result(
            {
                "passed": True,
                "errors": [],
                "warnings": [],
                "unsupported_numbers": [],
                "missing_evidence_sections": ["Pricing and Plans"],
            }
        )


def test_quality_result_rejects_non_boolean_pass():
    with pytest.raises(ValueError, match="invalid results"):
        article_pipeline.validate_quality_result(
            {
                "passed": "true",
                "errors": [],
                "warnings": [],
                "unsupported_numbers": [],
            }
        )


def test_registration_rejects_wrong_title():
    with pytest.raises(ValueError, match="current article title"):
        article_pipeline.validate_registration(
            {
                "topic_id": "crm-pricing",
                "title": "Different Article",
                "status": "new",
            },
            "CRM Software Pricing Guide",
        )


def test_registration_rejects_missing_topic_id():
    with pytest.raises(ValueError, match="invalid topic ID"):
        article_pipeline.validate_registration(
            {
                "title": "CRM Software Pricing Guide",
                "status": "new",
            },
            "CRM Software Pricing Guide",
        )








def test_research_failure_is_recorded_without_error_message_or_secrets(
    monkeypatch,
    tmp_path,
):
    from src.progress_store import get_topic_progress

    configure_new_topic(monkeypatch)

    def fail_research(**kwargs):
        raise RuntimeError("sensitive provider detail must not be stored")

    monkeypatch.setattr(
        article_pipeline,
        "research_official_source",
        fail_research,
    )

    path = tmp_path / "progress.json"

    with pytest.raises(RuntimeError, match="sensitive provider detail"):
        article_pipeline.create_article(
            topic_id="crm-pricing",
            title="CRM Software Pricing Guide",
            research_prompt="Research official CRM pricing.",
            source_url="https://example.com/pricing",
            approved_domains=["example.com"],
            primary_keyword="CRM software",
            progress_path=path,
        )

    progress = get_topic_progress("crm-pricing", path)
    assert progress["status"] == "failed"
    assert progress["checkpoint_data"]["failure"]["stage"] == "research"
    assert progress["checkpoint_data"]["failure"]["error_type"] == "RuntimeError"
    assert "sensitive provider detail" not in str(progress)
    assert progress["checkpoint_data"]["pipeline_inputs"]["title"] == (
        "CRM Software Pricing Guide"
    )


def test_draft_failure_preserves_completed_research_checkpoint(
    monkeypatch,
    tmp_path,
):
    from src.progress_store import get_topic_progress

    research_record = make_research_record()
    configure_new_topic(monkeypatch)

    monkeypatch.setattr(
        article_pipeline,
        "research_official_source",
        lambda **kwargs: research_record,
    )

    def fail_writer(**kwargs):
        raise RuntimeError("draft provider failed")

    monkeypatch.setattr(article_pipeline, "write_article", fail_writer)

    path = tmp_path / "progress.json"

    with pytest.raises(RuntimeError, match="draft provider failed"):
        article_pipeline.create_article(
            topic_id="crm-pricing",
            title="CRM Software Pricing Guide",
            research_prompt="Research official CRM pricing.",
            source_url="https://example.com/pricing",
            approved_domains=["example.com"],
            primary_keyword="CRM software",
            progress_path=path,
        )

    progress = get_topic_progress("crm-pricing", path)
    assert progress["status"] == "failed"
    assert progress["checkpoint_data"]["failure"]["stage"] == "draft"
    assert progress["checkpoint_data"]["research"] == research_record



def test_failure_checkpoint_increments_safe_attempt_count(tmp_path):
    from src.progress_store import get_topic_progress

    path = tmp_path / "progress.json"
    article_pipeline._record_stage_failure(
        "crm-pricing",
        "research",
        RuntimeError("private provider error details"),
        {"failure": {"attempt_count": 1}, "safe_checkpoint": True},
        {"title": "CRM Pricing Guide"},
        path,
    )

    saved = get_topic_progress("crm-pricing", path)
    failure = saved["checkpoint_data"]["failure"]
    assert saved["status"] == "failed"
    assert failure["attempt_count"] == 2
    assert failure["stage"] == "research"
    assert "private provider error details" not in repr(saved)



def test_article_pipeline_passes_and_preserves_multiple_official_sources(
    monkeypatch, tmp_path
):
    research_record = make_research_record()
    seed_urls = [
        "https://example.com/pricing",
        "https://example.com/features",
        "https://example.com/limits",
        "https://example.com/billing",
        "https://example.com/credits",
    ]
    research_record["seed_source_urls"] = seed_urls
    calls = {"additional_source_urls": None}
    configure_new_topic(monkeypatch)

    def fake_research(**kwargs):
        calls["additional_source_urls"] = kwargs.get("additional_source_urls")
        return research_record

    monkeypatch.setattr(article_pipeline, "research_official_source", fake_research)
    monkeypatch.setattr(
        article_pipeline,
        "write_article",
        lambda **kwargs: {
            "title": kwargs["title"],
            "primary_keyword": kwargs["primary_keyword"],
            "article": make_article(),
            "model": "test-model",
            "source_url": seed_urls[0],
            "source_urls": seed_urls,
            "word_count": len(make_article().split()),
        },
    )

    result = article_pipeline.create_article(
        topic_id="crm-pricing",
        title="CRM Software Pricing Guide",
        research_prompt="Research official CRM pricing.",
        source_url=seed_urls[0],
        additional_source_urls=seed_urls[1:],
        approved_domains=["example.com"],
        primary_keyword="CRM software",
        progress_path=tmp_path / "progress.json",
    )

    assert calls["additional_source_urls"] == seed_urls[1:]
    assert result["approved_for_review"] is True
    assert result["article"]["source_urls"] == seed_urls

def test_changing_additional_sources_invalidates_saved_research(
    monkeypatch, tmp_path
):
    from src.progress_store import get_topic_progress

    configure_new_topic(monkeypatch)
    research_calls = []

    def fake_research(**kwargs):
        seeds = [kwargs["source_url"]] + kwargs.get("additional_source_urls", [])
        research_calls.append(seeds)
        requested = seeds + [
            "https://example.com/discovered-features",
            "https://example.com/discovered-limits",
            "https://example.com/discovered-billing",
        ][: max(0, 5 - len(seeds))]
        records = [
            {
                "requested_source_url": url,
                "source_url": url,
                "checked_at": datetime.now(timezone.utc).isoformat(),
                "publisher_date_signals": [],
                "publisher_date_signals_verified": False,
                "source_role": "unclassified_publisher",
                "content": f"Unique official evidence for source number {index + 1}.",
            }
            for index, url in enumerate(requested)
        ]
        evidence = "\n\n".join(
            f"VERIFIED SOURCE {index + 1}: {item['source_url']}\n"
            f"SOURCE ROLE: {item.get('source_role', 'unclassified_publisher')}\n"
            f"FETCHED AT (UTC; retrieval time only, not publisher publication date): {item['checked_at']}\n{item['content']}"
            for index, item in enumerate(records)
        )
        return {
            "topic_id": "crm-pricing",
            "title": "CRM Software Pricing Guide",
            "prompt": "Research official CRM pricing.",
            "research_policy": build_research_policy(
                title="CRM Software Pricing Guide",
                prompt="Research official CRM pricing.",
            ),
            "research_readiness": {
                "decision": "READY",
                "core_questions_covered": "pricing, plans, billing.",
                "critical_gaps": "none",
            },
            "requested_source_url": seeds[0],
            "requested_source_urls": requested,
            "seed_source_urls": seeds,
            "source_url": records[0]["source_url"],
            "source_urls": [item["source_url"] for item in records],
            "sources": records,
            "approved_domains": expand_approved_domains(["example.com"]),
            "vendor_domains": [],
            "source_role_version": SOURCE_ROLE_VERSION,
            "discovery_policy_version": DISCOVERY_POLICY_VERSION,
            "checked_at": records[-1]["checked_at"],
            "research": (
                "## Claim-Level Evidence Map\n"
                f"Claim: {records[0]['content']}\n"
                f"Source URL: {records[0]['source_url']}\n"
                f"Exact quotation: {records[0]['content']}\n"
                "Qualification: Source text as supplied.\n"
                "Evidence status: DIRECT\n"
                "## Source-Based Findings\nVerified facts.\n"
                "## Pricing and Plans\nPublished pricing.\n"
                "## Features and Limitations\nPublished features.\n"
                "## Missing Information\nNot stated.\n"
                "## Conflicting Information\nNo conflicts.\n"
                "## General Observations\nCompare requirements.\n"
                "## Research Readiness\nDecision: READY\n"
                "Core questions covered: pricing, plans, billing.\n"
                "Critical gaps: none"
            ),
            "claim_evidence_map": [{
                "claim": records[0]["content"],
                "source_url": records[0]["source_url"],
                "quote": records[0]["content"],
                "qualification": "Source text as supplied.",
                "evidence_status": "DIRECT",
            }],
            "model": "test-model",
            "source_content": evidence,
            "source_content_length": len(evidence),
        }

    article_text = make_article()

    def fake_writer(**kwargs):
        source_urls = kwargs["research_record"]["source_urls"]
        return {
            "title": kwargs["title"],
            "primary_keyword": kwargs["primary_keyword"],
            "article": article_text,
            "model": "test-model",
            "source_url": source_urls[0],
            "source_urls": source_urls,
            "word_count": len(article_text.split()),
        }

    monkeypatch.setattr(article_pipeline, "research_official_source", fake_research)
    monkeypatch.setattr(article_pipeline, "write_article", fake_writer)

    path = tmp_path / "progress.json"
    common = {
        "topic_id": "crm-pricing",
        "title": "CRM Software Pricing Guide",
        "research_prompt": "Research official CRM pricing.",
        "source_url": "https://example.com/pricing",
        "approved_domains": expand_approved_domains(["example.com"]),
        "primary_keyword": "CRM software",
        "progress_path": path,
    }

    article_pipeline.create_article(
        **common,
        additional_source_urls=[
            "https://example.com/features",
        ],
    )
    article_pipeline.create_article(
        **common,
        additional_source_urls=[
            "https://example.com/limits",
        ],
    )

    assert research_calls == [
        ["https://example.com/pricing", "https://example.com/features"],
        ["https://example.com/pricing", "https://example.com/limits"],
    ]
    saved = get_topic_progress("crm-pricing", path)
    assert saved["checkpoint_data"]["research"]["seed_source_urls"] == [
        "https://example.com/pricing",
        "https://example.com/limits",
    ]
    assert len(saved["checkpoint_data"]["research"]["requested_source_urls"]) == 5


def test_quality_gate_does_not_reject_a_complete_article_below_2000_words(
    monkeypatch, tmp_path
):
    research_record = make_research_record()
    repeated_paragraph = (
        "Businesses should compare software features, pricing terms, "
        "support options, integrations, and practical requirements "
        "before choosing a product for their teams. "
    ) * 35
    article_text = make_article().replace(
        repeated_paragraph,
        repeated_paragraph[:len(repeated_paragraph) // 7],
    )
    configure_new_topic(monkeypatch)

    monkeypatch.setattr(
        article_pipeline,
        "research_official_source",
        lambda **kwargs: research_record,
    )
    monkeypatch.setattr(
        article_pipeline,
        "write_article",
        lambda **kwargs: {
            "title": kwargs["title"],
            "primary_keyword": kwargs["primary_keyword"],
            "article": article_text,
            "model": "test-model",
            "source_url": "https://example.com/pricing",
            "word_count": len(article_text.split()),
        },
    )

    result = article_pipeline.create_article(
        topic_id="crm-pricing",
        title="CRM Software Pricing Guide",
        research_prompt="Research official CRM pricing.",
        source_url="https://example.com/pricing",
        approved_domains=["example.com"],
        primary_keyword="CRM software",
        word_target=800,
        progress_path=tmp_path / "progress.json",
    )

    assert 500 <= result["article"]["word_count"] < 2000
    assert result["approved_for_review"] is True
    assert not any("editorial completeness floor" in error for error in result["quality"]["errors"])


def test_independent_evidence_audit_failure_prevents_topic_registration(
    monkeypatch,
    tmp_path,
):
    research_record = make_research_record()
    article_text = make_article()
    registration_calls = configure_new_topic(monkeypatch)

    monkeypatch.setattr(
        article_pipeline,
        "research_official_source",
        lambda **kwargs: research_record,
    )
    monkeypatch.setattr(
        article_pipeline,
        "write_article",
        lambda **kwargs: {
            "title": kwargs["title"],
            "primary_keyword": kwargs["primary_keyword"],
            "article": article_text,
            "model": "test-model",
            "source_url": research_record["source_url"],
            "word_count": len(article_text.split()),
        },
    )
    monkeypatch.setattr(
        article_pipeline,
        "audit_article_claims",
        lambda article, research_record, preflight_report=None: {
            "passed": False,
            "errors": ["An article sentence was not verified: uncertain"],
            "sentence_count": 12,
            "reviewed_count": 12,
            "supported_count": 11,
            "non_factual_count": 0,
            "model": "test-auditor",
            "checked_at": "2026-12-10T00:00:00+00:00",
            "sentences": [],
        },
    )
    monkeypatch.setattr(
        article_pipeline,
        "audit_article_claims_incremental",
        lambda article, research_record, previous_audit, preflight_report=None:
            article_pipeline.audit_article_claims(article, research_record, preflight_report),
    )

    result = article_pipeline.create_article(
        topic_id="crm-pricing",
        title="CRM Software Pricing Guide",
        research_prompt="Research official CRM pricing.",
        source_url="https://example.com/pricing",
        approved_domains=["example.com"],
        primary_keyword="CRM software",
        progress_path=tmp_path / "progress.json",
    )

    assert result["approved_for_review"] is False
    assert result["published"] is False
    assert result["quality"]["evidence_audit"]["passed"] is False
    assert registration_calls["registration"] == 0
    assert result["registration"] is None


def test_overlap_check_excludes_existing_registration_for_same_article(
    monkeypatch, tmp_path
):
    # This test exercises local checkpoint/registry behavior only. Keep the
    # live WordPress inventory out of unit tests to avoid external-site coupling.
    monkeypatch.setattr(article_pipeline.config, "AUTOMATION_ENABLED", False)
    observed = {}
    registration = {
        "topic_id": "crm-software-pricing-guide",
        "title": "CRM Software Pricing Guide",
        "status": "new",
    }

    monkeypatch.setattr(
        article_pipeline, "find_duplicate_topic", lambda title, remote_topics=None: False
    )
    monkeypatch.setattr(
        article_pipeline, "get_registered_topic", lambda title: registration
    )

    def capture_overlap(title, exclude_topic_id=None):
        observed["title"] = title
        observed["exclude_topic_id"] = exclude_topic_id
        return []

    monkeypatch.setattr(article_pipeline, "find_topic_overlaps", capture_overlap)

    def stop_before_research(**kwargs):
        raise RuntimeError("test stopped after overlap gate")

    monkeypatch.setattr(
        article_pipeline, "research_official_source", stop_before_research
    )

    with pytest.raises(RuntimeError, match="stopped after overlap gate"):
        article_pipeline.create_article(
            topic_id="crm-pricing",
            title="CRM Software Pricing Guide",
            research_prompt="Research official CRM pricing.",
            source_url="https://example.com/pricing",
            approved_domains=["example.com"],
            primary_keyword="CRM software pricing",
            progress_path=tmp_path / "progress.json",
        )

    assert observed == {
        "title": "CRM Software Pricing Guide",
        "exclude_topic_id": "crm-software-pricing-guide",
    }



def test_stage_failure_checkpoint_preserves_structured_research_diagnostics(monkeypatch, tmp_path):
    captured = {}

    def fake_save_progress(topic_id, posts, **kwargs):
        captured.update(kwargs)

    monkeypatch.setattr(article_pipeline, "save_progress", fake_save_progress)
    diagnostics = {
        "required_sources": 3,
        "actual_sources": 2,
        "required_independent_domains": 3,
        "actual_independent_domains": 2,
        "source_discovery": {"attempts": [{"attempt": 1, "grounded_candidates": 0}]},
    }
    error = InsufficientResearchEvidenceError(diagnostics)
    article_pipeline._record_stage_failure(
        "crm-pricing",
        "research",
        error,
        checkpoint={"saved_research": "preserved"},
        inputs={"vendor_domains": []},
        path=tmp_path / "progress.json",
    )
    saved = captured["checkpoint_data"]
    assert saved["saved_research"] == "preserved"
    assert saved["failure"]["diagnostics"] == diagnostics
    assert saved["failure"]["stage"] == "research"


def test_market_research_with_one_independent_publisher_requires_disclosure():
    report = article_pipeline._single_source_disclosure_report(
        "# SaaS Pricing Models\n\nThis article compares pricing approaches.",
        {"research_policy": {"topic_class": "market_research"}},
        {"source_count": 1, "independent_domain_count": 1},
    )
    assert report["required"] is True
    assert report["passed"] is False
    assert report["status"] == "review"
    assert "not independently corroborated" in report["errors"][0]


@pytest.mark.parametrize(
    "disclosure",
    [
        "This analysis relies on a single-source evidence base.",
        "Only one independent publisher was available for this analysis.",
        "These findings are not independently corroborated.",
    ],
)
def test_clear_single_source_limitation_satisfies_disclosure_gate(disclosure):
    report = article_pipeline._single_source_disclosure_report(
        f"# SaaS Pricing Models\n\n{disclosure}",
        {"research_policy": {"topic_class": "market_research"}},
        {"source_count": 1, "independent_domain_count": 1},
    )
    assert report["required"] is True
    assert report["passed"] is True
    assert report["status"] == "pass"


def test_single_source_disclosure_is_not_required_with_multiple_publishers():
    report = article_pipeline._single_source_disclosure_report(
        "# SaaS Pricing Models\n\nThis article compares pricing approaches.",
        {"research_policy": {"topic_class": "market_research"}},
        {"source_count": 2, "independent_domain_count": 2},
    )
    assert report == {
        "required": False,
        "passed": True,
        "status": "not_required",
        "errors": [],
    }


def test_single_source_disclosure_is_required_for_first_party_product_facts():
    report = article_pipeline._single_source_disclosure_report(
        "# Vendor Pricing\\n\\nThis article relies on a single-source evidence base from the vendor's own official information.",
        {"research_policy": {"topic_class": "first_party_product_facts"}},
        {"source_count": 1, "independent_domain_count": 0},
    )
    assert report["required"] is True
    assert report["passed"] is True



def test_pipeline_accepts_repaired_article_only_after_fresh_independent_pass(
    monkeypatch, tmp_path
):
    research_record = make_research_record()
    original_article = make_article().replace(
        "The Pro plan costs $20 per month.",
        "The Pro plan costs $20 per month and supports 500 users.",
    )
    repaired_article = original_article.replace(
        " and supports 500 users", ""
    )
    registration_calls = configure_new_topic(monkeypatch)
    audit_calls = []
    repair_calls = []

    monkeypatch.setattr(
        article_pipeline,
        "research_official_source",
        lambda **kwargs: research_record,
    )
    monkeypatch.setattr(
        article_pipeline,
        "write_article",
        lambda **kwargs: {
            "title": kwargs["title"],
            "primary_keyword": kwargs["primary_keyword"],
            "article": original_article,
            "model": "test-model",
            "source_url": research_record["source_url"],
            "word_count": len(original_article.split()),
        },
    )

    def audit(article, research, preflight_report=None):
        audit_calls.append(article)
        sentences = article_sentences(article)
        unsupported = "500 users" in article
        findings = [{
            "text": sentence,
            "verdict": (
                "unsupported"
                if unsupported and "500 users" in sentence
                else "supported"
            ),
            "source_url": research["source_url"],
            "quote": research["claim_evidence_map"][0]["quote"],
        } for sentence in sentences]
        supported_count = sum(
            item["verdict"] == "supported" for item in findings
        )
        return {
            "passed": not unsupported,
            "errors": ["Unsupported user-limit claim."] if unsupported else [],
            "sentence_count": len(sentences),
            "reviewed_count": len(sentences),
            "supported_count": supported_count,
            "non_factual_count": 0,
            "model": "test-auditor",
            "checked_at": "2026-12-10T00:00:00+00:00",
            "sentences": findings,
        }

    def repair(article, research_record, diagnostics, title,
               primary_keyword, word_target=2200):
        repair_calls.append(diagnostics)
        assert diagnostics["evidence_audit"]["passed"] is False
        return {
            "article": repaired_article,
            "model": "test-repair-agent",
            "word_count": len(repaired_article.split()),
            "attempts": 1,
            "approval_granted": False,
        }

    monkeypatch.setattr(article_pipeline, "audit_article_claims", audit)
    monkeypatch.setattr(article_pipeline, "audit_article_claims_incremental", lambda article, research_record, previous_audit, preflight_report=None: audit(article, research_record, preflight_report))
    monkeypatch.setattr(article_pipeline, "repair_article", repair)
    monkeypatch.setattr(
        article_pipeline,
        "run_assistant_suite",
        lambda **kwargs: {
            "passed": True,
            "disposition": "pass",
            "citation_integrity": {"status": "pass", "errors": []},
        },
    )

    result = article_pipeline.create_article(
        topic_id="crm-pricing",
        title="CRM Software Pricing Guide",
        research_prompt="Research official CRM pricing.",
        source_url="https://example.com/pricing",
        approved_domains=["example.com"],
        primary_keyword="CRM software",
        progress_path=tmp_path / "progress.json",
    )

    assert len(repair_calls) == 1
    assert len(audit_calls) == 2  # initial audit plus post-repair incremental verification
    assert audit_calls[0] == original_article
    assert audit_calls[1] == repaired_article
    assert "500 users" not in result["article"]["article"]
    assert result["quality"]["evidence_audit"]["passed"] is True
    assert result["quality"]["gate_report"]["passed"] is True
    assert result["approved_for_review"] is True
    assert result["published"] is False
    assert registration_calls["registration"] == 1


def test_repaired_article_is_preserved_when_post_repair_review_raises(
    monkeypatch, tmp_path
):
    research_record = make_research_record()
    original_article = make_article().replace(
        "The Pro plan costs $20 per month.",
        "The Pro plan costs $20 per month and supports 500 users.",
    )
    repaired_article = original_article.replace(
        " and supports 500 users", ""
    )
    registration_calls = configure_new_topic(monkeypatch)
    audit_calls = []
    repair_calls = []

    monkeypatch.setattr(
        article_pipeline,
        "research_official_source",
        lambda **kwargs: research_record,
    )
    monkeypatch.setattr(
        article_pipeline,
        "write_article",
        lambda **kwargs: {
            "title": kwargs["title"],
            "primary_keyword": kwargs["primary_keyword"],
            "article": original_article,
            "model": "test-model",
            "source_url": research_record["source_url"],
            "word_count": len(original_article.split()),
        },
    )

    def audit(article, research, preflight_report=None):
        audit_calls.append(article)
        sentences = article_sentences(article)
        unsupported = "500 users" in article
        findings = [{
            "text": sentence,
            "verdict": (
                "unsupported"
                if unsupported and "500 users" in sentence
                else "supported"
            ),
            "source_url": research["source_url"],
            "quote": research["claim_evidence_map"][0]["quote"],
        } for sentence in sentences]
        supported_count = sum(
            item["verdict"] == "supported" for item in findings
        )
        return {
            "passed": not unsupported,
            "errors": ["Unsupported user-limit claim."] if unsupported else [],
            "sentence_count": len(sentences),
            "reviewed_count": len(sentences),
            "supported_count": supported_count,
            "non_factual_count": 0,
            "model": "test-auditor",
            "checked_at": "2026-12-10T00:00:00+00:00",
            "sentences": findings,
        }

    def repair(article, research_record, diagnostics, title,
               primary_keyword, word_target=2200):
        repair_calls.append(diagnostics)
        assert diagnostics["evidence_audit"]["passed"] is False
        return {
            "article": repaired_article,
            "model": "test-repair-agent",
            "word_count": len(repaired_article.split()),
            "attempts": 1,
            "approval_granted": False,
        }

    monkeypatch.setattr(article_pipeline, "audit_article_claims", audit)
    def fail_post_repair_audit(article, research_record, previous_audit, preflight_report=None):
        raise RuntimeError("simulated post-repair audit outage")

    monkeypatch.setattr(
        article_pipeline, "audit_article_claims_incremental",
        fail_post_repair_audit,
    )
    monkeypatch.setattr(article_pipeline, "repair_article", repair)
    monkeypatch.setattr(
        article_pipeline,
        "run_assistant_suite",
        lambda **kwargs: {
            "passed": True,
            "disposition": "pass",
            "citation_integrity": {"status": "pass", "errors": []},
        },
    )

    with pytest.raises(RuntimeError, match="simulated post-repair audit outage"):
        article_pipeline.create_article(
            topic_id="crm-pricing",
            title="CRM Software Pricing Guide",
            research_prompt="Research official CRM pricing.",
            source_url="https://example.com/pricing",
            approved_domains=["example.com"],
            primary_keyword="CRM software",
            progress_path=tmp_path / "progress.json",
        )

    saved = article_pipeline.get_topic_progress(
        "crm-pricing", tmp_path / "progress.json"
    )
    assert saved["status"] == "failed"
    assert saved["checkpoint_data"]["article"]["article"] == repaired_article
    assert "500 users" not in saved["checkpoint_data"]["article"]["article"]
    assert saved["checkpoint_data"]["failure"]["stage"] == "quality_check"
    saved_inputs = saved["checkpoint_data"]["pipeline_inputs"]
    expected_contract = article_pipeline.build_pipeline_contract(
        "CRM Software Pricing Guide",
        "Research official CRM pricing.",
        2200,
    )
    assert saved_inputs["title"] == "CRM Software Pricing Guide"
    assert saved_inputs["research_prompt"] == "Research official CRM pricing."
    assert saved_inputs["source_url"] == "https://example.com/pricing"
    assert saved_inputs["additional_source_urls"] == []
    assert saved_inputs["approved_domains"] == article_pipeline.expand_approved_domains(["example.com"])
    assert saved_inputs["vendor_domains"] == []
    assert saved_inputs["source_role_version"] == article_pipeline.SOURCE_ROLE_VERSION
    assert saved_inputs["discovery_policy_version"] == article_pipeline.DISCOVERY_POLICY_VERSION
    assert saved_inputs["primary_keyword"] == "CRM software"
    assert saved_inputs["word_target"] == 2200
    assert saved_inputs["pipeline_contract_id"] == expected_contract["contract_id"]
    assert saved_inputs["research_policy_id"] == expected_contract["research_policy_id"]
    assert saved_inputs["editorial_policy_id"] == expected_contract["editorial_policy_id"]
    article_pipeline.validate_research_checkpoint(
        research_record,
        "crm-pricing",
        "Research official CRM pricing.",
        "https://example.com/pricing",
        approved_domains=research_record["approved_domains"],
        additional_source_urls=[],
        vendor_domains=[],
    )
    article_pipeline.validate_article_checkpoint(
        saved["checkpoint_data"]["article"],
        "CRM Software Pricing Guide",
        "CRM software",
        research_record,
    )
    assert registration_calls["registration"] == 0

    # A new process/run must reuse the durable repaired article. Capture any
    # validation rejection so a regression identifies why the checkpoint was lost.
    validation_errors = []
    original_validate_article_checkpoint = article_pipeline.validate_article_checkpoint

    def capture_checkpoint_validation(article, title, primary_keyword, research):
        try:
            return original_validate_article_checkpoint(
                article, title, primary_keyword, research
            )
        except Exception as error:
            validation_errors.append(str(error))
            raise

    monkeypatch.setattr(
        article_pipeline,
        "validate_article_checkpoint",
        capture_checkpoint_validation,
    )
    original_get_topic_progress = article_pipeline.get_topic_progress
    progress_snapshots = []

    def capture_progress(topic_id, path):
        record = original_get_topic_progress(topic_id, path)
        progress_snapshots.append(record)
        return record

    monkeypatch.setattr(
        article_pipeline, "get_topic_progress", capture_progress
    )
    monkeypatch.setattr(
        article_pipeline,
        "write_article",
        lambda **kwargs: (_ for _ in ()).throw(
            AssertionError(
                "Recovered repaired article was not reused; "
                f"checkpoint validation errors: {validation_errors}; "
                f"progress snapshots: {[list(item.get('checkpoint_data', {}).keys()) for item in progress_snapshots if isinstance(item, dict)]}; "
                f"saved inputs: {[item.get('checkpoint_data', {}).get('pipeline_inputs') for item in progress_snapshots if isinstance(item, dict)]}"
            )
        ),
    )
    monkeypatch.setattr(
        article_pipeline,
        "audit_article_claims_incremental",
        lambda article, research_record, previous_audit, preflight_report=None:
            audit(article, research_record, preflight_report),
    )

    resumed = article_pipeline.create_article(
        topic_id="crm-pricing",
        title="CRM Software Pricing Guide",
        research_prompt="Research official CRM pricing.",
        source_url="https://example.com/pricing",
        approved_domains=["example.com"],
        primary_keyword="CRM software",
        progress_path=tmp_path / "progress.json",
    )

    assert resumed["article"]["article"] == repaired_article
    assert "500 users" not in resumed["article"]["article"]
    assert resumed["approved_for_review"] is True
    assert resumed["published"] is False
    assert len(repair_calls) == 1
    assert registration_calls["registration"] == 1


def test_article_writer_receives_only_retained_verified_research_evidence(
    monkeypatch, tmp_path
):
    research_record = make_research_record()
    # Simulate the discovery pipeline retaining two usable pages while
    # excluding a browser-challenge candidate from its evidence inventory.
    accepted_sources = list(research_record["sources"])
    research_record["sources"] = accepted_sources
    research_record["source_urls"] = [
        item["source_url"] for item in accepted_sources
    ]
    research_record["requested_source_urls"] = [
        item["requested_source_url"] for item in accepted_sources
    ]
    research_record["source_content"] = "\n\n".join(
        f"VERIFIED SOURCE {index + 1}: {item['source_url']}\n"
        f"SOURCE ROLE: {item['source_role']}\n"
        f"FETCHED AT (UTC; retrieval time only, not publisher publication date): {item['checked_at']}\n{item['content']}"
        for index, item in enumerate(accepted_sources)
    )
    research_record["source_content_length"] = len(
        research_record["source_content"]
    )
    rejected_candidate_text = (
        "Checking your browser. Verify you are human. "
        "Enable JavaScript and cookies to continue."
    )
    writer_inputs = {}
    configure_new_topic(monkeypatch)

    monkeypatch.setattr(
        article_pipeline,
        "research_official_source",
        lambda **kwargs: research_record,
    )

    def capture_writer(**kwargs):
        writer_inputs.update(kwargs["research_record"])
        article_text = make_article()
        return {
            "title": kwargs["title"],
            "primary_keyword": kwargs["primary_keyword"],
            "article": article_text,
            "model": "test-writer",
            "source_url": research_record["source_url"],
            "source_urls": list(research_record["source_urls"]),
            "word_count": len(article_text.split()),
        }

    monkeypatch.setattr(article_pipeline, "write_article", capture_writer)

    result = article_pipeline.create_article(
        topic_id="crm-pricing",
        title="CRM Software Pricing Guide",
        research_prompt="Research official CRM pricing.",
        source_url="https://example.com/pricing",
        approved_domains=["example.com"],
        primary_keyword="CRM software",
        progress_path=tmp_path / "progress.json",
    )

    assert writer_inputs["sources"] == accepted_sources
    assert writer_inputs["source_urls"] == [
        item["source_url"] for item in accepted_sources
    ]
    assert writer_inputs["source_content"] == research_record["source_content"]
    assert writer_inputs["claim_evidence_map"] == research_record[
        "claim_evidence_map"
    ]
    assert rejected_candidate_text not in writer_inputs["source_content"]
    assert result["article"]["source_urls"] == [
        item["source_url"] for item in accepted_sources
    ]
    assert result["published"] is False



def test_final_gate_blocks_contradictory_fact_check_integrity_report():
    report = article_pipeline._build_pipeline_gate_report(
        research_record={
            **make_research_record(),
            "research_readiness": {"decision": "READY"},
        },
        source_quality_audit={"status": "pass", "errors": []},
        preflight_report={"status": "pass", "errors": []},
        evidence_audit={"passed": True, "errors": []},
        fact_check_report={
            "passed": True,
            "audit_errors": ["Reviewer reported an unresolved audit error."],
            "audit_issues": [],
        },
        assistant_report={
            "disposition": "pass",
            "citation_integrity": {"status": "pass", "errors": []},
        },
        quality_result={"errors": [], "duplicate_article_ids": []},
        editorial_quality_passed=True,
    )
    assert report["passed"] is False
    assert "fact_check_integrity" in report["blocking_gates"]


def test_final_gate_allows_only_nonblocking_duplicate_sentence_diagnostic():
    report = article_pipeline._build_pipeline_gate_report(
        research_record={
            **make_research_record(),
            "research_readiness": {"decision": "READY"},
        },
        source_quality_audit={"status": "pass", "errors": []},
        preflight_report={"status": "pass", "errors": []},
        evidence_audit={"passed": True, "errors": []},
        fact_check_report={
            "passed": True,
            "audit_errors": [],
            "audit_issues": [{"type": "duplicate_article_sentences"}],
        },
        assistant_report={
            "disposition": "pass",
            "citation_integrity": {"status": "pass", "errors": []},
        },
        quality_result={"errors": [], "duplicate_article_ids": []},
        editorial_quality_passed=True,
    )
    assert report["passed"] is True


def test_final_gate_blocks_tampered_claim_ledger_snapshot():
    research = make_research_record()
    research["claim_evidence_map"][0]["claim"] = "A different fabricated claim."
    report = article_pipeline._build_pipeline_gate_report(
        research_record=research,
        source_quality_audit={"status": "pass", "errors": []},
        preflight_report={"status": "pass", "errors": []},
        evidence_audit={"passed": True, "errors": []},
        fact_check_report={
            "passed": True,
            "audit_errors": [],
            "audit_issues": [],
        },
        assistant_report={
            "disposition": "pass",
            "citation_integrity": {"status": "pass", "errors": []},
        },
        quality_result={"errors": [], "duplicate_article_ids": []},
        editorial_quality_passed=True,
    )
    assert report["passed"] is False
    assert "claim_ledger" in report["blocking_gates"]


def test_final_gate_accepts_only_ledger_rebuilt_from_original_brief():
    research = make_research_record()
    report = article_pipeline._build_pipeline_gate_report(
        research_record=research,
        source_quality_audit={"status": "pass", "errors": []},
        preflight_report={"status": "pass", "errors": []},
        evidence_audit={"passed": True, "errors": []},
        fact_check_report={
            "passed": True,
            "audit_errors": [],
            "audit_issues": [{"type": "duplicate_article_sentences"}],
        },
        assistant_report={
            "disposition": "pass",
            "citation_integrity": {"status": "pass", "errors": []},
        },
        quality_result={"errors": [], "duplicate_article_ids": []},
        editorial_quality_passed=True,
    )
    assert report["passed"] is True


def test_30_day_integrated_pipeline_backtest_runs_120_offline_opportunities(
    monkeypatch, tmp_path
):
    """Exercise the real article pipeline 120 times with external boundaries mocked."""
    monkeypatch.setattr(article_pipeline.config, "AUTOMATION_ENABLED", True)
    monkeypatch.setattr(article_pipeline.config, "ALLOW_WORDPRESS_DRAFTS", False)
    monkeypatch.setattr(article_pipeline.config, "ALLOW_AUTOPUBLISH", False)
    monkeypatch.setattr(article_pipeline.config, "ALLOW_PRODUCTION_PUBLISHING", False)
    monkeypatch.setattr(article_pipeline.config, "ALLOW_AUTOUPDATE", False)
    monkeypatch.setattr(article_pipeline.config, "ALLOW_OUTREACH", False)

    registrations = []
    research_calls = []
    writer_calls = []
    monkeypatch.setattr(article_pipeline, "find_duplicate_topic", lambda title, remote_topics=None: False)
    from src.wordpress_inventory import WordPressPublicInventory
    monkeypatch.setattr(WordPressPublicInventory, "fetch", lambda self: [])

    def register(title):
        registrations.append(title)
        return {
            "topic_id": f"registered-{len(registrations):03d}",
            "title": title,
            "status": "new",
        }

    monkeypatch.setattr(article_pipeline, "register_topic", register)

    def fake_research(**kwargs):
        research_calls.append(kwargs["topic_id"])
        record = make_research_record(
            title=kwargs["title"],
            research_prompt=kwargs["prompt"],
        )
        record["topic_id"] = kwargs["topic_id"]
        record["pipeline_contract_id"] = build_pipeline_contract(
            kwargs["title"],
            kwargs["prompt"],
            kwargs.get("word_target", 800),
        )["contract_id"]
        return record

    def fake_writer(**kwargs):
        writer_calls.append(kwargs["research_record"]["topic_id"])
        article_text = make_article().replace(
            "# CRM Software Pricing Guide",
            f"# {kwargs['title']}",
            1,
        )
        article_text = article_text.replace(
            "A pricing review begins",
            "A CRM pricing review begins",
            1,
        )
        # Give each synthetic article enough distinct neutral scenario labels
        # to exercise the real prior-article similarity check without adding
        # unsupported product or market claims.
        sequence = len(writer_calls)
        scenario_labels = " ".join(
            f"scenario{sequence:03d}marker{index:02d}"
            for index in range(30)
        )
        article_text += (
            "\\n\\nInternal evaluation reference labels: "
            + scenario_labels
            + "."
        )
        research_record = kwargs["research_record"]
        return {
            "title": kwargs["title"],
            "primary_keyword": kwargs["primary_keyword"],
            "article": article_text,
            "model": "offline-backtest-writer",
            "source_url": research_record["source_url"],
            "source_urls": list(research_record["source_urls"]),
            "word_count": len(article_text.split()),
        }

    # These are the only external/model boundaries in this offline backtest.
    monkeypatch.setattr(article_pipeline, "research_official_source", fake_research)
    monkeypatch.setattr(article_pipeline, "write_article", fake_writer)

    # Preserve the real prior-article corpus. Record its size without
    # changing the input so every run exercises production duplicate detection.
    original_publication_check = article_pipeline.check_article_for_publication
    duplicate_corpus_sizes = []

    def observed_publication_check(**kwargs):
        duplicate_corpus_sizes.append(len(kwargs.get("existing_articles") or []))
        return original_publication_check(**kwargs)

    monkeypatch.setattr(
        article_pipeline, "check_article_for_publication", observed_publication_check
    )

    def alpha_label(number):
        label = ""
        while number:
            number, remainder = divmod(number - 1, 26)
            label = chr(ord("A") + remainder) + label
        return label

    progress_path = tmp_path / "integrated-30-day-progress.json"
    completed = []

    # 30 days × four six-hour opportunities = 120 complete pipeline invocations.
    for day in range(30):
        for slot in range(4):
            sequence = day * 4 + slot + 1
            topic_id = f"crm-pricing-{sequence:03d}"
            title = f"Vendor {alpha_label(sequence)} CRM Pricing Guide"
            result = article_pipeline.create_article(
                topic_id=topic_id,
                title=title,
                research_prompt=f"Research official CRM pricing for scenario {sequence:03d}.",
                source_url="https://example.com/pricing",
                approved_domains=["example.com"],
                primary_keyword="CRM pricing",
                word_target=800,
                progress_path=progress_path,
            )
            assert result["approved_for_review"] is True, result.get("quality", {}).get("gate_report")
            assert result["published"] is False
            assert result["quality"]["passed"] is True
            assert result["quality"]["gate_report"]["disposition"] == "PASS"
            completed.append(topic_id)

    assert len(completed) == 120
    assert len(set(completed)) == 120
    assert research_calls == completed
    assert writer_calls == completed
    assert len(registrations) == 120
    assert duplicate_corpus_sizes == list(range(120))
    assert len(get_topic_progress("crm-pricing-120", progress_path) or {}) >= 1
    assert article_pipeline.config.ALLOW_WORDPRESS_DRAFTS is False
    assert article_pipeline.config.ALLOW_AUTOPUBLISH is False
    assert article_pipeline.config.ALLOW_PRODUCTION_PUBLISHING is False



def test_article_deadline_is_not_classified_as_a_run_wide_failure():
    error = ArticleDeadlineExceeded("One topic exceeded its article time budget.")
    assert article_pipeline._is_run_wide_pipeline_error(error) is False
