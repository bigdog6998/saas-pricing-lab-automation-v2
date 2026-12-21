from urllib.parse import parse_qs, urlsplit

import pytest

from src.wordpress_client import (
    WordPressConflictError,
    WordPressDraftClient,
    WordPressTransportError,
    WordPressUncertainResult,
)


import base64

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAFklEQVR4nGP8//8/AwMDEwMDAwMDAwAkBgMB/DXemwAAAABJRU5ErkJggg=="
)


def multipart_field(body, name):
    marker = ('name="' + name + '"\r\n\r\n').encode("ascii")
    return body.split(marker, 1)[1].split(b"\r\n", 1)[0].decode("utf-8")


class MediaTransport:
    def __init__(self):
        self.items = []
        self.upload_calls = 0
        self.fail_after_upload = False

    def json_transport(self, method, url, payload, headers, timeout):
        parsed = urlsplit(url)
        if method != "GET":
            raise AssertionError("JSON transport is read-only in these tests")
        if parsed.path.endswith("/media"):
            slug = parse_qs(parsed.query).get("slug", [""])[0]
            return [item for item in self.items if item["slug"] == slug]
        if parsed.path.endswith("/media/55"):
            return self.items[0] if self.items else {}
        raise AssertionError("Unexpected URL: " + url)

    def upload_transport(self, method, url, body, headers, timeout):
        assert method == "POST"
        assert url.endswith("/media")
        assert body.startswith(b"------SaaSPricingLabMediaBoundary")
        assert "multipart/form-data" in headers["Content-Type"]
        assert "X-WP-Upload-Attachment-Metadata" not in headers
        assert multipart_field(body, "title") == "pricing-chart.png"
        self.upload_calls += 1
        item = {
            "id": 55,
            "slug": multipart_field(body, "slug"),
            "media_type": "image",
            "mime_type": "image/png",
            "alt_text": multipart_field(body, "alt_text"),
            "source_url": "https://staging.saaspricinglab.com/wp-content/uploads/chart.png",
        }
        self.items.append(item)
        if self.fail_after_upload:
            raise WordPressTransportError("response lost after server accepted upload")
        return {"id": 55}


def make_client(fake):
    return WordPressDraftClient(
        "https://staging.saaspricinglab.com",
        "saas_automation",
        "application-password",
        transport=fake.json_transport,
        media_transport=fake.upload_transport,
    )


def test_uploads_and_verifies_staging_image():
    fake = MediaTransport()
    result = make_client(fake).upload_image(
        "pricing-chart.png", PNG, "Pricing comparison chart", "image/png"
    )
    assert result["media_id"] == 55
    assert result["recovered"] is False
    assert result["source_url"].startswith("https://staging.saaspricinglab.com/")
    assert fake.upload_calls == 1


def test_recovers_existing_image_without_uploading_twice():
    fake = MediaTransport()
    client = make_client(fake)
    first = client.upload_image(
        "pricing-chart.png", PNG, "Pricing comparison chart", "image/png"
    )
    second = client.upload_image(
        "pricing-chart.png", PNG, "Pricing comparison chart", "image/png"
    )
    assert first["media_id"] == second["media_id"] == 55
    assert second["recovered"] is True
    assert fake.upload_calls == 1


def test_uncertain_upload_recovers_by_content_fingerprint():
    fake = MediaTransport()
    fake.fail_after_upload = True
    result = make_client(fake).upload_image(
        "pricing-chart.png", PNG, "Pricing comparison chart", "image/png"
    )
    assert result["media_id"] == 55
    assert result["recovered"] is True
    assert fake.upload_calls == 1


def test_existing_fingerprint_with_conflicting_alt_text_is_blocked():
    fake = MediaTransport()
    client = make_client(fake)
    client.upload_image("pricing-chart.png", PNG, "Pricing comparison chart", "image/png")
    with pytest.raises(WordPressConflictError, match="conflicting metadata"):
        client.upload_image("pricing-chart.png", PNG, "Different alt text", "image/png")
    assert fake.upload_calls == 1


def test_uncertain_upload_rejects_recovery_record_with_wrong_media_type():
    fake = MediaTransport()
    fake.fail_after_upload = True
    original_json = fake.json_transport

    def lookup_with_wrong_type(method, url, payload, headers, timeout):
        result = original_json(method, url, payload, headers, timeout)
        if urlsplit(url).path.endswith("/media") and result:
            result[0]["media_type"] = "video"
        return result

    fake.json_transport = lookup_with_wrong_type
    with pytest.raises(WordPressUncertainResult, match="outcome is uncertain"):
        make_client(fake).upload_image(
            "pricing-chart.png", PNG, "Pricing comparison chart", "image/png"
        )
    assert fake.upload_calls == 1


def test_invalid_image_never_reaches_wordpress():
    fake = MediaTransport()
    with pytest.raises(ValueError, match="extension must match|JPEG, PNG, or WebP"):
        make_client(fake).upload_image(
            "not-an-image.png", b"not image bytes", "Useful description"
        )
    assert fake.upload_calls == 0


def test_existing_malformed_media_record_is_rejected_before_upload():
    fake = MediaTransport()
    client = make_client(fake)

    def malformed_lookup(method, url, payload, headers, timeout):
        if method == "GET" and urlsplit(url).path.endswith("/media"):
            return [None]
        return fake.json_transport(method, url, payload, headers, timeout)

    client.transport = malformed_lookup
    with pytest.raises(WordPressConflictError, match="malformed media record"):
        client.upload_image(
            "pricing-chart.png", PNG, "Pricing comparison chart", "image/png"
        )
    assert fake.upload_calls == 0
