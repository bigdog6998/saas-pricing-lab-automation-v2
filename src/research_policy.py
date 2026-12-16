"""Topic-adaptive evidence thresholds for research.

Targets encourage broader discovery; minimums are sufficiency floors that vary
by claim type. The research model still makes the final READY/HOLD decision.
"""
import re


POLICY_VERSION = 1
MAX_RESEARCH_SOURCES = 10


def build_research_policy(title: str = "", prompt: str = "") -> dict:
    """Choose evidence floors and discovery targets from the research question."""
    text = re.sub(r"\\s+", " ", f"{title} {prompt}".casefold()).strip()

    if re.search(r"\\b(reviews?|customer sentiment|customer satisfaction|user experience|buyer feedback|complaints?|reputation)\\b", text):
        topic_class = "customer_sentiment"
        minimum_sources, minimum_domains = 3, 3
        target_sources, target_domains = 6, 4
        rationale = "Customer experience claims require multiple independent publisher domains."
    elif re.search(r"\\b(compare|comparison|versus|\\bvs\\b|alternatives|competitors|best tools|top tools)\\b", text):
        topic_class = "comparison"
        minimum_sources, minimum_domains = 3, 3
        target_sources, target_domains = 6, 4
        rationale = "Comparative conclusions need evidence across the compared options and independent context."
    elif re.search(r"\\b(market size|market share|forecast|industry trends?|adoption|market growth|benchmark|survey|statistics)\\b", text):
        topic_class = "market_research"
        minimum_sources, minimum_domains = 3, 3
        target_sources, target_domains = 6, 4
        rationale = "Market claims need multiple independent sources and transparent data or methods."
    elif re.search(r"\\b(security|cybersecurity|privacy|compliance|regulation|regulatory|law|legal|standard|vulnerabilit|breach|threat model)\\b", text):
        topic_class = "security_regulatory"
        minimum_sources, minimum_domains = 2, 2
        target_sources, target_domains = 5, 3
        rationale = "Security and regulatory claims need authoritative primary material plus independent corroboration where available."
    elif re.search(r"\\b(pricing|price|plans?|cost|subscription|billing|per seat|per user|usage limits?)\\b", text):
        topic_class = "first_party_product_facts"
        minimum_sources, minimum_domains = 1, 1
        target_sources, target_domains = 5, 3
        rationale = "A current first-party source can establish a narrow vendor fact; broader discovery is still attempted for context."
    else:
        topic_class = "general_research"
        minimum_sources, minimum_domains = 2, 2
        target_sources, target_domains = 4, 2
        rationale = "General explanatory claims need more than one relevant source and publisher where available."

    return {
        "version": POLICY_VERSION,
        "topic_class": topic_class,
        "minimum_sources": minimum_sources,
        "minimum_domains": minimum_domains,
        "target_sources": target_sources,
        "target_domains": target_domains,
        "maximum_sources": MAX_RESEARCH_SOURCES,
        "rationale": rationale,
        "decision_rule": "Targets guide discovery; minimums are floors, not proof of sufficiency. Claim-level evidence and Research Readiness decide READY or HOLD.",
    }
