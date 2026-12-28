import json

import pytest

from src import topic_idea_catalog as catalog


def idea(**overrides):
    value = {
        "idea_id": "crm-seat-pricing",
        "title": "How CRM Seat Pricing Works",
        "primary_keyword": "CRM seat pricing",
        "category": "crm-sales",
        "discovered_at": "2026-12-25",
        "status": "proposed",
        "candidate_source_urls": ["https://vendor.example/pricing"],
        "official_source_urls": [],
        "status_reason": "",
    }
    value.update(overrides)
    return value


def test_empty_catalogue_loads_and_round_trips(tmp_path):
    path = tmp_path / "data" / "topic_ideas.json"
    empty = catalog.load_catalog(path)
    assert empty == {"version": 1, "ideas": []}
    saved, added = catalog.merge_ideas(empty, [idea()])
    assert added == ["crm-seat-pricing"]
    catalog.save_catalog(saved, path)
    assert catalog.load_catalog(path) == saved


def test_merge_is_append_only_and_preserves_existing_status():
    existing = {"version": 1, "ideas": [idea(status="completed")]}
    merged, added = catalog.merge_ideas(existing, [
        idea(status="proposed"),
        idea(idea_id="crm-seat-pricing-2", title="A Different Topic",
             primary_keyword="different crm topic",
             candidate_source_urls=["https://other.example/pricing"]),
    ])
    assert added == ["crm-seat-pricing-2"]
    assert merged["ideas"][0]["status"] == "completed"


def test_merge_rejects_title_keyword_and_url_duplicates():
    existing = {"version": 1, "ideas": [idea()]}
    incoming = [
        idea(idea_id="same-title", title="How CRM Seat Pricing Works",
             primary_keyword="another query", candidate_source_urls=[]),
        idea(idea_id="same-keyword", title="Different Title",
             primary_keyword="CRM seat pricing", candidate_source_urls=[]),
        idea(idea_id="same-url", title="Third Title",
             primary_keyword="third query",
             candidate_source_urls=["https://www.vendor.example/pricing#plans"]),
    ]
    merged, added = catalog.merge_ideas(existing, incoming)
    assert added == []
    assert len(merged["ideas"]) == 1


@pytest.mark.parametrize("bad_url", [
    "http://vendor.example/pricing",
    "https://user:pass@vendor.example/pricing",
    "https://localhost/pricing",
])
def test_unsafe_candidate_urls_are_rejected(bad_url):
    with pytest.raises(ValueError, match="unsafe URL"):
        catalog.validate_idea(idea(candidate_source_urls=[bad_url]))


def test_duplicate_ids_in_catalogue_are_rejected():
    with pytest.raises(ValueError, match="duplicate IDs"):
        catalog.validate_catalog({"version": 1, "ideas": [idea(), idea()]})


def test_unknown_status_is_rejected():
    with pytest.raises(ValueError, match="status is invalid"):
        catalog.validate_idea(idea(status="publish_now"))


def test_catalogue_file_size_is_bounded(tmp_path):
    path = tmp_path / "topic_ideas.json"
    path.write_text(" " * (catalog.MAX_CATALOG_BYTES + 1), encoding="utf-8")
    with pytest.raises(ValueError, match="file-size limit"):
        catalog.load_catalog(path)


def test_idea_catalogue_does_not_accept_article_job_fields_as_permission():
    with pytest.raises(ValueError, match="unsupported fields"):
        catalog.validate_idea(idea(source_url="https://vendor.example/pricing"))


def test_catalogue_round_trips_above_previous_one_megabyte_limit(tmp_path):
    ideas = [
        idea(
            idea_id=f"large-catalogue-topic-{index}",
            title=f"Large catalogue pricing topic {index}",
            primary_keyword=f"large catalogue keyword {index}",
            candidate_source_urls=[f"https://vendor-{index}.example/pricing"],
            status_reason="x" * 400,
        )
        for index in range(1_600)
    ]
    value = {"version": 1, "ideas": ideas}
    path = tmp_path / "topic_ideas.json"

    catalog.save_catalog(value, path)

    assert path.stat().st_size > 1_000_000
    assert catalog.load_catalog(path) == catalog.validate_catalog(value)
