import hashlib
import json

import pytest

from src.progress_store import (
    get_topic_progress,
    load_progress,
    mark_published,
    save_progress,
)


def test_new_progress_starts_empty(tmp_path):
    path = tmp_path / "progress.json"

    result = load_progress(path)

    assert result == {"version": 1, "topics": {}}


def test_saves_and_reloads_completed_steps(tmp_path):
    path = tmp_path / "progress.json"

    save_progress(
        "hubspot-pricing",
        ["find_sources", "verify_prices"],
        path=path,
    )

    result = get_topic_progress("hubspot-pricing", path)

    assert result["completed_steps"] == [
        "find_sources",
        "verify_prices",
    ]
    assert result["status"] == "in_progress"


def test_does_not_duplicate_completed_steps(tmp_path):
    path = tmp_path / "progress.json"

    save_progress(
        "hubspot-pricing",
        ["find_sources", "find_sources"],
        path=path,
    )

    result = get_topic_progress("hubspot-pricing", path)

    assert result["completed_steps"] == ["find_sources"]


def test_records_confirmed_publication(tmp_path):
    path = tmp_path / "progress.json"

    save_progress(
        "hubspot-pricing",
        ["research", "draft", "review"],
        path=path,
    )

    mark_published("hubspot-pricing", 123, path=path)

    result = get_topic_progress("hubspot-pricing", path)

    assert result["status"] == "published"
    assert result["article_id"] == "123"


def test_rejects_invalid_progress_status(tmp_path):
    path = tmp_path / "progress.json"

    with pytest.raises(ValueError):
        save_progress(
            "hubspot-pricing",
            [],
            status="unknown",
            path=path,
        )


def test_rejects_corrupted_progress_file(tmp_path):
    path = tmp_path / "progress.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{broken json", encoding="utf-8")

    with pytest.raises(ValueError, match="could not be read"):
        load_progress(path)


def test_preserves_article_id_when_progress_is_updated(tmp_path):
    path = tmp_path / "progress.json"

    save_progress(
        "hubspot-pricing",
        ["research"],
        path=path,
    )

    mark_published("hubspot-pricing", 123, path=path)

    save_progress(
        "hubspot-pricing",
        ["research", "draft"],
        path=path,
    )

    result = get_topic_progress("hubspot-pricing", path)

    assert result["article_id"] == "123"
    assert result["completed_steps"] == ["research", "draft"]


def test_rejects_invalid_saved_topic_record(tmp_path):
    path = tmp_path / "progress.json"
    path.parent.mkdir(parents=True, exist_ok=True)

    path.write_text(
        json.dumps({
            "version": 1,
            "topics": {
                "hubspot-pricing": {
                    "status": "unknown",
                    "completed_steps": [],
                }
            },
        }),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="invalid topic record"):
        load_progress(path)


@pytest.mark.parametrize(
    "invalid_status",
    [
        [],
        {},
        ["in_progress"],
        {"status": "in_progress"},
        None,
        123,
    ],
)
def test_rejects_non_string_saved_status_values(
    tmp_path,
    invalid_status,
):
    path = tmp_path / "progress.json"

    path.write_text(
        json.dumps({
            "version": 1,
            "topics": {
                "hubspot-pricing": {
                    "status": invalid_status,
                    "completed_steps": [],
                }
            },
        }),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="invalid topic record"):
        load_progress(path)


@pytest.mark.parametrize(
    "invalid_status",
    [
        [],
        {},
        ["in_progress"],
        123,
        None,
    ],
)
def test_rejects_non_string_status_when_saving(
    tmp_path,
    invalid_status,
):
    path = tmp_path / "progress.json"

    with pytest.raises(ValueError, match="Invalid progress status"):
        save_progress(
            "hubspot-pricing",
            [],
            status=invalid_status,
            path=path,
        )


def test_rejects_empty_topic_id(tmp_path):
    path = tmp_path / "progress.json"

    with pytest.raises(ValueError, match="topic ID"):
        save_progress("", ["research"], path=path)


