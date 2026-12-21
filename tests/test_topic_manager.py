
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


def test_get_registered_topic_returns_existing_topic(tmp_path):
    path = tmp_path / "topics.json"

    registered = topic_manager.register_topic(
        "Best CRM Software",
        path,
    )

    recovered = topic_manager.get_registered_topic(
        "Best CRM Software",
        path,
    )

    assert recovered == registered


def test_get_registered_topic_uses_normalized_title(tmp_path):
    path = tmp_path / "topics.json"

    topic_manager.register_topic(
        "Best CRM Software!",
        path,
    )

    recovered = topic_manager.get_registered_topic(
        "BEST CRM SOFTWARE",
        path,
    )

    assert recovered is not None
    assert recovered["title"] == "Best CRM Software!"


def test_get_registered_topic_returns_none_when_missing(tmp_path):
    path = tmp_path / "topics.json"

    result = topic_manager.get_registered_topic(
        "Unknown CRM Topic",
        path,
    )

    assert result is None


def test_recovery_does_not_create_another_registration(tmp_path):
    path = tmp_path / "topics.json"

    first = topic_manager.register_topic(
        "Best CRM Software",
        path,
    )

    recovered = topic_manager.get_registered_topic(
        "Best CRM Software",
        path,
    )

    saved = json.loads(path.read_text(encoding="utf-8"))

    assert recovered == first
    assert len(saved["topics"]) == 1


from concurrent.futures import ThreadPoolExecutor
from threading import Barrier


def test_concurrent_registration_cannot_create_duplicate_topics(tmp_path):
    path = tmp_path / "topics.json"
    barrier = Barrier(2)

    def attempt_registration():
        barrier.wait()
        try:
            return topic_manager.register_topic("Concurrent CRM Guide", path)
        except ValueError as error:
            return str(error)

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: attempt_registration(), range(2)))

    successes = [
        result for result in results
        if isinstance(result, dict)
    ]
    failures = [
        result for result in results
        if isinstance(result, str)
    ]

    saved = json.loads(path.read_text(encoding="utf-8"))

    assert len(successes) == 1
    assert len(failures) == 1
    assert "already been registered" in failures[0]
    assert len(saved["topics"]) == 1



def test_topic_overlap_finds_same_vendor_subject_with_different_wording():
    topics = {
        "version": 1,
        "topics": {
            "hubspot-pricing-guide": {
                "title": "HubSpot Pricing: Plans, Costs, and Included Features",
                "status": "completed",
            }
        },
    }

    overlaps = topic_manager.find_topic_overlaps(
        "HubSpot Pricing Plans and Feature Differences",
        topics,
    )

    assert overlaps == ["hubspot-pricing-guide"]


def test_topic_overlap_does_not_flag_different_vendor():
    topics = {
        "version": 1,
        "topics": {
            "hubspot-pricing-guide": {
                "title": "HubSpot Pricing: Plans, Costs, and Included Features",
                "status": "completed",
            }
        },
    }

    overlaps = topic_manager.find_topic_overlaps(
        "Salesforce Sales Cloud Pricing and Feature Differences",
        topics,
    )

    assert overlaps == []


def test_topic_overlap_can_exclude_current_topic_during_recovery():
    topics = {
        "version": 1,
        "topics": {
            "hubspot-pricing-guide": {
                "title": "HubSpot Pricing: Plans, Costs, and Included Features",
                "status": "in_progress",
            }
        },
    }

    overlaps = topic_manager.find_topic_overlaps(
        "HubSpot Pricing Plans and Feature Differences",
        topics,
        exclude_topic_id="hubspot-pricing-guide",
    )

    assert overlaps == []


def test_topic_overlap_ignores_generic_editorial_words():
    topics = {
        "version": 1,
        "topics": {
            "old-guide": {
                "title": "How to Choose the Best Software",
                "status": "completed",
            }
        },
    }

    overlaps = topic_manager.find_topic_overlaps(
        "A Guide to Comparing Software",
        topics,
    )

    assert overlaps == []


def test_topic_overlap_ignores_generic_pricing_template_terms():
    topics = {
        "version": 1,
        "topics": {
            "zoho-crm-pricing": {
                "title": "Zoho CRM Pricing: Free Plan, Paid Tiers, and Feature Limits",
                "status": "new",
            },
            "mailchimp-pricing": {
                "title": "Mailchimp Pricing: Plans, Contact Limits, and Email Costs",
                "status": "new",
            },
        },
    }

    assert topic_manager.find_topic_overlaps(
        "ClickUp Pricing: Free Plan, Paid Tiers, and Limits",
        topics,
    ) == []
    assert topic_manager.find_topic_overlaps(
        "Semrush Pricing: SEO Plans, Usage Limits, and Toolkit Costs",
        topics,
    ) == []



def test_topic_registry_write_fsyncs_file_and_parent_directory(tmp_path, monkeypatch):
    calls = []
    real_fsync = __import__("os").fsync

    def recording_fsync(descriptor):
        calls.append(descriptor)
        return real_fsync(descriptor)

    monkeypatch.setattr("src.topic_manager.os.fsync", recording_fsync)
    topic_manager.register_topic("Durability Check", tmp_path / "topics.json")
    assert len(calls) >= 2


def test_topic_registry_rejects_boolean_schema_version(tmp_path):
    path = tmp_path / "topics.json"
    path.write_text(json.dumps({"version": True, "topics": {}}), encoding="utf-8")
    with pytest.raises(ValueError, match="invalid format"):
        topic_manager.load_topics(path)



def test_topic_registry_rejects_symlinked_file_and_parent_paths(tmp_path):
    actual = tmp_path / "actual"
    actual.mkdir()
    real_file = actual / "topics.json"
    real_file.write_text(json.dumps({"version": 1, "topics": {}}), encoding="utf-8")
    linked_file = tmp_path / "topics-link.json"
    linked_parent = tmp_path / "parent-link"
    try:
        linked_file.symlink_to(real_file)
        linked_parent.symlink_to(actual, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are unavailable on this platform.")

    with pytest.raises(ValueError, match="Topic registry path.*symbolic link"):
        topic_manager.load_topics(linked_file)
    with pytest.raises(ValueError, match="Topic registry path.*symbolic link"):
        topic_manager.load_topics(linked_parent / "topics.json")


def test_topic_registration_rejects_symlinked_parent_before_writing(tmp_path):
    actual = tmp_path / "actual"
    actual.mkdir()
    linked_parent = tmp_path / "parent-link"
    try:
        linked_parent.symlink_to(actual, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlinks are unavailable on this platform.")

    with pytest.raises(ValueError, match="Topic registry path.*symbolic link"):
        topic_manager.register_topic("CRM Pricing", linked_parent / "topics.json")
    assert not (actual / "topics.json").exists()


def test_topic_registration_rejects_symlinked_lock_file(tmp_path):
    actual_lock = tmp_path / "external-lock"
    actual_lock.write_text("do not touch", encoding="utf-8")
    registry = tmp_path / "topics.json"
    linked_lock = tmp_path / "topics.json.lock"
    try:
        linked_lock.symlink_to(actual_lock)
    except (OSError, NotImplementedError):
        pytest.skip("File symlinks are unavailable on this platform.")

    with pytest.raises(ValueError, match="Topic registry lock path.*symbolic link"):
        topic_manager.register_topic("CRM Pricing", registry)
    assert actual_lock.read_text(encoding="utf-8") == "do not touch"
    assert not registry.exists()
