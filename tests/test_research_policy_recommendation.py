from src.research_policy import build_research_policy


def test_three_sources_are_recommended_but_not_a_minimum_for_each_research_class():
    prompts = [
        "Customer reviews and satisfaction for CRM software",
        "Compare CRM products and alternatives",
        "Security and regulatory compliance requirements",
        "SaaS pricing models across the market",
        "Current Acme CRM pricing and plans",
        "How do relational databases work?",
    ]

    for prompt in prompts:
        policy = build_research_policy(prompt=prompt)
        assert policy["minimum_sources"] == 1
        assert policy["recommended_sources"] == 3
        assert "three sources are recommended" in policy["decision_rule"].casefold()
        assert "not mandatory" in policy["decision_rule"].casefold()


def test_one_source_policy_preserves_claim_level_limits_and_readiness_gate():
    policy = build_research_policy(prompt="How do relational databases work?")
    rule = policy["decision_rule"].casefold()

    assert "one source can support only the claims it directly establishes" in rule
    assert "broader claims must be narrowed or independently corroborated" in rule
    assert "never count failed fetches or duplicate urls" in rule
    assert "claim-level evidence and research readiness still decide ready or hold" in rule