def test_rejects_invalid_article_id(tmp_path):
    path = tmp_path / "progress.json"

    with pytest.raises(ValueError, match="article ID"):
        mark_published("hubspot-pricing", "", path=path)


def test_rejects_boolean_article_id(tmp_path):
    path = tmp_path / "progress.json"

    with pytest.raises(ValueError, match="article ID"):
        mark_published("hubspot-pricing", True, path=path)


def test_resumes_from_previously_saved_steps(tmp_path):
    path = tmp_path / "progress.json"

    save_progress(
        "hubspot-pricing",
        ["find_sources", "verify_prices"],
        path=path,
    )

    resumed = get_topic_progress("hubspot-pricing", path)

    assert resumed["completed_steps"] == [
        "find_sources",
        "verify_prices",
    ]
    assert resumed["status"] == "in_progress"


def test_new_steps_preserve_previous_completed_steps(tmp_path):
    path = tmp_path / "progress.json"

    save_progress(
        "hubspot-pricing",
        ["find_sources", "verify_prices"],
        path=path,
    )

    save_progress(
        "hubspot-pricing",
        ["find_sources", "verify_prices", "write_draft"],
        path=path,
    )

    resumed = get_topic_progress("hubspot-pricing", path)

    assert resumed["completed_steps"] == [
        "find_sources",
        "verify_prices",
        "write_draft",
    ]


def test_saves_and_restores_research_checkpoint(tmp_path):
    path = tmp_path / "progress.json"

    research_data = {
        "source_url": "https://example.com/pricing",
        "research": "Official pricing research.",
    }

    save_progress(
        "hubspot-pricing",
        ["research"],
        checkpoint_data={"research": research_data},
        path=path,
    )

    resumed = get_topic_progress("hubspot-pricing", path)

    assert resumed["checkpoint_data"]["research"] == research_data


def test_saves_and_restores_article_checkpoint(tmp_path):
    path = tmp_path / "progress.json"

    article_data = {
        "title": "CRM Pricing Guide",
        "article": "# CRM Pricing Guide\n\nExample article.",
    }

    save_progress(
        "hubspot-pricing",
        ["research", "draft"],
        checkpoint_data={"article": article_data},
        path=path,
    )

    resumed = get_topic_progress("hubspot-pricing", path)

    assert resumed["checkpoint_data"]["article"] == article_data


def test_new_checkpoint_preserves_previous_checkpoint_data(tmp_path):
    path = tmp_path / "progress.json"

    save_progress(
        "hubspot-pricing",
        ["research"],
        checkpoint_data={
            "research": {"research": "Saved research."}
        },
        path=path,
    )

    save_progress(
        "hubspot-pricing",
        ["draft"],
        checkpoint_data={
            "article": {"article": "Saved draft."}
        },
        path=path,
    )

    resumed = get_topic_progress("hubspot-pricing", path)

    assert resumed["checkpoint_data"]["research"] == {
        "research": "Saved research."
    }
    assert resumed["checkpoint_data"]["article"] == {
        "article": "Saved draft."
    }


def test_rejects_non_dictionary_checkpoint_data(tmp_path):
    path = tmp_path / "progress.json"

    with pytest.raises(ValueError, match="dictionary"):
        save_progress(
            "hubspot-pricing",
            ["research"],
            checkpoint_data=["invalid"],
            path=path,
        )


def test_rejects_checkpoint_data_that_is_too_large(tmp_path):
    path = tmp_path / "progress.json"

    with pytest.raises(ValueError, match="exceeds the allowed size"):
        save_progress(
            "hubspot-pricing",
            ["research"],
            checkpoint_data={"research": "x" * 1_000_001},
            path=path,
        )


def test_rejects_invalid_saved_checkpoint_data(tmp_path):
    path = tmp_path / "progress.json"

    path.parent.mkdir(parents=True, exist_ok=True)

    path.write_text(
        json.dumps({
            "version": 1,
            "topics": {
                "hubspot-pricing": {
                    "status": "in_progress",
                    "completed_steps": ["research"],
                    "checkpoint_data": ["invalid"],
                }
            },
        }),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="invalid checkpoint data"):
        load_progress(path)


