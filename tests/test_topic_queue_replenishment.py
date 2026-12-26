import copy

from src.topic_queue_replenishment import replenish_queue


def job(topic_id, title, keyword):
    return {
        "topic_id": topic_id,
        "title": title,
        "research_prompt": "Use official vendor pricing and documentation sources.",
        "source_url": f"https://{topic_id}.example/pricing",
        "approved_domains": [f"{topic_id}.example"],
        "vendor_domains": [f"{topic_id}.example"],
        "primary_keyword": keyword,
        "word_target": 800,
    }


def empty_state():
    return {"version": 1, "topics": {}}, {"version": 1, "topics": {}}


def test_replenishment_adds_only_valid_jobs_to_target():
    topics, progress = empty_state()
    current = [job("alpha-crm", "Alpha CRM Pricing Guide", "Alpha CRM pricing")]
    candidates = [
        job("beta-crm", "Beta CRM Pricing Guide", "Beta CRM pricing"),
        job("gamma-crm", "Gamma CRM Pricing Guide", "Gamma CRM pricing"),
    ]
    result = replenish_queue(current, candidates, topics, progress, target_size=2)
    assert [item["topic_id"] for item in result["jobs"]] == ["alpha-crm", "beta-crm"]
    assert result["added"] == ["beta-crm"]
    assert result["target_reached"] is True


def test_replenishment_holds_topics_with_existing_progress_or_registry():
    topics, progress = empty_state()
    topics["topics"]["saved-topic"] = {"title": "Saved Project Pricing Guide", "status": "completed"}
    progress["topics"]["started-topic"] = {"status": "in_progress"}
    candidates = [
        job("saved-topic", "Saved Project Pricing Guide", "Saved project pricing"),
        job("started-topic", "Started Project Pricing Guide", "Started project pricing"),
    ]
    result = replenish_queue([], candidates, topics, progress, target_size=5)
    assert result["jobs"] == []
    assert {entry["reason"] for entry in result["held"]} == {
        "already_in_topic_registry", "already_queued_or_has_progress"
    }


def test_replenishment_rejects_keyword_duplicates_and_preserves_inputs():
    topics, progress = empty_state()
    current = [job("alpha-crm", "Alpha CRM Pricing Guide", "Alpha CRM pricing")]
    candidates = [job("other-alpha", "Another Alpha Article", "Alpha CRM pricing")]
    before = copy.deepcopy((current, candidates, topics, progress))
    result = replenish_queue(current, candidates, topics, progress, target_size=5)
    assert result["added"] == []
    assert result["held"][0]["reason"] == "duplicate_primary_keyword"
    assert (current, candidates, topics, progress) == before


def test_replenishment_holds_likely_registry_intent_overlap():
    topics, progress = empty_state()
    topics["topics"]["old-topic"] = {
        "title": "Acme Analytics Enterprise Integrations Guide",
        "status": "completed",
    }
    result = replenish_queue(
        [],
        [job("new-topic", "Acme Analytics Enterprise Integrations and Pricing Details", "acme analytics integrations")],
        topics,
        progress,
        target_size=5,
    )
    assert result["added"] == []
    assert result["held"][0]["reason"] == "topic_registry_overlap"


def test_replenishment_never_exceeds_hard_queue_limit():
    topics, progress = empty_state()
    result = replenish_queue(
        [],
        [job(f"vendor-{i}", f"Vendor {i} Pricing Guide", f"Vendor {i} pricing")
         for i in range(MAX_QUEUE)],
        topics,
        progress,
        target_size=MAX_QUEUE,
    )
    assert len(result["jobs"]) == MAX_QUEUE
    assert len(result["added"]) == MAX_QUEUE


def test_replenishment_rejects_invalid_target():
    topics, progress = empty_state()
    for target in (0, 121, True):
        try:
            replenish_queue([], [], topics, progress, target_size=target)
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid target should be rejected")


MAX_QUEUE = 120
