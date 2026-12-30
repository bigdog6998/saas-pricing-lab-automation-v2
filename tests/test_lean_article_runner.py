import json

from src.lean_article_runner import run_article_batch


def _result(title):
    return {
        "topic": {"title": title, "primary_keyword": title.lower()},
        "article": f"# {title}\n\nUseful buyer guidance.",
        "source": {"source_url": "https://vendor.example/pricing"},
        "models": {"topic": "gemini-3.5-flash-lite", "article": "gemini-3.5-flash-lite"},
        "quality": {"passed": True},
    }


def test_batch_skips_one_failed_article_and_continues_to_target():
    calls = []

    def generate(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise RuntimeError("temporary source failure")
        return _result(f"Fresh SaaS topic {len(calls)}")

    report = run_article_batch(generate, target_articles=2, max_attempts=4)
    assert report["completed"] is True
    assert report["articles_created"] == 2
    assert report["attempts"] == 3
    assert len(report["failures"]) == 1
    assert report["published"] is False
    assert report["wordpress_written"] is False


def test_batch_rejects_duplicate_topic_and_continues():
    titles = ["Existing CRM Pricing Guide"]
    generated = iter([
        _result("Existing CRM Pricing Guide"),
        _result("New SaaS Pricing Topic"),
    ])
    report = run_article_batch(
        lambda **kwargs: next(generated),
        target_articles=1,
        existing_titles=titles,
        max_attempts=2,
    )
    assert report["completed"] is True
    assert report["attempts"] == 2
    assert "duplicates" in report["failures"][0]["error"]


def test_batch_stops_after_bounded_consecutive_failures():
    calls = []

    def fail(**kwargs):
        calls.append(kwargs)
        raise RuntimeError("unavailable")

    report = run_article_batch(
        fail,
        target_articles=3,
        max_attempts=20,
        max_consecutive_failures=2,
    )
    assert report["completed"] is False
    assert report["attempts"] == 2
    assert report["stop_reason"] == "consecutive_failure_limit"
    assert len(calls) == 2


def test_batch_stops_at_attempt_limit_without_infinite_loop():
    report = run_article_batch(
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("no topic")),
        target_articles=2,
        max_attempts=3,
        max_consecutive_failures=10,
    )
    assert report["attempts"] == 3
    assert report["stop_reason"] == "attempt_limit"
    assert report["completed"] is False


def test_batch_persists_each_success_as_individual_jsonl_record(tmp_path):
    output = tmp_path / "articles" / "batch.jsonl"
    counter = iter([1, 2])
    report = run_article_batch(
        lambda **kwargs: _result(f"Article topic {next(counter)}"),
        target_articles=2,
        output_path=output,
    )
    records = [json.loads(line) for line in output.read_text().splitlines()]
    assert report["articles_created"] == 2
    assert len(records) == 2
    assert all(record["wordpress_written"] is False for record in records)


def test_batch_logs_each_failure_and_persists_attempt_debug(monkeypatch, tmp_path, capsys):
    debug_path = tmp_path / "debug" / "attempts.jsonl"
    monkeypatch.setenv("QUEUE_FREE_DEBUG_PATH", str(debug_path))

    report = run_article_batch(
        lambda **kwargs: (_ for _ in ()).throw(
            ValueError("source URL rejected during topic validation")
        ),
        target_articles=1,
        max_attempts=1,
    )

    output = capsys.readouterr().out
    records = [json.loads(line) for line in debug_path.read_text().splitlines()]
    assert report["failures"][0]["error"] == "source URL rejected during topic validation"
    assert "[ARTICLE ATTEMPT] attempt=1 status=started" in output
    assert "[ARTICLE ATTEMPT] attempt=1 status=failed" in output
    assert records[0]["stage"] == "batch_attempt"
    assert records[0]["error"] == "source URL rejected during topic validation"

 
def test_batch_remembers_topic_when_generation_fails_after_topic_selection():
    calls = []

    def generate(**kwargs):
        calls.append(list(kwargs["existing_titles"]))
        if len(calls) == 1:
            error = RuntimeError("source rejected")
            error.attempted_topic_title = "Zendesk pricing guide"
            raise error
        return _result("Fresh alternative SaaS topic")

    report = run_article_batch(generate, target_articles=1, max_attempts=2)
    assert report["completed"] is True
    assert "Zendesk pricing guide" in calls[1]