def test_invalid_existing_checkpoint_cannot_be_overwritten(
    tmp_path,
):
    path = tmp_path / "progress.json"

    path.parent.mkdir(parents=True, exist_ok=True)

    original_data = {
        "version": 1,
        "topics": {
            "hubspot-pricing": {
                "status": "in_progress",
                "completed_steps": ["research"],
                "checkpoint_data": ["invalid"],
            }
        },
    }

    original_text = json.dumps(original_data)

    path.write_text(original_text, encoding="utf-8")

    with pytest.raises(ValueError, match="quarantined"):
        save_progress(
            "hubspot-pricing",
            ["draft"],
            checkpoint_data={"article": "New draft"},
            path=path,
        )

    recovered = load_progress(path, recover_invalid_topics=True)
    assert recovered["invalid_topics"]["hubspot-pricing"] == original_data["topics"]["hubspot-pricing"]
    assert path.read_text(encoding="utf-8") == original_text


def test_checkpoint_merge_cannot_exceed_size_limit(
    tmp_path,
):
    path = tmp_path / "progress.json"

    save_progress(
        "hubspot-pricing",
        ["research"],
        checkpoint_data={
            "payload": "x" * 600_000,
        },
        path=path,
    )

    original_text = path.read_text(encoding="utf-8")

    with pytest.raises(ValueError, match="exceeds the allowed size"):
        save_progress(
            "hubspot-pricing",
            ["draft"],
            checkpoint_data={
                "extra": "y" * 500_000,
            },
            path=path,
        )

    assert path.read_text(encoding="utf-8") == original_text

    result = get_topic_progress("hubspot-pricing", path)

    assert result["completed_steps"] == ["research"]
    assert "extra" not in result["checkpoint_data"]


def test_replaces_old_checkpoint_without_preserving_removed_data(
    tmp_path,
):
    path = tmp_path / "progress.json"

    save_progress(
        "hubspot-pricing",
        ["research", "draft"],
        checkpoint_data={
            "research": {"research": "Old research."},
            "article": {"article": "Old article."},
            "registration": {"status": "old"},
        },
        path=path,
    )

    save_progress(
        "hubspot-pricing",
        ["research"],
        checkpoint_data={
            "research": {"research": "Updated research."},
        },
        replace_checkpoint=True,
        path=path,
    )

    result = get_topic_progress("hubspot-pricing", path)

    assert result["checkpoint_data"] == {
        "research": {"research": "Updated research."}
    }


def test_checkpoint_replacement_preserves_published_article_record(
    tmp_path,
):
    path = tmp_path / "progress.json"

    save_progress(
        "hubspot-pricing",
        ["research", "draft"],
        checkpoint_data={
            "article": {"article": "Old article."},
        },
        path=path,
    )

    mark_published("hubspot-pricing", 123, path=path)

    save_progress(
        "hubspot-pricing",
        ["research"],
        checkpoint_data={
            "research": {"research": "Updated research."},
        },
        replace_checkpoint=True,
        path=path,
    )

    result = get_topic_progress("hubspot-pricing", path)

    assert result["status"] == "published"
    assert result["article_id"] == "123"
    assert result["checkpoint_data"] == {
        "research": {"research": "Updated research."}
    }


def test_rejects_non_boolean_checkpoint_replacement_setting(
    tmp_path,
):
    path = tmp_path / "progress.json"

    with pytest.raises(
        ValueError,
        match="replace_checkpoint must be true or false",
    ):
        save_progress(
            "hubspot-pricing",
            ["research"],
            replace_checkpoint="yes",
            path=path,
        )


def test_rejects_progress_file_that_exceeds_size_limit(tmp_path):
    path = tmp_path / "progress.json"

    path.write_text(
        " " * (5_000_001),
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError,
        match="progress file exceeds the allowed size",
    ):
        load_progress(path)


