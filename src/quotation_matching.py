"""Narrow equivalence rules for publisher text extraction and HTML rendering.

Only representation-level differences are folded: HTML character references,
non-breaking spaces, zero-width formatting marks, and canonical Unicode
composition and whitespace layout. Quotation marks, dashes, letters, digits,
currency values, operators, and substantive punctuation remain exact.
"""
import html
import unicodedata


_TRANSLATION = str.maketrans({
    "\u00a0": " ",
    "\u202f": " ",
    "\u2007": " ",
})


def normalize_quote_text(value: str) -> str:
    """Normalize HTML entities and layout-only Unicode differences; preserve punctuation."""
    if not isinstance(value, str):
        raise TypeError("Quotation text must be a string.")
    decoded = html.unescape(value)
    decoded = unicodedata.normalize("NFC", decoded).translate(_TRANSLATION)
    decoded = decoded.replace("\u200b", "").replace("\u2060", "").replace("\ufeff", "").replace("\u00ad", "")
    return " ".join(decoded.split())


def quote_matches_source(quotation: str, source_text: str) -> bool:
    """Compare a quotation without forgiving altered words, digits, or values."""
    if not isinstance(quotation, str) or not isinstance(source_text, str):
        return False
    needle = normalize_quote_text(quotation)
    haystack = normalize_quote_text(source_text)
    if not needle:
        return False

    position = haystack.find(needle)
    while position >= 0:
        end = position + len(needle)
        before = haystack[position - 1] if position else ""
        after = haystack[end] if end < len(haystack) else ""
        left_boundary = not (needle[0].isalnum() and before and before.isalnum())
        right_boundary = not (needle[-1].isalnum() and after and after.isalnum())
        if left_boundary and right_boundary:
            return True
        position = haystack.find(needle, position + 1)
    return False
