import json

from src.diagnostics import run_diagnostics


def test_diagnostics_report_healthy_empty_state(tmp_path):
    result = run_diagnostics(
        tmp_path / "progress.json",
        tmp_path / "topics.json",
    )

    assert result["healthy"] is True
    assert result["errors"] == []
    assert result["saved_topic_count"] == 0
    assert result["registered_topic_count"] == 0
    assert result["status_counts"]["failed"] == 0


def test_diagnostics_report_failed_stage_without_exposing_checkpoint_content(tmp_path):
    progress_path = tmp_path / "progress.json"
    topics_path = tmp_path / "topics.json"
    progress_path.parent.mkdir(parents=True, exist_ok=True)

    progress_path.write_text(json.dumps({
        "version": 1,
        "topics": {
            "crm-pricing": {
                "status": "failed",
                "completed_steps": ["research"],
                "checkpoint_data": {
                    "failure": {
                        "stage": "draft",
                        "error_type": "TimeoutException",
                        "occurred_at": "2026-12-07T12:00:00+00:00",
                        "attempt_count": 2,
                    },
                    "article": {"article": "PRIVATE ARTICLE TEXT"},
                    "api_key": "DO_NOT_EXPOSE",
                },
            }
        },
    }), encoding="utf-8")
    topics_path.write_text(
        json.dumps({"version": 1, "topics": {}}),
        encoding="utf-8",
    )

    result = run_diagnostics(progress_path, topics_path)

    assert result["healthy"] is True
    assert result["status_counts"]["failed"] == 1
    assert result["failures"] == [{
        "topic_id": "crm-pricing",
        "status": "failed",
        "stage": "draft",
        "error_type": "TimeoutException",
        "occurred_at": "2026-12-07T12:00:00+00:00",
        "attempt_count": 2,
    }]
    assert "PRIVATE ARTICLE TEXT" not in repr(result)
    assert "DO_NOT_EXPOSE" not in repr(result)


def test_diagnostics_fail_safely_for_corrupt_progress_file(tmp_path):
    progress_path = tmp_path / "progress.json"
    topics_path = tmp_path / "topics.json"
    progress_path.write_text("{bad json", encoding="utf-8")
    topics_path.write_text(
        json.dumps({"version": 1, "topics": {}}),
        encoding="utf-8",
    )

    result = run_diagnostics(progress_path, topics_path)

    assert result["healthy"] is False
    assert result["progress_store_available"] is False
    assert result["topic_registry_available"] is True
    assert result["errors"][0]["code"] == "progress_store_unreadable"
    assert "bad json" not in repr(result)


def test_diagnostics_report_both_corrupt_stores(tmp_path):
    progress_path = tmp_path / "progress.json"
    topics_path = tmp_path / "topics.json"
    progress_path.write_text("{bad", encoding="utf-8")
    topics_path.write_text("{bad", encoding="utf-8")

    result = run_diagnostics(progress_path, topics_path)

    assert result["healthy"] is False
    assert {item["code"] for item in result["errors"]} == {
        "progress_store_unreadable",
        "topic_registry_unreadable",
    }



def test_diagnostics_detect_missing_external_article_content(tmp_path):
    import hashlib

    from src.progress_store import save_progress

    progress_path = tmp_path / "progress.json"
    topics_path = tmp_path / "topics.json"
    topics_path.write_text(
        json.dumps({"version": 1, "topics": {}}),
        encoding="utf-8",
    )
    save_progress(
        "crm-pricing",
        ["draft"],
        checkpoint_data={"article": {"article": "Saved article content."}},
        path=progress_path,
    )
    content_path = next(
        (tmp_path / "content").glob(
            hashlib.sha256(b"crm-pricing").hexdigest() + "-*.json"
        )
    )
    content_path.unlink()

    result = run_diagnostics(progress_path, topics_path)
    assert result["healthy"] is True
    assert result["progress_store_available"] is True
    assert result["quarantined_topic_ids"] == ["crm-pricing"]
    assert result["warnings"][0]["code"] == "individual_topic_records_quarantined"

def test_diagnostics_quarantine_one_malformed_topic_without_failing_global_state(tmp_path):
    progress_path = tmp_path / "progress.json"
    topics_path = tmp_path / "topics.json"
    progress_path.write_text(json.dumps({
        "version": 1,
        "topics": {
            "good-topic": {"status": "completed", "completed_steps": ["research"]},
            "bad-topic": {"status": "unknown", "completed_steps": []},
        },
    }), encoding="utf-8")
    topics_path.write_text(json.dumps({"version": 1, "topics": {}}), encoding="utf-8")

    result = run_diagnostics(progress_path, topics_path)
    assert result["healthy"] is True
    assert result["saved_topic_count"] == 1
    assert result["quarantined_topic_ids"] == ["bad-topic"]
    assert result["warnings"][0]["code"] == "individual_topic_records_quarantined"
