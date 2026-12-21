import pytest

from src.indexnow import (
    INDEXNOW_ENDPOINT,
    IndexNowError,
    notify_indexnow,
)


KEY = "Abcdefgh12345678"
KEY_LOCATION = f"https://saaspricinglab.com/{KEY}.txt"
URL = "https://saaspricinglab.com/example-article/"


def test_notifications_are_disabled_by_default(monkeypatch):
    monkeypatch.delenv("INDEXNOW_ENABLED", raising=False)
    result = notify_indexnow([URL], key=KEY)
    assert result == {
        "status": "skipped",
        "reason": "indexnow_disabled",
        "submitted": 0,
    }


def test_submits_only_validated_production_urls():
    calls = []

    def transport(endpoint, payload, timeout):
        calls.append((endpoint, payload, timeout))
        return 200

    result = notify_indexnow(
        [URL, URL],
        key=KEY,
        key_location=KEY_LOCATION,
        enabled=True,
        transport=transport,
    )

    assert result == {"status": "submitted", "submitted": 1, "batches": 1}
    assert calls[0][0] == INDEXNOW_ENDPOINT
    assert calls[0][1]["host"] == "saaspricinglab.com"
    assert calls[0][1]["keyLocation"] == KEY_LOCATION
    assert calls[0][1]["urlList"] == [URL]


@pytest.mark.parametrize("url", [
    "http://saaspricinglab.com/article/",
    "https://staging.saaspricinglab.com/article/",
    "https://evil.example/article/",
    "https://saaspricinglab.com/article/?preview=true",
    "https://user:pass@saaspricinglab.com/article/",
])
def test_rejects_noncanonical_or_private_urls(url):
    with pytest.raises(IndexNowError):
        notify_indexnow(
            [url], key=KEY, key_location=KEY_LOCATION,
            enabled=True, transport=lambda *args: 200,
        )


@pytest.mark.parametrize("url", [
    "https://saaspricinglab.com\\\\@evil.example/article/",
    "https://saaspricinglab.com/%2e%2e/private/",
    "https://saaspricinglab.com//external-path/",
    "https://saaspricinglab.com:bad/article/",
    "https://[malformed-ipv6/article/",
])
def test_rejects_malformed_or_noncanonical_url_paths(url):
    with pytest.raises(IndexNowError):
        notify_indexnow(
            [url], key=KEY, key_location=KEY_LOCATION,
            enabled=True, transport=lambda *args: 200,
        )


def test_default_transport_does_not_follow_redirects(monkeypatch):
    from src import indexnow

    observed = {}

    class FakeOpener:
        def open(self, request, timeout):
            observed["request"] = request
            observed["timeout"] = timeout
            raise indexnow.HTTPError(
                INDEXNOW_ENDPOINT, 307, "redirect", {}, None
            )

    monkeypatch.setattr(indexnow, "build_opener", lambda handler: FakeOpener())
    with pytest.raises(IndexNowError, match="rejected"):
        indexnow._default_transport(
            INDEXNOW_ENDPOINT,
            {"host": "saaspricinglab.com", "key": KEY},
            15,
        )

    assert observed["request"].full_url == INDEXNOW_ENDPOINT
    assert observed["timeout"] == 15



def test_rejects_wrong_key_file_location():
    with pytest.raises(IndexNowError):
        notify_indexnow(
            [URL], key=KEY,
            key_location="https://saaspricinglab.com/not-the-key.txt",
            enabled=True, transport=lambda *args: 200,
        )


def test_rejects_invalid_key():
    with pytest.raises(IndexNowError):
        notify_indexnow(
            [URL], key="bad",
            enabled=True, transport=lambda *args: 200,
        )


def test_non_success_response_fails_closed():
    with pytest.raises(IndexNowError):
        notify_indexnow(
            [URL], key=KEY, key_location=KEY_LOCATION,
            enabled=True, transport=lambda *args: 403,
        )


def test_transport_failure_does_not_expose_transport_message():
    def broken(*args):
        raise RuntimeError("secret-bearing raw exception")

    with pytest.raises(IndexNowError, match="could not be delivered") as error:
        notify_indexnow(
            [URL], key=KEY, key_location=KEY_LOCATION,
            enabled=True, transport=broken,
        )
    assert "secret-bearing" not in str(error.value)


def test_rejects_unbounded_indexnow_input_before_transport():
    from src.indexnow import MAX_URLS_PER_SUBMISSION

    calls = []
    urls = (URL for _ in range(MAX_URLS_PER_SUBMISSION + 1))
    with pytest.raises(IndexNowError, match="cannot exceed"):
        notify_indexnow(
            urls,
            key=KEY,
            key_location=KEY_LOCATION,
            enabled=True,
            transport=lambda *args: calls.append(args) or 200,
        )
    assert calls == []


def test_accepts_bounded_url_iterator():
    result = notify_indexnow(
        iter([URL]),
        key=KEY,
        key_location=KEY_LOCATION,
        enabled=True,
        transport=lambda *args: 200,
    )
    assert result == {"status": "submitted", "submitted": 1, "batches": 1}


def test_timeout_must_be_bounded():
    with pytest.raises(IndexNowError):
        notify_indexnow(
            [URL], key=KEY, enabled=True, timeout=0,
            transport=lambda *args: 200,
        )
