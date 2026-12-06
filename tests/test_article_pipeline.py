def test_changed_title_does_not_reuse_old_article_checkpoint(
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
                "approved_domains": ["example.com"],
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
        lambda title: False,
    )

    monkeypatch.setattr(
        article_pipeline,
        "research_official_source",
        lambda **kwargs: calls.update(
            research=calls["research"] + 1
        ) or research_record,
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

    assert calls["research"] == 0
    assert calls["writing"] == 1
    assert result["title"] == "Updated CRM Pricing Guide"


