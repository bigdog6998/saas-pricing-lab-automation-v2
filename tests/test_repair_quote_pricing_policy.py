from src.quotation_policy import QUOTATION_INTEGRITY_POLICY


def test_shared_repair_policy_requires_exact_quote_and_price_verification():
    policy = QUOTATION_INTEGRITY_POLICY.lower()

    assert "whitespace-only formatting differences" in policy
    assert "pricing-integrity rule" in policy
    assert "exact fetched source text" in policy
    assert "exact amount, currency, plan/product, billing" in policy
    assert "do not round" in policy
    assert "do not transfer a price between plans" in policy
    assert "relevant verified fact from the direct evidence" in policy
    assert "neutral wording that makes no pricing" in policy


def test_repair_policy_requires_readable_safe_fallback_instead_of_invented_facts():
    policy = QUOTATION_INTEGRITY_POLICY.lower()

    assert "readable neutral connective prose" in policy
    assert "adds no factual assertion" in policy
    assert "never invent a quote" in policy
    assert "deterministic quotation and pricing validators are authoritative" in policy
