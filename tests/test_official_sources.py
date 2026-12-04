                "open": lambda self, request, timeout: FakeResponse(
                    body,
                    content_type,
                )
            },
        )(),
    )


def test_rejects_non_html_response(monkeypatch):
    install_fake_fetch(
        monkeypatch,
        b"Not HTML",
        "application/pdf",
    )

    with pytest.raises(ValueError, match="HTML"):
        fetch_official_page(
            "https://example.com/pricing",
            ["example.com"],
        )


def test_rejects_oversized_page(monkeypatch):
    install_fake_fetch(
        monkeypatch,
        b"x" * (official_sources.MAX_PAGE_SIZE + 1),
    )

    with pytest.raises(ValueError, match="larger"):
        fetch_official_page(
            "https://example.com/pricing",
            ["example.com"],
        )


def test_rejects_empty_page_content(monkeypatch):
    install_fake_fetch(
        monkeypatch,
        b"<html><body><script>hidden</script></body></html>",
    )

    with pytest.raises(ValueError, match="No readable page text"):
        fetch_official_page(
            "https://example.com/pricing",
            ["example.com"],
        )


def test_extracts_readable_page_text(monkeypatch):
    install_fake_fetch(
        monkeypatch,
        b"""
        <html>
          <head><title>Pricing</title></head>
          <body>
            <h1>Plans and Pricing</h1>
            <p>Starter plan costs $20 per month.</p>
            <script>secret_script_text</script>
            <style>hidden_style_text</style>
          </body>
        </html>
        """,
    )

    result = fetch_official_page(
        "https://example.com/pricing",
        ["example.com"],
    )

    assert result["source_url"] == "https://example.com/pricing"
    assert "Plans and Pricing" in result["content"]
    assert "Starter plan costs $20 per month." in result["content"]
    assert "secret_script_text" not in result["content"]
    assert "hidden_style_text" not in result["content"]
    assert result["checked_at"]
