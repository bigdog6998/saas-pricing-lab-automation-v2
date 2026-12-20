import pytest

from src import initialize_empty_state_backup as baseline
from src.dropbox_backup import BackupError


def test_initialization_requires_explicit_confirmation(monkeypatch):
    monkeypatch.delenv("CONFIRM_EMPTY_HISTORY", raising=False)
    monkeypatch.setattr(
        baseline,
        "upload_verified_snapshot",
        lambda **kwargs: pytest.fail("Dropbox upload must not run without confirmation."),
    )
    with pytest.raises(BackupError, match="confirmation"):
        baseline.main()


def test_creates_valid_empty_state_and_empty_content_directory(tmp_path):
    data = baseline.initialize_empty_state(tmp_path / "data")

    assert (data / "progress.json").read_text(encoding="utf-8") == baseline.EMPTY_STATE
    assert (data / "topics.json").read_text(encoding="utf-8") == baseline.EMPTY_STATE
    assert (data / "content").is_dir()
    assert list((data / "content").iterdir()) == []


def test_retry_accepts_only_the_same_empty_baseline(tmp_path):
    data = baseline.initialize_empty_state(tmp_path / "data")
    assert baseline.initialize_empty_state(data) == data
    assert (data / "progress.json").read_text(encoding="utf-8") == baseline.EMPTY_STATE
    assert (data / "topics.json").read_text(encoding="utf-8") == baseline.EMPTY_STATE


def test_partial_state_is_never_completed_or_overwritten(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    original = '{"version":1,"topics":{"keep":{"status":"completed","completed_steps":[]}}}'
    (data / "progress.json").write_text(original, encoding="utf-8")

    with pytest.raises(BackupError, match="part of the state"):
        baseline.initialize_empty_state(data)

    assert (data / "progress.json").read_text(encoding="utf-8") == original
    assert not (data / "topics.json").exists()


def test_nonempty_topic_history_is_preserved_and_rejected(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "progress.json").write_text(
        '{"version":1,"topics":{"existing":{"status":"completed","completed_steps":[]}}}',
        encoding="utf-8",
    )
    (data / "topics.json").write_text(baseline.EMPTY_STATE, encoding="utf-8")
    with pytest.raises(BackupError, match="history is not empty"):
        baseline.initialize_empty_state(data)
    assert "existing" in (data / "progress.json").read_text(encoding="utf-8")


def test_existing_content_records_are_preserved_and_rejected(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "progress.json").write_text(baseline.EMPTY_STATE, encoding="utf-8")
    (data / "topics.json").write_text(baseline.EMPTY_STATE, encoding="utf-8")
    content = data / "content"
    content.mkdir()
    record = content / "keep.json"
    record.write_text('{"keep":true}', encoding="utf-8")

    with pytest.raises(BackupError, match="Existing content data"):
        baseline.initialize_empty_state(data)
    assert record.read_text(encoding="utf-8") == '{"keep":true}'


def test_unexpected_data_is_not_ignored_or_deleted(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    extra = data / "notes.txt"
    extra.write_text("keep", encoding="utf-8")

    with pytest.raises(BackupError, match="Unexpected project data"):
        baseline.initialize_empty_state(data)
    assert extra.read_text(encoding="utf-8") == "keep"


def test_main_uploads_only_after_baseline_validation(monkeypatch, tmp_path):
    monkeypatch.setenv("CONFIRM_EMPTY_HISTORY", "true")
    monkeypatch.setenv("GITHUB_RUN_ID", "123")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    data = tmp_path / "data"
    calls = []

    class FakeClient:
        def list_backups(self):
            return []

    def fake_upload(**kwargs):
        calls.append(kwargs)
        return {
            "status": "uploaded_and_verified",
            "path": "/snapshots/saas-pricing-lab-baseline123-1.zip",
            "size": 321,
            "file_count": 2,
        }

    monkeypatch.setattr(baseline, "initialize_empty_state", lambda: data)
    monkeypatch.setattr(baseline, "client_from_environment", lambda: FakeClient())
    monkeypatch.setattr(baseline, "upload_verified_snapshot", fake_upload)

    baseline.main()

    assert calls == [{
        "data_dir": data,
        "run_id": "baseline123",
        "run_attempt": "1",
    }]


def test_main_fails_if_dropbox_does_not_confirm_verified_upload(monkeypatch, tmp_path):
    monkeypatch.setenv("CONFIRM_EMPTY_HISTORY", "true")
    data = baseline.initialize_empty_state(tmp_path / "data")
    class FakeClient:
        def list_backups(self):
            return []

    monkeypatch.setattr(baseline, "initialize_empty_state", lambda: data)
    monkeypatch.setattr(baseline, "client_from_environment", lambda: FakeClient())
    monkeypatch.setattr(
        baseline,
        "upload_verified_snapshot",
        lambda **kwargs: {"status": "skipped"},
    )

    with pytest.raises(BackupError, match="not confirmed"):
        baseline.main()


def test_symbolic_link_state_is_rejected_without_modifying_target(tmp_path):
    data = tmp_path / "data"
    outside = tmp_path / "outside.json"
    data.mkdir()
    original = '{"version":1,"topics":{}}'
    outside.write_text(original, encoding="utf-8")
    (data / "progress.json").symlink_to(outside)

    with pytest.raises(BackupError, match="symbolic links"):
        baseline.initialize_empty_state(data)

    assert outside.read_text(encoding="utf-8") == original
    assert not (data / "topics.json").exists()


def test_symbolic_link_data_directory_is_rejected(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    link = tmp_path / "data"
    link.symlink_to(outside, target_is_directory=True)

    with pytest.raises(BackupError, match="data path"):
        baseline.initialize_empty_state(link)

    assert list(outside.iterdir()) == []



def test_main_refuses_empty_baseline_when_canonical_backup_exists(monkeypatch, tmp_path):
    monkeypatch.setenv("CONFIRM_EMPTY_HISTORY", "true")
    data = tmp_path / "data"
    monkeypatch.setattr(baseline, "initialize_empty_state", lambda: data)

    class FakeClient:
        def list_backups(self):
            return [{"name": "saas-pricing-lab-100-1.zip", "path": "/snapshots/saas-pricing-lab-100-1.zip"}]

    monkeypatch.setattr(baseline, "client_from_environment", lambda: FakeClient())
    monkeypatch.setattr(
        baseline,
        "upload_verified_snapshot",
        lambda **kwargs: pytest.fail("No empty baseline may be uploaded after project backups exist."),
    )

    with pytest.raises(BackupError, match="canonical project backup already exists"):
        baseline.main()
