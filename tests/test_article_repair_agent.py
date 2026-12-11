import pytest

from src.article_repair_agent import _source_records


def test_repair_agent_requires_validated_official_source_evidence():
    with pytest.raises(ValueError):
        _source_records({"sources": []})


def test_repair_agent_uses_only_supplied_official_source_records():
    records = _source_records({
        "sources": [{
            "source_url": "https://vendor.example/pricing",
            "checked_at": "2026-12-10T00:00:00Z",
            "content": "The Basic plan costs $10 monthly.",
        }]
    })
    assert len(records) == 1
    assert records[0]["source_url"] == "https://vendor.example/pricing"
    assert "costs $10" in records[0]["content"]


def test_repair_agent_rejects_non_https_source():
    with pytest.raises(ValueError):
        _source_records({
            "sources": [{
                "source_url": "http://vendor.example/pricing",
                "checked_at": "2026-12-10T00:00:00Z",
                "content": "Pricing details.",
            }]
        })
