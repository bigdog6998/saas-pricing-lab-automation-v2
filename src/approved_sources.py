"""Publisher-role catalogue for SaaS and software buyer research.

This registry classifies known publishers; it is not a discovery or fetch
allowlist. Any public HTTPS page can be considered after network and URL safety
checks. A publisher role is only a heuristic: page relevance, recency,
authorship, methodology, evidence and claim authority must still be assessed.
"""
from urllib.parse import urlparse

from .official_sources import normalize_hostname, normalize_approved_domains

SOURCE_ROLE_OVERRIDES = {
    "wiley.com": "academic_research",
    "sciencedirect.com": "academic_research",
    "empact.partners": "industry_research",
    "sbigrowth.com": "industry_research",
    "paddle.com": "vendor_primary",
}

INDEPENDENT_SOURCE_ROLES = frozenset({
    "government", "standards", "academic_research", "analyst_research",
    "industry_research", "institutional", "industry_reporting",
    "independent_review",
})

KNOWN_VENDOR_PUBLISHER_DOMAINS = frozenset({
    "stripe.com", "hubspot.com", "salesforce.com", "zendesk.com",
    "intercom.com", "freshworks.com", "zoho.com", "monday.com",
    "asana.com", "notion.so", "notion.com", "airtable.com", "atlassian.com", "microsoft.com",
    "google.com", "amazon.com", "twilio.com", "chargebee.com",
    "recurly.com", "zuora.com", "paddle.com", "profitwell.com",
    "baremetrics.com", "metronome.com", "orb.dev", "togai.com",
    "mixpanel.com", "amplitude.com", "segment.com", "datadog.com",
    "newrelic.com", "snowflake.com", "databricks.com", "servicenow.com",
    "workday.com", "adobe.com", "figma.com", "canva.com", "slack.com",
    "linear.app", "clickup.com", "mural.co", "openai.com",
    "anthropic.com", "perplexity.ai", "cohere.com", "vercel.com",
    "cloudflare.com", "netlify.com", "shopify.com", "bigcommerce.com",
    "intuit.com", "xero.com", "gusto.com", "rippling.com",
    "pipedrive.com", "mailchimp.com", "activecampaign.com", "zapier.com",
    "semrush.com", "maxio.com", "klaviyo.com", "livechat.com",
    "1password.com", "okta.com", "datadoghq.com", "mongodb.com",
    "clickhouse.com", "posthog.com", "clerk.com", "sentry.io", "grafana.com",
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
})

VENDOR_DOMAIN_BRAND_ALIASES = {
    "openai.com": frozenset({"openai", "chatgpt"}),
    "newrelic.com": frozenset({"new relic", "newrelic"}),
    "airtable.com": frozenset({"airtable"}),
    "notion.com": frozenset({"notion"}),
    "intuit.com": frozenset({"intuit", "quickbooks"}),
    "freshworks.com": frozenset({"freshworks", "freshdesk", "freshservice"}),
    "atlassian.com": frozenset({"atlassian", "jira", "confluence", "bitbucket"}),
    "microsoft.com": frozenset({"microsoft", "entra", "azure"}),
    "github.com": frozenset({"github", "copilot", "codespaces"}),
    "adobe.com": frozenset({"adobe", "creative cloud", "acrobat"}),
    "google.com": frozenset({"google", "workspace", "cloud"}),
    "helpscout.com": frozenset({"help scout", "helpscout"}),
    "ironcladapp.com": frozenset({"ironclad", "ironcladapp"}),
    "konghq.com": frozenset({"kong", "konghq"}),
    "amazon.com": frozenset({"amazon", "aws"}),
    "datadoghq.com": frozenset({"datadog"}),
    "mongodb.com": frozenset({"mongodb"}),
    "clickhouse.com": frozenset({"clickhouse"}),
    "posthog.com": frozenset({"posthog"}),
    "clerk.com": frozenset({"clerk"}),
    "sentry.io": frozenset({"sentry"}),
    "grafana.com": frozenset({"grafana"}),
}


