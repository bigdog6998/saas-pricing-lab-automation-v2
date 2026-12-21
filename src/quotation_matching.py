"""Strict quotation matching with only invisible/encoding-level equivalence.

HTML character references, non-breaking spaces, zero-width formatting marks,
and canonical Unicode composition are normalized. Visible punctuation glyphs,
including curly quotes and dash variants, remain exact and significant.
"""
import html
import unicodedata


_SPACE_TRANSLATION = str.maketrans({
    "\u00a0": " ",
    "\u202f": " ",
    "\u2007": " ",
})


def normalize_quote_text(value: str) -> str:
    """Normalize only encoding-level and invisible representation differences."""
    if not isinstance(value, str):
        raise TypeError("Quotation text must be a string.")
    decoded = html.unescape(value)
    decoded = unicodedata.normalize("NFC", decoded).translate(_SPACE_TRANSLATION)
    return decoded.replace("\u200b", "").replace("\u2060", "").replace("\ufeff", "")


def quote_matches_source(quotation: str, source_text: str) -> bool:
    """Compare a quotation without forgiving altered words, digits, or values."""
    if not isinstance(quotation, str) or not isinstance(source_text, str):
        return False
    needle = normalize_quote_text(quotation)
    haystack = normalize_quote_text(source_text)
    return bool(needle) and needle in haystack
