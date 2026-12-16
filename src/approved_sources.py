"""Curated research-source catalogue and domain-diversity helpers."""
from urllib.parse import urlparse
from .official_sources import normalize_hostname, normalize_approved_domains

APPROVED_INDEPENDENT_SOURCE_DOMAINS = {
    "g2.com": "independent_review",
    "capterra.com": "independent_review",
    "trustradius.com": "independent_review",
    "techcrunch.com": "industry_reporting",
    "techradar.com": "industry_reporting",
    "zdnet.com": "industry_reporting",
    "infoworld.com": "industry_reporting",
    "cio.com": "industry_reporting",
    "computerworld.com": "industry_reporting",
    "arstechnica.com": "industry_reporting",
    "nist.gov": "standards",
    "cisa.gov": "government",
    "ftc.gov": "government",
    "sec.gov": "government",
    "oecd.org": "institutional",
    "europa.eu": "institutional",
    "gartner.com": "analyst_research",
    "forrester.com": "analyst_research",
    "idc.com": "analyst_research",
}
MIN_DISTINCT_SOURCE_DOMAINS = 3
MAX_SOURCES_PER_DOMAIN = 4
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


def source_domain(url: str) -> str:
    parsed = urlparse(url)
    if not parsed.hostname:
        raise ValueError("A source URL must contain a hostname.")
    return registrable_domain(parsed.hostname)


def expand_approved_domains(vendor_domains) -> list[str]:
    """Add the curated independent-source library to job-specific domains."""
    return sorted(normalize_approved_domains(vendor_domains) | set(APPROVED_INDEPENDENT_SOURCE_DOMAINS))


def source_role(url: str, vendor_domains) -> str:
    domain = source_domain(url)
    vendor_roots = {registrable_domain(item) for item in normalize_approved_domains(vendor_domains)}
    if domain in vendor_roots:
        return "vendor_primary"
    host = normalize_hostname(urlparse(url).hostname)
    return APPROVED_INDEPENDENT_SOURCE_DOMAINS.get(
        host, APPROVED_INDEPENDENT_SOURCE_DOMAINS.get(domain, "approved_independent")
    )


def distinct_source_domain_count(source_records) -> int:
    return len({
        source_domain(item["source_url"])
        for item in source_records
        if isinstance(item, dict) and isinstance(item.get("source_url"), str)
    })