APPROVED_INDEPENDENT_SOURCE_DOMAINS = {
    "g2.com": "independent_review",
    "capterra.com": "independent_review",
    "trustradius.com": "independent_review",
    "producthunt.com": "community_directory",
    "techcrunch.com": "industry_reporting",
    "techradar.com": "industry_reporting",
    "zdnet.com": "industry_reporting",
    "infoworld.com": "industry_reporting",
    "cio.com": "industry_reporting",
    "computerworld.com": "industry_reporting",
    "arstechnica.com": "industry_reporting",
    "wired.com": "industry_reporting",
    "theverge.com": "industry_reporting",
    "cnet.com": "industry_reporting",
    "venturebeat.com": "industry_reporting",
    "siliconangle.com": "industry_reporting",
    "theregister.com": "industry_reporting",
    "darkreading.com": "industry_reporting",
    "securityweek.com": "industry_reporting",
    "helpnetsecurity.com": "industry_reporting",
    "krebsonsecurity.com": "industry_reporting",
    "bleepingcomputer.com": "industry_reporting",
    "datacenterknowledge.com": "industry_reporting",
    "thenewstack.io": "industry_reporting",
    "informationweek.com": "industry_reporting",
    "devclass.com": "industry_reporting",
    "cmswire.com": "industry_reporting",
    "martech.org": "industry_reporting",
    "searchengineland.com": "industry_reporting",
    "tomshardware.com": "industry_reporting",
    "infosecurity-magazine.com": "industry_reporting",
    "techrepublic.com": "industry_reporting",
    "nist.gov": "standards",
    "iso.org": "standards",
    "ieee.org": "standards",
    "ietf.org": "standards",
    "w3.org": "standards",
    "oasis-open.org": "standards",
    "owasp.org": "standards",
    "ansi.org": "standards",
    "itu.int": "standards",
    "3gpp.org": "standards",
    "pcisecuritystandards.org": "standards",
    "cisa.gov": "government",
    "ftc.gov": "government",
    "sec.gov": "government",
    "gov.uk": "government",
    "ncsc.gov.uk": "government",
    "ico.org.uk": "government",
    "fcc.gov": "government",
    "uspto.gov": "government",
    "gao.gov": "government",
    "census.gov": "government",
    "bls.gov": "government",
    "fedramp.gov": "government",
    "oecd.org": "institutional",
    "europa.eu": "institutional",
    "first.org": "institutional",
    "cve.org": "institutional",
    "mitre.org": "institutional",
    "cisecurity.org": "institutional",
    "cloudsecurityalliance.org": "institutional",
    "isaca.org": "institutional",
    "isc2.org": "institutional",
    "sans.org": "institutional",
    "linuxfoundation.org": "institutional",
    "cncf.io": "institutional",
    "openssf.org": "institutional",
    "comptia.org": "institutional",
    "siia.net": "institutional",
    "bsa.org": "institutional",
    "itic.org": "institutional",
    "gartner.com": "analyst_research",
    "forrester.com": "analyst_research",
    "idc.com": "analyst_research",
    "mckinsey.com": "analyst_research",
    "bcg.com": "analyst_research",
    "bain.com": "analyst_research",
    "deloitte.com": "analyst_research",
    "pwc.com": "analyst_research",
    "ey.com": "analyst_research",
    "kpmg.com": "analyst_research",
    "accenture.com": "analyst_research",
    "acm.org": "academic_research",
    "usenix.org": "academic_research",
    "arxiv.org": "academic_research",
    "nber.org": "academic_research",
    "brookings.edu": "academic_research",
    "pewresearch.org": "academic_research",
    "stanford.edu": "academic_research",
    "mit.edu": "academic_research",
    "cmu.edu": "academic_research",
    "berkeley.edu": "academic_research",
    "ox.ac.uk": "academic_research",
    "cam.ac.uk": "academic_research",
    "nature.com": "academic_research",
    "sciencedirect.com": "academic_research",
    "springer.com": "academic_research",
    "plos.org": "academic_research",
    "ssrn.com": "academic_research",
}
if len(APPROVED_INDEPENDENT_SOURCE_DOMAINS) != 100:
    raise RuntimeError("The approved research catalogue must contain exactly 100 unique domains.")

MIN_DISTINCT_SOURCE_DOMAINS = 3
MAX_SOURCES_PER_DOMAIN = 4
SOURCE_ROLE_VERSION = 9

_MULTI_LABEL_SUFFIXES = {
    "co.uk", "org.uk", "gov.uk", "ac.uk", "com.au", "net.au", "org.au",
    "co.nz", "org.nz", "co.jp", "ne.jp", "com.br", "com.mx", "com.sg",
    "com.in", "co.in", "co.za", "com.tr", "com.tw", "com.hk",
}


def registrable_domain(hostname: str) -> str:
    host = normalize_hostname(hostname)
    labels = host.split(".")
    if len(labels) <= 2:
        return host
    suffix = ".".join(labels[-2:])
    return ".".join(labels[-3:]) if suffix in _MULTI_LABEL_SUFFIXES else suffix


def vendor_brand_terms(domain: str):
    """Return known product-name aliases for a curated vendor root domain."""
    root = registrable_domain(domain)
    return VENDOR_DOMAIN_BRAND_ALIASES.get(
        root, frozenset({root.split(".")[0]})
    )


def source_domain(url: str) -> str:
    parsed = urlparse(url)
    if not parsed.hostname:
        raise ValueError("A source URL must contain a hostname.")
    return registrable_domain(parsed.hostname)


def expand_approved_domains(vendor_domains) -> list[str]:
    return sorted(normalize_approved_domains(vendor_domains) | set(APPROVED_INDEPENDENT_SOURCE_DOMAINS))


def source_role(url: str, vendor_domains) -> str:
    domain = source_domain(url)
    vendor_roots = {
        registrable_domain(item)
        for item in normalize_approved_domains(vendor_domains)
    } if vendor_domains else set()
    if domain in vendor_roots or domain in KNOWN_VENDOR_PUBLISHER_DOMAINS:
        return "vendor_primary"
    if domain in SOURCE_ROLE_OVERRIDES:
        return SOURCE_ROLE_OVERRIDES[domain]
    host = normalize_hostname(urlparse(url).hostname)
    catalogue_role = APPROVED_INDEPENDENT_SOURCE_DOMAINS.get(
        host, APPROVED_INDEPENDENT_SOURCE_DOMAINS.get(domain)
    )
    if catalogue_role:
        return catalogue_role
    if host.endswith((".gov", ".gov.uk", ".gov.au")):
        return "government"
    if host.endswith((".edu", ".ac.uk", ".edu.au")):
        return "academic_research"
    return "unclassified_publisher"


def is_independent_source_role(role: str) -> bool:
    return isinstance(role, str) and role in INDEPENDENT_SOURCE_ROLES


def distinct_source_domain_count(source_records) -> int:
    return len({
        source_domain(item["source_url"])
        for item in source_records
        if isinstance(item, dict) and isinstance(item.get("source_url"), str)
    })


def distinct_independent_source_domain_count(source_records) -> int:
    return len({
        source_domain(item["source_url"])
        for item in source_records
        if (
            isinstance(item, dict)
            and isinstance(item.get("source_url"), str)
            and is_independent_source_role(
                item.get("source_role", "unclassified_publisher")
            )
        )
    })