def test_rejects_new_progress_that_would_exceed_file_size_limit(
    tmp_path,
):
    path = tmp_path / "progress.json"

    # Each checkpoint is below the individual 1 MB limit.
    # Five topics fit within the 5 MB total file limit.
    for number in range(5):
        save_progress(
            f"topic-{number}",
            ["research"],
            checkpoint_data={
                "payload": "x" * 900_000,
            },
            path=path,
        )

    original_text = path.read_text(encoding="utf-8")

    # A sixth checkpoint would push the complete file over 5 MB.
    with pytest.raises(
        ValueError,
        match="progress file exceeds the allowed size",
    ):
        save_progress(
            "topic-six",
            ["research"],
            checkpoint_data={
                "payload": "y" * 900_000,
            },
            path=path,
        )

    # The failed save must not damage existing progress.
    assert path.read_text(encoding="utf-8") == original_text

    result = load_progress(path)

    assert "topic-six" not in result["topics"]
    assert len(result["topics"]) == 5





def _save_progress_from_worker(args):
    """Worker helper used by the concurrent progress-write regression test."""
    topic_id, path = args
    save_progress(topic_id, ["research"], path=path)


def test_concurrent_progress_writes_preserve_every_topic(tmp_path):
    from concurrent.futures import ProcessPoolExecutor

    path = tmp_path / "progress.json"
    topic_ids = [f"topic-{index}" for index in range(8)]

    with ProcessPoolExecutor(max_workers=8) as executor:
        list(executor.map(
            _save_progress_from_worker,
            [(topic_id, path) for topic_id in topic_ids],
        ))

    saved = load_progress(path)
    assert set(saved["topics"]) == set(topic_ids)
    assert all(
        saved["topics"][topic_id]["completed_steps"] == ["research"]
        for topic_id in topic_ids
    )


def test_republishing_same_topic_with_different_article_id_is_rejected(
    tmp_path,
):
    path = tmp_path / "progress.json"

    save_progress(
        "hubspot-pricing",
        ["research", "draft"],
        path=path,
    )
    mark_published("hubspot-pricing", 123, path=path)

    with pytest.raises(
        ValueError,
        match="already published with a different article ID",
    ):
        mark_published("hubspot-pricing", 456, path=path)

    result = get_topic_progress("hubspot-pricing", path)
    assert result["status"] == "published"
    assert result["article_id"] == "123"


def test_reconfirming_same_published_article_is_idempotent(tmp_path):
    path = tmp_path / "progress.json"

    save_progress(
        "hubspot-pricing",
        ["research", "draft"],
        path=path,
    )
    mark_published("hubspot-pricing", 123, path=path)
    mark_published("hubspot-pricing", "123", path=path)

    result = get_topic_progress("hubspot-pricing", path)
    assert result["status"] == "published"
    assert result["article_id"] == "123"



def test_bulky_article_and_research_are_externalized_and_rehydrated(tmp_path):
    path = tmp_path / "progress.json"
    research = {
        "research": "Verified source summary.",
        "source_content": "Original official source text.",
    }
    article = {
        "title": "CRM Pricing Guide",
        "article": "# CRM Pricing Guide\\n\\nComplete article text.",
    }
    quality = {
        "passed": True,
        "evidence_audit": {"sentences": [{"text": "Verified sentence."}]},
        "fact_check_report": {"findings": [{"verdict": "supported"}]},
    }
    evidence_audit = {"passed": True, "sentences": [{"text": "Verified sentence."}]}
    source_quality_audit = {"status": "pass", "accepted_source_count": 5}
    save_progress(
        "crm-pricing",
        ["research", "draft"],
        checkpoint_data={
            "research": research,
            "article": article,
            "quality": quality,
            "evidence_audit": evidence_audit,
            "source_quality_audit": source_quality_audit,
        },
        path=path,
    )

    raw = json.loads(path.read_text(encoding="utf-8"))
    checkpoint = raw["topics"]["crm-pricing"]["checkpoint_data"]
    assert "research" not in checkpoint
    assert "article" not in checkpoint
    assert "quality" not in checkpoint
    assert "evidence_audit" not in checkpoint
    assert "source_quality_audit" not in checkpoint
    assert checkpoint["content_ref"]["version"] == 1
    assert len(checkpoint["content_ref"]["sha256"]) == 64

    content_paths = list(
        (tmp_path / "content").glob(
            hashlib.sha256(b"crm-pricing").hexdigest() + "-*.json"
        )
    )
    assert len(content_paths) == 1
    content_path = content_paths[0]
    assert content_path.exists()
    assert "Complete article text." not in path.read_text(encoding="utf-8")

    restored = get_topic_progress("crm-pricing", path)
    assert restored["checkpoint_data"]["research"] == research
    assert restored["checkpoint_data"]["article"] == article
    assert restored["checkpoint_data"]["quality"] == quality
    assert restored["checkpoint_data"]["evidence_audit"] == evidence_audit
    assert restored["checkpoint_data"]["source_quality_audit"] == source_quality_audit
    assert "content_ref" not in restored["checkpoint_data"]


