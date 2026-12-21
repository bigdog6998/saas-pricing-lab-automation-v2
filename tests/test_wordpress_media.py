from io import BytesIO

import pytest
from PIL import Image

from src.wordpress_media import prepare_image_upload


def make_image(image_format):
    output = BytesIO()
    Image.new("RGB", (2, 2), "white").save(output, format=image_format)
    return output.getvalue()


PNG = make_image("PNG")
JPEG = make_image("JPEG")
WEBP = make_image("WEBP")

@pytest.mark.parametrize(
    "filename,image_bytes,content_type",
    [
        ("cover.png", PNG, "image/png"),
        ("cover.jpg", JPEG, "image/jpeg"),
        ("cover.webp", WEBP, "image/webp"),
    ],
)
def test_prepares_supported_featured_image_types(filename, image_bytes, content_type):
    result = prepare_image_upload(
        filename, image_bytes, "Illustration of software pricing", content_type
    )
    assert result["mime_type"] == content_type
    assert result["slug"].startswith("spl-img-")
    assert len(result["sha256"]) == 64
    assert result["body"].endswith(b"\r\n--" + result["boundary"].encode() + b"--\r\n")
    assert result["headers"]["Content-Type"].startswith("multipart/form-data; boundary=")
    assert ('name="title"\r\n\r\n' + filename + '\r\n').encode() in result["body"]
    assert b'name="alt_text"\r\n\r\nIllustration of software pricing\r\n' in result["body"]
    assert b'name="slug"\r\n\r\nspl-img-' in result["body"]
    assert "X-WP-Upload-Attachment-Metadata" not in result["headers"]


@pytest.mark.parametrize(
    "filename,image_bytes,alt_text,content_type",
    [
        ("../bad.png", PNG, "Valid alt text", "image/png"),
        ("bad.exe", b"MZ" + b"\x00" * 20, "Valid alt text", None),
        ("ok.png", PNG, "", "image/png"),
        ("ok.png", PNG, "Valid alt text", "image/jpeg"),
        ("ok.png", PNG, "x" * 501, "image/png"),
        ("ok.png", PNG + b"x" * 10_000_001, "Valid alt text", "image/png"),
    ],
)
def test_rejects_unsafe_or_invalid_featured_images(filename, image_bytes, alt_text, content_type):
    with pytest.raises(ValueError):
        prepare_image_upload(filename, image_bytes, alt_text, content_type)



@pytest.mark.parametrize("alt_text", [
    "Pricing chart\r\nContent-Disposition: form-data; name=\\\"file\\\"",
    "Pricing chart\n--SaaSPricingLabMediaBoundary",
    "Pricing chart\x00hidden",
    "Pricing chart\x7fhidden",
])
def test_rejects_control_characters_in_multipart_alt_text(alt_text):
    with pytest.raises(ValueError, match="control characters"):
        prepare_image_upload("cover.png", PNG, alt_text, "image/png")


def test_same_image_has_stable_deduplication_fingerprint():
    first = prepare_image_upload("cover.png", PNG, "Pricing chart", "image/png")
    second = prepare_image_upload("cover.png", PNG, "Pricing chart", "image/png")
    assert first["sha256"] == second["sha256"]
    assert first["slug"] == second["slug"]


def test_rejects_filename_extension_that_disagrees_with_image_signature():
    with pytest.raises(ValueError, match="extension must match"):
        prepare_image_upload("cover.jpg", PNG, "Pricing chart", "image/png")



@pytest.mark.parametrize(
    "filename,image_bytes,content_type",
    [
        ("broken.png", b"\\x89PNG\\r\\n\\x1a\\n" + b"\\x00" * 24, "image/png"),
        ("broken.jpg", b"\\xff\\xd8\\xff" + b"\\x00" * 24, "image/jpeg"),
        ("broken.webp", b"RIFF" + b"\\x00" * 4 + b"WEBP" + b"\\x00" * 16, "image/webp"),
        ("wrong.png", JPEG, "image/png"),
    ],
)
def test_rejects_header_only_or_mismatched_image_data(filename, image_bytes, content_type):
    with pytest.raises(ValueError):
        prepare_image_upload(filename, image_bytes, "Pricing chart", content_type)


def test_rejects_images_over_safe_pixel_limit():
    output = BytesIO()
    Image.new("RGB", (7000, 6000), "white").save(output, format="PNG")
    with pytest.raises(ValueError, match="40-megapixel"):
        prepare_image_upload("huge.png", output.getvalue(), "Pricing chart", "image/png")
