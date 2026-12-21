from urllib.parse import parse_qs, urlsplit

from src.wordpress_staging_media_inspection import (
    MAX_PAGES,
    PER_PAGE,
    TEST_FILENAME,
    find_possible_test_media,
)


class FakeClient:
    api_root = "https://staging.saaspricinglab.com/wp-json/wp/v2"

    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    def _request(self, method, url):
        self.calls.append((method, url))
        query = parse_qs(urlsplit(url).query)
        page = int(query["page"][0])
        return self.pages.get(page, [])


def test_inspection_matches_filename_and_title_without_writes():
    client = FakeClient({
        1: [
            {
                "id": 41,
                "date": "2026-12-13T11:30:00",
                "slug": "spl-staging-featured-image-test",
                "media_type": "image",
                "mime_type": "image/png",
                "alt_text": "",
                "source_url": "https://staging.saaspricinglab.com/wp-content/uploads/test/" + TEST_FILENAME,
                "title": {"raw": "Different title"},
            },
            {
                "id": 42,
                "date": "2026-12-13T11:31:00",
                "slug": "other",
                "media_type": "image",
                "mime_type": "image/png",
                "alt_text": "Some alt text",
                "source_url": "https://staging.saaspricinglab.com/uploads/other.png",
                "title": {"raw": TEST_FILENAME},
            },
        ]
    })

    matches = find_possible_test_media(client)

    assert [item["id"] for item in matches] == [41, 42]
    assert matches[0]["source_file_matches"] is True
    assert matches[0]["alt_text_present"] is False
    assert matches[1]["title_matches_filename"] is True
    assert all(method == "GET" for method, _ in client.calls)
    assert len(client.calls) == 1
    query = parse_qs(urlsplit(client.calls[0][1]).query)
    assert query["per_page"] == [str(PER_PAGE)]
    assert query["page"] == ["1"]


def test_inspection_stops_after_five_full_pages():
    full_page = [{"id": i, "source_url": "https://example.test/not-the-file.png",
                  "title": {"raw": "Unrelated"}} for i in range(PER_PAGE)]
    client = FakeClient({page: full_page for page in range(1, MAX_PAGES + 1)})

    assert find_possible_test_media(client) == []
    assert len(client.calls) == MAX_PAGES
    assert all(method == "GET" for method, _ in client.calls)



def test_inspection_rejects_overprivileged_account_roles(monkeypatch):
    import pytest
    import src.wordpress_staging_media_inspection as inspection

    class FakeIdentityClient:
        def __init__(self, *args, **kwargs):
            self.api_root = "https://staging.saaspricinglab.com/wp-json/wp/v2"

        def verify_current_user(self):
            return {
                "username": inspection.EXPECTED_USERNAME,
                "roles": ["saas_automation", "administrator"],
            }

    monkeypatch.setenv(inspection.CONFIRMATION_ENV, "true")
    monkeypatch.setenv("WP_USER", inspection.EXPECTED_USERNAME)
    monkeypatch.setenv("WP_APP_PASSWORD", "test-password")
    monkeypatch.setattr(inspection, "WordPressDraftClient", FakeIdentityClient)

    with pytest.raises(SystemExit, match="expected SaaS Automation role"):
        inspection.run_inspection()
