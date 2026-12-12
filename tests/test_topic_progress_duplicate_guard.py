import pytest

from src import article_pipeline
from src.progress_store import save_progress


def test_saved_progress_blocks_same_normalized_title_before_research(
    monkeypatch, tmp_path
):
    progress_path = tmp_path / "progress.json"
    save_progress(
        "earlier-crm-attempt",
        ["research", "draft"],
        status="needs_review",
        checkpoint_data={
            "pipeline_inputs": {
                "title": "CRM Software Pricing Guide!",
            },
        },
        path=progress_path,
    )

    monkeypatch.setattr(
        article_pipeline,
        "research_official_source",
        lambda **kwargs: pytest.fail(
            "A previously attempted title must be stopped before research."
        ),
    )

    with pytest.raises(ValueError, match="already attempted"):
        article_pipeline.create_article(
            topic_id="new-crm-topic-id",
            title="CRM software pricing guide",
            research_prompt="Research official CRM pricing.",
            source_url="https://example.com/pricing",
            approved_domains=["example.com"],
            primary_keyword="CRM software",
            progress_path=progress_path,
        )


def test_saved_progress_duplicate_guard_allows_current_topic_to_resume(
    tmp_path,
):
    progress_path = tmp_path / "progress.json"
    save_progress(
        "crm-pricing",
        ["research"],
        status="failed",
        checkpoint_data={
            "pipeline_inputs": {
                "title": "CRM Software Pricing Guide",
            },
        },
        path=progress_path,
    )

    assert article_pipeline.find_duplicate_progress_titles(
        "CRM software pricing guide!",
        "crm-pricing",
        progress_path,
    ) == []


def test_saved_progress_duplicate_guard_checks_saved_article_title_fallback(
    tmp_path,
):
    progress_path = tmp_path / "progress.json"
    save_progress(
        "older-topic",
        ["draft"],
        status="needs_review",
        checkpoint_data={
            "article": {
                "title": "CRM Software Pricing Guide",
            },
        },
        path=progress_path,
    )

    assert article_pipeline.find_duplicate_progress_titles(
        "CRM Software Pricing Guide",
        "different-topic",
        progress_path,
    ) == ["older-topic"]


def test_saved_progress_duplicate_guard_ignores_different_titles(tmp_path):
    progress_path = tmp_path / "progress.json"
    save_progress(
        "accounting-topic",
        ["draft"],
        status="completed",
        checkpoint_data={
            "pipeline_inputs": {
                "title": "Accounting Software Pricing Guide",
            },
        },
        path=progress_path,
    )

    assert article_pipeline.find_duplicate_progress_titles(
        "CRM Software Pricing Guide",
        "crm-topic",
        progress_path,
    ) == []
