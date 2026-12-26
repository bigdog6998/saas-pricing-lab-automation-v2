import json
from pathlib import Path

from src.approved_sources import (
    KNOWN_VENDOR_PUBLISHER_DOMAINS,
    SOURCE_ROLE_VERSION,
    source_role,
    vendor_brand_terms,
    registrable_domain,
)


def test_intuit_root_recognizes_quickbooks_product_brand():
    assert "intuit.com" in KNOWN_VENDOR_PUBLISHER_DOMAINS
    assert vendor_brand_terms("quickbooks.intuit.com") == frozenset({"intuit", "quickbooks"})


def test_added_saas_vendors_are_classified_as_vendor_primary():
    for domain in (
        "notion.com", "airtable.com",
        "pipedrive.com", "mailchimp.com", "activecampaign.com",
        "zapier.com", "semrush.com", "maxio.com", "klaviyo.com",
        "livechat.com", "1password.com", "okta.com",
    ):
        assert source_role(f"https://www.{domain}/pricing", []) == "vendor_primary"


def test_source_role_version_bumps_when_vendor_catalogue_changes():
    assert SOURCE_ROLE_VERSION == 9


def test_new_discovery_category_domains_are_curated_vendor_publishers():
    for domain in (
        "360learning.com",
        "ada.cx",
        "airbyte.com",
        "apollo.io",
        "auth0.com",
        "bamboohr.com",
        "catalyst.io",
        "census.com",
        "churnzero.com",
        "clari.com",
        "clientsuccess.com",
        "clio.com",
        "contractbook.com",
        "crisp.chat",
        "crowdstrike.com",
        "cursor.com",
        "custify.com",
        "dbt.com",
        "deel.com",
        "descript.com",
        "digitalocean.com",
        "docebo.com",
        "docusign.com",
        "fivetran.com",
        "fly.io",
        "framer.com",
        "front.com",
        "gainsight.com",
        "github.com",
        "gitlab.com",
        "gladly.com",
        "gong.io",
        "gorgias.com",
        "greenhouse.io",
        "helpscout.com",
        "heroku.com",
        "highspot.com",
        "hightouch.com",
        "ironcladapp.com",
        "juro.com",
        "kajabi.com",
        "konghq.com",
        "kustomer.com",
        "lacework.com",
        "lattice.com",
        "lawpay.com",
        "learnupon.com",
        "lever.co",
        "linksquares.com",
        "linode.com",
        "litmos.com",
        "loom.com",
        "matillion.com",
        "mparticle.com",
        "mulesoft.com",
        "outreach.io",
        "pandadoc.com",
        "planhat.com",
        "postman.com",
        "railway.app",
        "render.com",
        "replit.com",
        "rudderstack.com",
        "salesloft.com",
        "seismic.com",
        "sentinelone.com",
        "snyk.io",
        "talentlms.com",
        "teachable.com",
        "thinkific.com",
        "tidio.com",
        "totango.com",
        "vitally.io",
        "webflow.com",
        "wistia.com",
        "wiz.io",
        "workable.com",
        "workato.com",
        "zoominfo.com",
    ):
        assert domain in KNOWN_VENDOR_PUBLISHER_DOMAINS
        assert source_role(f"https://www.{domain}/pricing", []) == "vendor_primary"


def test_multi_product_vendor_aliases_cover_added_search_terms():
    assert vendor_brand_terms("airtable.com") == frozenset({"airtable"})
    assert vendor_brand_terms("notion.com") == frozenset({"notion"})
    assert vendor_brand_terms("github.com") == frozenset({"github", "copilot", "codespaces"})
    assert vendor_brand_terms("adobe.com") == frozenset({"adobe", "creative cloud", "acrobat"})
    assert vendor_brand_terms("google.com") == frozenset({"google", "workspace", "cloud"})
    assert vendor_brand_terms("helpscout.com") == frozenset({"help scout", "helpscout"})
    assert vendor_brand_terms("ironcladapp.com") == frozenset({"ironclad", "ironcladapp"})
    assert vendor_brand_terms("konghq.com") == frozenset({"kong", "konghq"})


def test_all_curated_seed_vendor_roots_are_in_the_official_publisher_registry():
    seed_path = Path(__file__).resolve().parents[1] / "config" / "topic_idea_seeds.json"
    seed_config = json.loads(seed_path.read_text(encoding="utf-8"))
    roots = set()
    for category in seed_config["categories"]:
        for query in category["queries"]:
            if "site:" not in query:
                continue
            target = query.split("site:", 1)[1].split()[0]
            roots.add(registrable_domain(target.split("/", 1)[0]))

    assert roots
    assert roots <= KNOWN_VENDOR_PUBLISHER_DOMAINS
    for root in roots:
        assert source_role(f"https://{root}/pricing", []) == "vendor_primary"


def test_all_active_queue_vendor_roots_are_in_the_official_publisher_registry():
    queue_path = Path(__file__).resolve().parents[1] / "config" / "article_jobs.json"
    jobs = json.loads(queue_path.read_text(encoding="utf-8"))
    roots = {
        registrable_domain(domain)
        for job in jobs
        for domain in job.get("vendor_domains", [])
    }

    assert roots
    assert roots <= KNOWN_VENDOR_PUBLISHER_DOMAINS
    for root in roots:
        assert source_role(f"https://{root}/pricing", []) == "vendor_primary"
