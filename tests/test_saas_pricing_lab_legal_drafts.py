from src.saas_pricing_lab_legal_drafts import build_saas_pricing_lab_legal_drafts


def test_site_specific_entrypoint_builds_seven_nonpublishable_pages():
    result = build_saas_pricing_lab_legal_drafts()
    assert len(result["pages"]) == 7
    assert result["wordpress_requests"] == 0
    assert result["wordpress_writes"] == 0
    assert result["published"] is False
    assert all(page["publishable"] is False for page in result["pages"])
