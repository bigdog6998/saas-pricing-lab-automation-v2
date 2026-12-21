import pytest

from src.wordpress_client import WordPressTransportError
from src.wordpress_staging_media_metadata_fix import (
    TARGET_ALT_TEXT,
    TARGET_FILENAME,
    TARGET_MEDIA_ID,
    TARGET_TITLE,
    correct_test_media_metadata,
)


def media_record():
    return {
        "id": TARGET_MEDIA_ID,
        "slug": "spl-staging-featured-image-test",
        "media_type": "image",
        "mime_type": "image/png",
        "alt_text": "",
        "source_url": "https://staging.saaspricinglab.com/wp-content/uploads/test/"
        + TARGET_FILENAME,
        "title": {"raw": "spl-staging-featured-image-test"},
    }


class FakeClient:
    api_root = "https://staging.saaspricinglab.com/wp-json/wp/v2"

    def __init__(self, initial=None, fail_patch=False):
        self.item = initial or media_record()
        self.calls = []
        self.fail_patch = fail_patch

    def _request(self, method, url, payload=None):
        self.calls.append((method, url, payload))
        if method == "GET":
            return dict(self.item, title=dict(self.item["title"]))
        if method == "POST":
            if self.fail_patch:
                raise WordPressTransportError("simulated uncertain update")
            self.item["title"] = {"raw": payload["title"]}
            self.item["alt_text"] = payload["alt_text"]
            return {"id": TARGET_MEDIA_ID}
        raise AssertionError("Unexpected HTTP method")


def test_updates_only_approved_media_metadata_and_verifies():
    client = FakeClient()
    result = correct_test_media_metadata(client)

    assert result["media_id"] == TARGET_MEDIA_ID
    assert result["title_verified"] is True
    assert result["alt_text_verified"] is True
    assert client.item["title"]["raw"] == TARGET_TITLE
    assert client.item["alt_text"] == TARGET_ALT_TEXT
    assert [call[0] for call in client.calls] == ["GET", "POST", "GET"]
    assert client.calls[1][2] == {
        "title": TARGET_TITLE,
        "alt_text": TARGET_ALT_TEXT,
    }


def test_refuses_wrong_media_id_without_requests():
    client = FakeClient()
    with pytest.raises(ValueError):
        correct_test_media_metadata(client, media_id=23)
    assert client.calls == []


def test_refuses_filename_mismatch_before_update():
    item = media_record()
    item["source_url"] = "https://staging.saaspricinglab.com/uploads/unrelated.png"
    client = FakeClient(initial=item)

    with pytest.raises(RuntimeError, match="exact expected test image"):
        correct_test_media_metadata(client)
    assert [call[0] for call in client.calls] == ["GET"]


def test_refuses_non_image_before_update():
    item = media_record()
    item["media_type"] = "video"
    client = FakeClient(initial=item)

    with pytest.raises(RuntimeError, match="exact expected test image"):
        correct_test_media_metadata(client)
    assert [call[0] for call in client.calls] == ["GET"]


def test_does_not_retry_uncertain_patch():
    client = FakeClient(fail_patch=True)

    with pytest.raises(RuntimeError, match="verification failed"):
        correct_test_media_metadata(client)
    assert [call[0] for call in client.calls] == ["GET", "POST", "GET"]


def test_detects_failed_post_update_verification():
    client = FakeClient()
    original_request = client._request

    def request_without_persisting(method, url, payload=None):
        if method == "POST":
            client.calls.append((method, url, payload))
            return {"id": TARGET_MEDIA_ID}
        return original_request(method, url, payload)

    client._request = request_without_persisting
    with pytest.raises(RuntimeError, match="verification failed"):
        correct_test_media_metadata(client)
    assert [call[0] for call in client.calls] == ["GET", "POST", "GET"]


@pytest.mark.parametrize("malformed_title", [None, "unexpected title shape", []])
def test_malformed_title_readback_fails_cleanly_without_retry(malformed_title):
    client = FakeClient()
    original_request = client._request

    def malformed_readback(method, url, payload=None):
        result = original_request(method, url, payload)
        if method == "GET" and len([call for call in client.calls if call[0] == "GET"]) == 2:
            result["title"] = malformed_title
        return result

    client._request = malformed_readback
    with pytest.raises(RuntimeError, match="verification failed"):
        correct_test_media_metadata(client)
    assert [call[0] for call in client.calls] == ["GET", "POST", "GET"]


def test_recovers_uncertain_patch_when_wordpress_applied_it():
    client = FakeClient()

    def apply_then_disconnect(method, url, payload=None):
        client.calls.append((method, url, payload))
        if method == "GET":
            return dict(client.item, title=dict(client.item["title"]))
        if method == "POST":
            client.item["title"] = {"raw": payload["title"]}
            client.item["alt_text"] = payload["alt_text"]
            raise WordPressTransportError("connection dropped after update")
        raise AssertionError("Unexpected HTTP method")

    client._request = apply_then_disconnect
    result = correct_test_media_metadata(client)

    assert result["title_verified"] is True
    assert result["alt_text_verified"] is True
    assert [call[0] for call in client.calls] == ["GET", "POST", "GET"]


def test_staging_metadata_fix_rejects_additional_account_roles(monkeypatch):
    from src import wordpress_staging_media_metadata_fix as module

    class UnexpectedRolesClient:
        def __init__(self, *args, **kwargs):
            pass

        def verify_current_user(self):
            return {"username": "saas_automation", "roles": ["saas_automation", "administrator"]}

    monkeypatch.setenv(module.CONFIRMATION_ENV, "true")
    monkeypatch.setenv("WP_USER", "saas_automation")
    monkeypatch.setenv("WP_APP_PASSWORD", "test-secret")
    monkeypatch.setattr(module, "WordPressDraftClient", UnexpectedRolesClient)

    with pytest.raises(SystemExit, match="expected SaaS Automation role"):
        module.run_fix()
