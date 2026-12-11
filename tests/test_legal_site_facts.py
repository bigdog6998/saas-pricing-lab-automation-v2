import json
from pathlib import Path


def test_legal_site_facts_keep_unverified_items_separate():
    path = Path(__file__).parents[1] / "config" / "legal_site_facts.json"
    facts = json.loads(path.read_text(encoding="utf-8"))

    confirmed = facts["confirmed_by_site_owner"]
    unverified = facts["user_reported_not_independently_verified"]

    assert confirmed["site_url"] == "https://saaspricinglab.com"
    assert confirmed["contact_email"] == "contact@saaspricinglab.com"
    assert confirmed["monetization_status"] == "AdSense is not yet approved or active."
    assert "analytics" in unverified
    assert "third_party_embeds" in unverified
    assert facts["must_verify_before_policy_approval"]
    assert facts["publication_rules"]


def test_no_unknown_tracking_service_is_asserted_as_active():
    path = Path(__file__).parents[1] / "config" / "legal_site_facts.json"
    facts = json.loads(path.read_text(encoding="utf-8"))

    unverified = facts["user_reported_not_independently_verified"]
    assert "not aware" in unverified["analytics"].lower()
    assert "not been verified" in unverified["third_party_embeds"].lower()
    assert facts["confirmed_by_site_owner"]["monetization_status"].endswith("active.")
    assert facts["confirmed_by_site_owner"]["monetization_status"].startswith("AdSense is not yet approved")
