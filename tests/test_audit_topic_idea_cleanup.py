from scripts.audit_topic_idea_cleanup import audit_catalog


def test_cleanup_preflight_is_read_only_and_never_authorizes_deletion(tmp_path):
    path = tmp_path / "topic_ideas.json"
    path.write_text(
        '{"version":1,"ideas":['
        '{"idea_id":"bad-topic","title":"Account setup guide","primary_keyword":"account setup","category":"billing","discovered_at":"2026-12-28","status":"needs_sources","candidate_source_urls":[],"official_source_urls":[],"status_reason":""},'
        '{"idea_id":"no-source","title":"Acme pricing plans","primary_keyword":"acme pricing plans","category":"pricing","discovered_at":"2026-12-28","status":"needs_sources","candidate_source_urls":[],"official_source_urls":[],"status_reason":""}'
        ']}',
        encoding="utf-8",
    )
    before = path.read_bytes()
    report = audit_catalog(path)
    assert report["catalogue_size"] == 2
    assert report["url_fetches"] == 0
    assert report["catalogue_writes"] == 0
    assert report["deletions"] == 0
    assert all(item["deletion_authorized"] is False for item in report["records"])
    assert path.read_bytes() == before
    # Both records have no URLs, so both need source discovery. The
    # non-pricing keyword is an additional review reason, not a deletion.
    assert report["classification_counts"]["needs_source_discovery"] == 2
    bad_topic = next(item for item in report["records"] if item["idea_id"] == "bad-topic")
    assert "primary_keyword_does_not_meet_pricing_intent_policy" in bad_topic["reasons"]
