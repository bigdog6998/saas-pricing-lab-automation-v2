import json
from pathlib import Path

import pytest

from src.research_cache_artifact import restore_cache_artifact


def _write_cache(path: Path, topic_id: str):
    path.write_text(
        json.dumps({"topic_id": topic_id, "research": "verified"}),
        encoding="utf-8",
    )


def test_restore_copies_only_safe_matching_cache_files(tmp_path):
    artifact = tmp_path / "artifact"
    target = tmp_path / "data" / "research"
    artifact.mkdir()
    _write_cache(artifact / "pricing-guide.json", "pricing-guide")
    _write_cache(artifact / "wrong-topic.json", "different-topic")
    (artifact / "unsafe name.json").write_text("{}", encoding="utf-8")
    (artifact / "bad.json").write_text('{"topic_id": NaN}', encoding="utf-8")

    restored = restore_cache_artifact(artifact, target)

    assert restored == 1
    assert json.loads((target / "pricing-guide.json").read_text())["topic_id"] == "pricing-guide"
    assert not (target / "wrong-topic.json").exists()
    assert not (target / "bad.json").exists()


def test_restore_skips_oversized_cache_file(tmp_path):
    artifact = tmp_path / "artifact"
    target = tmp_path / "research"
    artifact.mkdir()
    (artifact / "large.json").write_bytes(
        b'{"topic_id":"large","payload":"' + b"x" * 1_000_001 + b'"}'
    )

    with pytest.raises(ValueError, match="No structurally safe"):
        restore_cache_artifact(artifact, target)

    assert not target.exists()


def test_restore_skips_symlinked_artifact_entries(tmp_path):
    artifact = tmp_path / "artifact"
    target = tmp_path / "research"
    artifact.mkdir()
    outside = tmp_path / "outside.json"
    _write_cache(outside, "linked")
    try:
        (artifact / "linked.json").symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are unavailable on this platform.")

    with pytest.raises(ValueError, match="No structurally safe"):
        restore_cache_artifact(artifact, target)


def test_restore_preflights_destination_symlinks_before_copying(tmp_path):
    artifact = tmp_path / "artifact"
    target = tmp_path / "research"
    artifact.mkdir()
    _write_cache(artifact / "first.json", "first")
    _write_cache(artifact / "second.json", "second")
    target.mkdir()
    outside = tmp_path / "outside.json"
    _write_cache(outside, "outside")
    try:
        (target / "second.json").symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are unavailable on this platform.")

    with pytest.raises(ValueError, match="symlinked"):
        restore_cache_artifact(artifact, target)

    assert not (target / "first.json").exists()
    assert json.loads(outside.read_text())["topic_id"] == "outside"


def test_restore_rejects_symlinked_destination_directory(tmp_path):
    artifact = tmp_path / "artifact"
    real_target = tmp_path / "real-research"
    linked_target = tmp_path / "linked-research"
    artifact.mkdir()
    real_target.mkdir()
    _write_cache(artifact / "pricing.json", "pricing")
    try:
        linked_target.symlink_to(real_target, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are unavailable on this platform.")

    with pytest.raises(ValueError, match="destination"):
        restore_cache_artifact(artifact, linked_target)

    assert not list(real_target.iterdir())


def test_restore_replaces_existing_cache_atomically(tmp_path):
    artifact = tmp_path / "artifact"
    target = tmp_path / "research"
    artifact.mkdir()
    target.mkdir()
    _write_cache(artifact / "pricing.json", "pricing")
    (target / "pricing.json").write_text('{"topic_id":"old"}', encoding="utf-8")

    assert restore_cache_artifact(artifact, target) == 1
    assert json.loads((target / "pricing.json").read_text())["topic_id"] == "pricing"
    assert not list(target.glob("*.restore-tmp"))
