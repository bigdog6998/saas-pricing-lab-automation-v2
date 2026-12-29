"""Topic-adaptive evidence thresholds for research.

Targets encourage broader discovery; minimums are sufficiency floors that vary
by the intent and claim types of the research question. A model's READY/HOLD
recommendation and the independent claim-level audits remain mandatory.
"""
import re


POLICY_VERSION = 10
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
        minimum_independent_domains = 0
        target_sources, target_domains = 6, 4
        target_independent_domains = 4
        rationale = "At least one verified, high-quality page is required, from a source appropriate to the specific claims; describe only the platforms or samples actually represented and never generalize beyond them. Broader discovery remains preferred."
    elif _MARKET_RESEARCH.search(text):
        topic_class = "market_research"
        # Require at least one verified article URL while keeping higher
        # discovery targets; claim-level evidence and readiness still apply.
        minimum_sources, minimum_domains = 1, 1
        minimum_independent_domains = 0
        target_sources, target_domains = 6, 4
        target_independent_domains = 4
        rationale = (
            "At least one verified, high-quality page from a publisher appropriate "
            "to the narrowed claims is required; broader independent discovery is preferred. "
            "Do not claim market consensus beyond the publishers represented."
        )
    elif _COMPARISON.search(text):
        topic_class = "comparison"
        minimum_sources, minimum_domains = 1, 1
        minimum_independent_domains = 0
        target_sources, target_domains = 6, 4
        target_independent_domains = 2
        rationale = "At least one verified, high-quality page is required; compare only options and attributes directly covered by those sources, and disclose any remaining lack of corroboration."
    elif _SECURITY_REGULATORY.search(text):
        topic_class = "security_regulatory"
        minimum_sources, minimum_domains = 1, 1
        minimum_independent_domains = 0
        target_sources, target_domains = 5, 3
        target_independent_domains = 2
        rationale = "At least one verified, high-quality page is required, from an authoritative source appropriate to the specific claims; restrict security or regulatory statements to the sources' jurisdiction, scope and date, and avoid unsupported legal interpretation."
    elif _FIRST_PARTY_PRODUCT_FACTS.search(text):
        topic_class = "first_party_product_facts"
        minimum_sources, minimum_domains = 1, 1
        minimum_independent_domains = 0
        target_sources, target_domains = 5, 3
        target_independent_domains = 1
        rationale = "At least one current first-party page is required for vendor-specific facts; broader discovery is still attempted for context."
    else:
        topic_class = "general_research"
        minimum_sources, minimum_domains = 1, 1
        minimum_independent_domains = 0
        target_sources, target_domains = 4, 2
        target_independent_domains = 2
        rationale = "At least one verified article URL from a reputable source appropriate to the specific claims is required; narrow explanations to what those sources directly establish."

    return {
        "version": POLICY_VERSION,
        "topic_class": topic_class,
        "minimum_sources": minimum_sources,
        "recommended_sources": 3,
        "minimum_domains": minimum_domains,
        "minimum_independent_domains": minimum_independent_domains,
        "target_sources": target_sources,
        "target_domains": target_domains,
        "target_independent_domains": target_independent_domains,
        "maximum_sources": MAX_RESEARCH_SOURCES,
        "rationale": rationale,
        "decision_rule": (
            "One successfully fetched, URL-validated, high-quality source is acceptable as the minimum; three sources are recommended for stronger coverage and corroboration. Three is recommended, not mandatory. "
            "At least one successfully fetched, URL-validated, high-quality page is "
            "the minimum evidence floor before drafting. Discovery targets remain "
            "higher goals, not gates. One source can support only the claims it directly "
            "establishes; broader claims must be narrowed or independently corroborated. Additional sources do not replace source-quality or claim-level verification. "
            "Never count failed fetches or duplicate URLs. Claim-level "
            "evidence and Research Readiness still decide READY or HOLD."
        ),
    }
