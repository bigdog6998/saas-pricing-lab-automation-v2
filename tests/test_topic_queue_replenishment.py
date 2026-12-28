import copy

from src.topic_queue_replenishment import DEFAULT_QUEUE_TARGET, replenish_queue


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


def test_default_queue_target_is_1000_ideas():
    assert DEFAULT_QUEUE_TARGET == 1000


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


def test_replenishment_can_exceed_previous_hard_queue_limit():
    topics, progress = empty_state()
    current = [
        job(f"vendor-{i}", f"Qzx{i} Mnr{i} Pricing Guide", f"Qzx{i} Mnr{i} pricing")
        for i in range(130)
    ]
    candidates = [
        job(f"vendor-{i}", f"Qzx{i} Mnr{i} Pricing Guide", f"Qzx{i} Mnr{i} pricing")
        for i in range(130, 1000)
    ]
    result = replenish_queue(
        current, candidates, topics, progress, target_size=1000
    )
    assert len(result["jobs"]) == 1000
    assert len(result["added"]) == 870
    assert result["target_reached"] is True

def test_replenishment_rejects_invalid_target():
    topics, progress = empty_state()
    for target in (0, True):
        try:
            replenish_queue([], [], topics, progress, target_size=target)
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid target should be rejected")




def test_replenishment_holds_active_queue_same_intent_overlap():
    topics, progress = empty_state()
    current = [
        job(
            "acme-enterprise-analytics",
            "Acme Analytics Enterprise Pricing Guide",
            "Acme Analytics enterprise pricing",
        )
    ]
    candidates = [
        job(
            "acme-enterprise-analytics-integrations",
            "Acme Analytics Enterprise Integrations Pricing Guide",
            "Acme Analytics enterprise integrations pricing",
        )
    ]
    result = replenish_queue(current, candidates, topics, progress, target_size=2)
    assert result["added"] == []
    assert result["held"][0]["reason"] == "active_queue_intent_overlap"
