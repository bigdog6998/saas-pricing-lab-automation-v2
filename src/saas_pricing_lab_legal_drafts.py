"""Build the current SaaS Pricing Lab legal-page review packet offline."""

from src.legal_page_planner import build_legal_page_plan
from src.legal_site_profile import SAAS_PRICING_LAB_PROFILE


def build_saas_pricing_lab_legal_drafts():
    """Return seven review drafts, preserving unresolved fact placeholders."""
    return build_legal_page_plan(SAAS_PRICING_LAB_PROFILE)
