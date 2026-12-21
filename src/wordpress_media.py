"""Safe preparation helpers for WordPress staging featured images."""
import hashlib
import re

MAX_IMAGE_BYTES = 10_000_000
_ALLOWED = {
    "image/jpeg": (b"\xff\xd8\xff", ".jpg"),
    "image/png": (b"\x89PNG\r\n\x1a\n", ".png"),
    "image/webp": (b"RIFF", ".webp"),
}


def prepare_image_upload(filename, image_bytes, alt_text, content_type=None):
    """Validate an image and return deterministic upload metadata and multipart bytes."""
    if not isinstance(filename, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,119}", filename):
        raise ValueError("Image filename contains unsupported characters.")
    if not isinstance(image_bytes, bytes) or not image_bytes or len(image_bytes) > MAX_IMAGE_BYTES:
        raise ValueError("Image must be non-empty bytes no larger than 10 MB.")
    if (
        not isinstance(alt_text, str)
        or not alt_text.strip()
        or len(alt_text) > 500
        or any(ord(character) < 32 or ord(character) == 127 for character in alt_text)
    ):
        raise ValueError(
            "Descriptive image alt text is required, must be at most 500 characters, "
            "and must not contain control characters."
        )

    mime_type = None
    extension = None
    if image_bytes.startswith(_ALLOWED["image/jpeg"][0]):
        mime_type, extension = "image/jpeg", ".jpg"
    elif image_bytes.startswith(_ALLOWED["image/png"][0]):
        mime_type, extension = "image/png", ".png"
    elif image_bytes.startswith(b"RIFF") and image_bytes[8:12] == b"WEBP":
        mime_type, extension = "image/webp", ".webp"
    expected_extension = _ALLOWED[mime_type][1] if mime_type in _ALLOWED else ".webp"
    if mime_type is None or not filename.lower().endswith(expected_extension):
        raise ValueError("Image filename extension must match its image bytes.")
    if mime_type is None or (content_type is not None and content_type != mime_type):
        raise ValueError("Image bytes must match JPEG, PNG, or WebP content.")
    digest = hashlib.sha256(image_bytes).hexdigest()
    slug = "spl-img-" + digest[:32]
    boundary = "----SaaSPricingLabMediaBoundary" + digest[:24]
    # WordPress REST reads media properties from request body parameters.
    # Keep these as ordinary multipart fields alongside the binary file;
    # custom metadata headers are not part of the core REST media contract.
    fields = (("title", filename), ("alt_text", alt_text.strip()), ("slug", slug))
    body_parts = []
    for field_name, field_value in fields:
        body_parts.append(
            ("--" + boundary + "\r\n").encode("ascii")
            + ('Content-Disposition: form-data; name="' + field_name + '"\r\n\r\n').encode("ascii")
            + field_value.encode("utf-8")
            + b"\r\n"
        )
    body_parts.append(
        ("--" + boundary + "\r\n").encode("ascii")
        + ('Content-Disposition: form-data; name="file"; filename="' + filename + '"\r\n').encode("utf-8")
        + ("Content-Type: " + mime_type + "\r\n\r\n").encode("ascii")
        + image_bytes
        + b"\r\n"
    )
    body = b"".join(body_parts) + ("--" + boundary + "--\r\n").encode("ascii")
    metadata = {
        "slug": slug,
        "sha256": digest,
        "mime_type": mime_type,
        "alt_text": alt_text.strip(),
        "filename": filename,
        "boundary": boundary,
        "body": body,
        "headers": {
            "Content-Type": "multipart/form-data; boundary=" + boundary,
        },
    }
    return metadata
