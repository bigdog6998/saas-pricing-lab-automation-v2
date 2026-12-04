import json
import pytest

from src import topic_manager


def test_new_topic_is_registered(tmp_path):
    path = tmp_path / "topics.json"

    result = topic_manager.register_topic(
        "Best CRM Software for Small Businesses",
        path,
    )

    assert result["topic_id"] == (
        "best-crm-software-for-small-businesses"
    )
    assert result["status"] == "new"

    saved = json.loads(path.read_text(encoding="utf-8"))
    assert result["topic_id"] in saved["topics"]


def test_duplicate_topic_is_rejected(tmp_path):
    path = tmp_path / "topics.json"

    topic_manager.register_topic("Best CRM Software", path)

    with pytest.raises(ValueError, match="already been registered"):
        topic_manager.register_topic("best crm software", path)


def test_punctuation_does_not_bypass_duplicate_check(tmp_path):
    path = tmp_path / "topics.json"

    topic_manager.register_topic("Best CRM Software!", path)

    with pytest.raises(ValueError, match="already been registered"):
        topic_manager.register_topic("Best CRM Software", path)


def test_duplicate_check_uses_normalized_saved_titles():
    topics = {
        "version": 1,
        "topics": {
            "old-topic-id": {
                "title": "How to Choose a CRM Platform",
                "status": "published",
            }
        },
    }

    assert topic_manager.find_duplicate_topic(
        "HOW TO CHOOSE A CRM PLATFORM!",
        topics,
    )


def test_empty_topic_title_is_rejected(tmp_path):
    path = tmp_path / "topics.json"

    with pytest.raises(ValueError):
        topic_manager.register_topic("   ", path)
