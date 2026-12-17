"""Topic-adaptive evidence thresholds for research.

Targets encourage broader discovery; minimums are sufficiency floors that vary
by the intent and claim types of the research question. A model's READY/HOLD
recommendation and the independent claim-level audits remain mandatory.
"""
import re


POLICY_VERSION = 7
MAX_RESEARCH_SOURCES = 10

_CUSTOMER_SENTIMENT = re.compile(
    r"\b(?:reviews?|customer sentiment|customer satisfaction|user experience|"
    r"buyer feedback|complaints?|reputation)\b"
)
_COMPARISON = re.compile(
    r"\b(?:compare|comparison|versus|vs|alternatives|competitors|best tools|top tools)\b"
)
_MARKET_RESEARCH = re.compile(
    r"\b(?:market size|market share|forecast|industry trends?|adoption|market growth|"
    r"benchmark|survey|statistics|pricing models?|pricing strategies?|pricing frameworks?|"
    r"pricing approaches?|saas pricing|subscription models?|"
    r"usage[- ]based pricing|value[- ]based pricing|per[- ]seat pricing|"
    r"flat[- ]rate pricing|tiered pricing|freemium pricing)\b"
)
_SECURITY_REGULATORY = re.compile(
    r"\b(?:security|cybersecurity|privacy|compliance|regulation|regulatory|law|"
    r"legal|standard|vulnerabilit|breach|threat model)\b"
)
_FIRST_PARTY_PRODUCT_FACTS = re.compile(
    r"\b(?:pricing|price|plans?|cost|subscription|billing|per seat|per user|usage limits?)\b"
)


def build_research_policy(title: str = "", prompt: str = "") -> dict:
    """Choose evidence floors and discovery targets from the research question.

    Classification order is intentional: customer-experience and broad market
    questions take precedence over vendor comparisons and narrow first-party
    pricing facts, so general pricing-model research cannot fall through to a
    weaker evidence policy merely because it contains the word 'pricing'.
    """
    text = re.sub(r"\s+", " ", f"{title} {prompt}".casefold()).strip()

    if _CUSTOMER_SENTIMENT.search(text):
        topic_class = "customer_sentiment"
        minimum_sources, minimum_domains = 1, 1
        minimum_independent_domains = 1
        target_sources, target_domains = 6, 4
        target_independent_domains = 4
        rationale = "One recognized independent review publisher is the minimum fallback; describe only that platform or sample and never generalize to all customers. Broader discovery remains preferred."
    elif _MARKET_RESEARCH.search(text):
        topic_class = "market_research"
        # One strong, recognized independent source may support a carefully
        # scoped article when broader discovery is unsuccessful. Discovery
        # targets remain higher; claim-level evidence and readiness still apply.
        minimum_sources, minimum_domains = 1, 1
        minimum_independent_domains = 1
        target_sources, target_domains = 6, 4
        target_independent_domains = 4
        rationale = (
            "At least one recognized independent publisher is the minimum "
            "evidence floor; broader discovery is preferred. With only one "
            "publisher, limit conclusions to its documented scope and do not "
            "claim market consensus or independent corroboration."
        )
    elif _COMPARISON.search(text):
        topic_class = "comparison"
        minimum_sources, minimum_domains = 1, 1
        minimum_independent_domains = 1
        target_sources, target_domains = 6, 4
        target_independent_domains = 2
        rationale = "One recognized independent source is the minimum fallback; compare only options and attributes directly covered by that source, and disclose missing corroboration."
    elif _SECURITY_REGULATORY.search(text):
        topic_class = "security_regulatory"
        minimum_sources, minimum_domains = 1, 1
        minimum_independent_domains = 1
        target_sources, target_domains = 5, 3
        target_independent_domains = 2
        rationale = "One recognized authoritative source is the minimum fallback; restrict security or regulatory statements to that source, its jurisdiction, scope and date, and avoid unsupported legal interpretation."
    elif _FIRST_PARTY_PRODUCT_FACTS.search(text):
        topic_class = "first_party_product_facts"
        minimum_sources, minimum_domains = 1, 1
        minimum_independent_domains = 0
        target_sources, target_domains = 5, 3
        target_independent_domains = 1
        rationale = "A current first-party source can establish a narrow vendor fact; broader discovery is still attempted for context."
    else:
        topic_class = "general_research"
        minimum_sources, minimum_domains = 1, 1
        minimum_independent_domains = 1
        target_sources, target_domains = 4, 2
        target_independent_domains = 2
        rationale = "One recognized reputable independent source is the minimum fallback; narrow explanations to what it directly establishes and disclose the lack of corroboration."

    return {
        "version": POLICY_VERSION,
        "topic_class": topic_class,
        "minimum_sources": minimum_sources,
        "minimum_domains": minimum_domains,
        "minimum_independent_domains": minimum_independent_domains,
        "target_sources": target_sources,
        "target_domains": target_domains,
        "target_independent_domains": target_independent_domains,
        "maximum_sources": MAX_RESEARCH_SOURCES,
        "rationale": rationale,
        "decision_rule": (
            "Targets guide discovery; minimums are floors, not proof of sufficiency. "
            "When only one qualifying source or publisher is available, restrict factual "
            "claims to that source's documented scope, disclose the single-source "
            "limitation, and do not imply consensus or corroboration. First-party "
            "vendor facts may use one current vendor-primary source; broader claims "
            "require a recognized independent role. Claim-level "
            "evidence and Research Readiness still decide READY or HOLD."
        ),
    }