def test_metadata_load_does_not_load_bulky_article_content(tmp_path):
    from src.progress_store import load_topic_content

    path = tmp_path / "progress.json"
    save_progress(
        "crm-pricing",
        ["research", "draft"],
        checkpoint_data={
            "research": {"research": "Research text."},
            "article": {"title": "CRM Pricing Guide", "article": "Article text."},
            "quality": {"passed": True, "fact_check_report": {"findings": []}},
            "evidence_audit": {"passed": True, "sentences": []},
        },
        path=path,
    )

    metadata = load_progress(path, include_content=False)
    checkpoint = metadata["topics"]["crm-pricing"]["checkpoint_data"]
    assert "article" not in checkpoint
    assert "research" not in checkpoint
    assert "quality" not in checkpoint
    assert "evidence_audit" not in checkpoint
    assert "content_ref" in checkpoint

    content = load_topic_content(
        "crm-pricing",
        path,
        metadata["topics"]["crm-pricing"],
    )
    assert content["article"]["article"] == "Article text."
    assert "quality" not in content
    assert "evidence_audit" not in content


def test_missing_external_content_fails_closed(tmp_path):
    from src.progress_store import load_topic_content

    path = tmp_path / "progress.json"
    save_progress(
        "crm-pricing",
        ["draft"],
        checkpoint_data={"article": {"article": "Article text."}},
        path=path,
    )
    metadata = load_progress(path, include_content=False)
    content_ref = metadata["topics"]["crm-pricing"]["checkpoint_data"]["content_ref"]
    content_path = next(
        (tmp_path / "content").glob(
            hashlib.sha256(b"crm-pricing").hexdigest() + "-*.json"
        )
    )
    content_path.unlink()

    with pytest.raises(ValueError, match="unavailable"):
        load_topic_content("crm-pricing", path, metadata["topics"]["crm-pricing"])


def test_direct_content_loader_rejects_unsafe_content_reference(tmp_path):
    from src.progress_store import load_topic_content

    malicious_record = {
        "checkpoint_data": {
            "content_ref": {
                "version": 1,
                "sha256": "../../outside",
            }
        }
    }
    with pytest.raises(ValueError, match="content reference is invalid"):
        load_topic_content("crm-pricing", tmp_path / "progress.json", malicious_record)


def test_modified_external_content_fails_integrity_check(tmp_path):
    from src.progress_store import load_topic_content

    path = tmp_path / "progress.json"
    save_progress(
        "crm-pricing",
        ["draft"],
        checkpoint_data={"article": {"article": "Original article."}},
        path=path,
    )
    metadata = load_progress(path, include_content=False)
    content_path = next(
        (tmp_path / "content").glob(
            hashlib.sha256(b"crm-pricing").hexdigest() + "-*.json"
        )
    )
    content_path.write_text('{"version":1,"topic_id":"crm-pricing","article":{"article":"Tampered"}}')

    with pytest.raises(ValueError, match="integrity check"):
        load_topic_content("crm-pricing", path, metadata["topics"]["crm-pricing"])


