from src.wordpress_page_diagnostic import diagnose
from src.wordpress_page_builder import PAGES, WordPressPageBuilder


class ReadOnlyFakeTransport:
    def __init__(self):
        self.calls = []

    def __call__(self, method, url, payload, headers, timeout):
        self.calls.append((method, url, payload))
        if url.endswith("/users/me?context=edit"):
            return {
                "id": 4,
                "username": "saas_automation",
                "roles": ["saas_automation"],
            }
        if "/pages?" in url:
            return []
        raise AssertionError(f"Unexpected request: {method} {url}")


def test_diagnostic_checks_all_allowlisted_slugs_using_get_only():
    transport = ReadOnlyFakeTransport()
    builder = WordPressPageBuilder(
        "https://staging.saaspricinglab.com",
        "saas_automation",
        "test-app-password",
        transport=transport,
    )

    results = diagnose(builder)

    assert len(results) == len(PAGES) == 8
    assert {item["slug"] for item in results} == {page.slug for page in PAGES}
    assert all(item["matches_found"] == 0 for item in results)
    assert all(method == "GET" for method, _, _ in transport.calls)
    assert all(payload is None for _, _, payload in transport.calls)
    assert sum(url.endswith("/users/me?context=edit") for _, url, _ in transport.calls) == 1
    assert sum("/pages?" in url for _, url, _ in transport.calls) == 8 * 5
