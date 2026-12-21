from src import gemini_evidence_diagnostic as diagnostic


def test_diagnostic_uses_one_synthetic_sentence_and_source(monkeypatch, capsys):
    captured = {}

    def fake_audit(article, research_record):
        captured["article"] = article
        captured["research_record"] = research_record
        return {
            "passed": True,
            "sentence_count": 1,
            "reviewed_count": 1,
            "supported_count": 1,
            "coverage_missing_count": 0,
            "coverage_unexpected_count": 0,
            "coverage_duplicate_count": 0,
            "model": "test-model",
            "errors": [],
        }

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(diagnostic, "audit_article_claims", fake_audit)

    diagnostic.main()

    assert captured["article"] == diagnostic.TEST_ARTICLE
    assert len(captured["research_record"]["sources"]) == 1
    assert len(captured["research_record"]["claim_evidence_map"]) == 1
    assert "## Claim-Level Evidence Map" in captured["research_record"]["research"]
    assert diagnostic.TEST_ARTICLE in captured["research_record"]["research"]
    assert "Evidence status: DIRECT" in captured["research_record"]["research"]
    output = capsys.readouterr().out
    assert "GEMINI EVIDENCE DIAGNOSTIC PASSED." in output
    assert "No article was generated, saved, or published." in output


def test_diagnostic_fails_closed_when_audit_does_not_pass(monkeypatch):
    def fake_audit(article, research_record):
        return {
            "passed": False,
            "sentence_count": 1,
            "reviewed_count": 0,
            "supported_count": 0,
            "coverage_missing_count": 1,
            "coverage_unexpected_count": 0,
            "coverage_duplicate_count": 0,
            "errors": ["diagnostic rejection"],
        }

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(diagnostic, "audit_article_claims", fake_audit)

    import pytest
    with pytest.raises(RuntimeError, match="Gemini diagnostic failed closed"):
        diagnostic.main()