def test_replacing_checkpoint_gracefully_retires_obsolete_external_content(tmp_path):
    import os
    import time

    path = tmp_path / "progress.json"
    save_progress(
        "crm-pricing",
        ["draft"],
        checkpoint_data={"article": {"article": "Old article."}},
        path=path,
    )
    content_paths = list(
        (tmp_path / "content").glob(
            hashlib.sha256(b"crm-pricing").hexdigest() + "-*.json"
        )
    )
    assert len(content_paths) == 1

    save_progress(
        "crm-pricing",
        ["quality_check"],
        checkpoint_data={"quality": {"passed": True}},
        replace_checkpoint=True,
        path=path,
    )

    # A reader that opened the old progress file can still finish reading
    # its immutable content record during the grace period.
    assert content_paths[0].exists()
    assert get_topic_progress("crm-pricing", path)["checkpoint_data"] == {
        "quality": {"passed": True}
    }

    old_timestamp = time.time() - 2 * 24 * 60 * 60
    os.utime(content_paths[0], (old_timestamp, old_timestamp))
    save_progress(
        "crm-pricing",
        ["cleanup"],
        checkpoint_data={"quality": {"passed": True}},
        path=path,
    )
    assert not content_paths[0].exists()



def test_progress_write_fsyncs_file_and_parent_directory(tmp_path, monkeypatch):
    calls = []
    real_fsync = __import__("os").fsync

    def recording_fsync(descriptor):
        calls.append(descriptor)
        return real_fsync(descriptor)

    monkeypatch.setattr("src.progress_store.os.fsync", recording_fsync)
    save_progress("durability-check", ["research"], path=tmp_path / "progress.json")
    assert len(calls) >= 2


def test_progress_load_rejects_symlinked_file_and_parent_paths(tmp_path):
    actual = tmp_path / "actual"
    actual.mkdir()
    real_file = actual / "progress.json"
    real_file.write_text('{"version":1,"topics":{}}', encoding="utf-8")
    linked_file = tmp_path / "progress-link.json"
    linked_parent = tmp_path / "parent-link"
    try:
        linked_file.symlink_to(real_file)
        linked_parent.symlink_to(actual, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are unavailable on this platform.")

    with pytest.raises(ValueError, match="Progress path.*symbolic link"):
        load_progress(linked_file)
    with pytest.raises(ValueError, match="Progress path.*symbolic link"):
        load_progress(linked_parent / "progress.json")


def test_progress_save_rejects_symlinked_parent_before_writing(tmp_path):
    actual = tmp_path / "actual"
    actual.mkdir()
    linked_parent = tmp_path / "parent-link"
    try:
        linked_parent.symlink_to(actual, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlinks are unavailable on this platform.")

    with pytest.raises(ValueError, match="Progress path.*symbolic link"):
        save_progress("crm-pricing", ["research"], path=linked_parent / "progress.json")
    assert not (actual / "progress.json").exists()


def test_progress_content_storage_rejects_symlinked_content_directory(tmp_path):
    path = tmp_path / "data" / "progress.json"
    path.parent.mkdir()
    external = tmp_path / "external-content"
    external.mkdir()
    linked_content = path.parent / "content"
    try:
        linked_content.symlink_to(external, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlinks are unavailable on this platform.")

    with pytest.raises(ValueError, match="Progress content path.*symbolic link"):
        save_progress(
            "crm-pricing",
            ["draft"],
            checkpoint_data={"article": {"article": "Sensitive article content."}},
            path=path,
        )
    assert list(external.iterdir()) == []
    assert not path.exists()


def test_progress_save_rejects_symlinked_lock_file(tmp_path):
    actual_lock = tmp_path / "external-lock"
    actual_lock.write_text("do not touch", encoding="utf-8")
    path = tmp_path / "progress.json"
    linked_lock = tmp_path / "progress.json.lock"
    try:
        linked_lock.symlink_to(actual_lock)
    except (OSError, NotImplementedError):
        pytest.skip("File symlinks are unavailable on this platform.")

    with pytest.raises(ValueError, match="Progress lock path.*symbolic link"):
        save_progress("crm-pricing", ["research"], path=path)
    assert actual_lock.read_text(encoding="utf-8") == "do not touch"
    assert not path.exists()


def test_progress_rejects_boolean_schema_version(tmp_path):
    path = tmp_path / "progress.json"
    path.write_text(json.dumps({"version": True, "topics": {}}), encoding="utf-8")
    with pytest.raises(ValueError, match="invalid format"):
        load_progress(path)



def test_rejects_checkpoint_update_based_on_stale_snapshot(tmp_path):
    path = tmp_path / "progress.json"
    initial = {"wordpress_draft_uncertain": {"slug": "spl-crm-pricing"}}
    save_progress(
        "crm-pricing", [], status="completed", path=path,
        checkpoint_data=initial,
    )

    # Simulate a second worker updating the checkpoint after the first
    # worker read its snapshot.
    newer = {
        **initial,
        "wordpress_featured_image": {"media_id": 55},
    }
    save_progress(
        "crm-pricing", [], status="completed", path=path,
        checkpoint_data=newer,
    )

    stale_replacement = {"wordpress_draft": {"post_id": 321}}
    with pytest.raises(RuntimeError, match="checkpoint changed"):
        save_progress(
            "crm-pricing", [], status="completed", path=path,
            checkpoint_data=stale_replacement,
            replace_checkpoint=True,
            expected_checkpoint_data=initial,
        )

    assert get_topic_progress("crm-pricing", path)["checkpoint_data"] == newer


def test_checkpoint_compare_and_swap_accepts_current_snapshot(tmp_path):
    path = tmp_path / "progress.json"
    current = {"research": {"summary": "verified"}}
    save_progress(
        "crm-pricing", [], status="completed", path=path,
        checkpoint_data=current,
    )

    replacement = {"quality": {"passed": True}}
    save_progress(
        "crm-pricing", [], status="completed", path=path,
        checkpoint_data=replacement,
        replace_checkpoint=True,
        expected_checkpoint_data=current,
    )

    assert get_topic_progress("crm-pricing", path)["checkpoint_data"] == replacement

def test_recovery_quarantines_one_bad_topic_and_preserves_it_on_next_save(tmp_path):
    path = tmp_path / "progress.json"
    original_bad_record = {"status": "not-a-status", "completed_steps": []}
    path.write_text(json.dumps({
        "version": 1,
        "topics": {
            "good-topic": {"status": "completed", "completed_steps": ["research"]},
            "bad-topic": original_bad_record,
        },
    }), encoding="utf-8")

    with pytest.raises(ValueError, match="invalid topic record"):
        load_progress(path)

    recovered = load_progress(path, recover_invalid_topics=True)
    assert "good-topic" in recovered["topics"]
    assert recovered["invalid_topics"]["bad-topic"] == original_bad_record

    save_progress("next-topic", ["research"], path=path)
    saved = load_progress(path, recover_invalid_topics=True)
    assert saved["topics"]["next-topic"]["completed_steps"] == ["research"]
    assert saved["invalid_topics"]["bad-topic"] == original_bad_record


def test_recovery_does_not_accept_corrupt_global_progress_json(tmp_path):
    path = tmp_path / "progress.json"
    path.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(ValueError, match="could not be read"):
        load_progress(path, recover_invalid_topics=True)


def test_quarantined_topic_cannot_be_overwritten_or_marked_published(tmp_path):
    path = tmp_path / "progress.json"
    path.write_text(json.dumps({
        "version": 1,
        "topics": {"bad-topic": {"status": "invalid", "completed_steps": []}},
    }), encoding="utf-8")

    with pytest.raises(ValueError, match="quarantined"):
        save_progress("bad-topic", ["research"], path=path)
    with pytest.raises(ValueError, match="quarantined"):
        mark_published("bad-topic", 123, path=path)
