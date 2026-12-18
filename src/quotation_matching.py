"""Narrow equivalence rules for publisher text extraction and HTML rendering.

Only representation-level differences are folded: HTML character references,
non-breaking spaces, zero-width formatting marks, canonical Unicode composition,
and typographic quote/dash glyphs. Letters, words, digits, currency values,
operators, and substantive punctuation remain significant.
"""
import html
import unicodedata


_TRANSLATION = str.maketrans({
    "\u00a0": " ",
    "\u202f": " ",
    "\u2007": " ",
    "\u2010": "-",
    "\u2011": "-",
    "\u2012": "-",
    "\u2013": "-",
    "\u2014": "-",
    "\u2015": "-",
    "\u2018": "'",
    "\u2019": "'",
    "\u201a": "'",
    "\u201b": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u201e": '"',
    "\u201f": '"',
})


def normalize_quote_text(value: str) -> str:
    """Normalize only known HTML/typographic representation differences."""
    if not isinstance(value, str):
        raise TypeError("Quotation text must be a string.")
    decoded = html.unescape(value)
    decoded = unicodedata.normalize("NFC", decoded).translate(_TRANSLATION)
    return decoded.replace("\u200b", "").replace("\u2060", "").replace("\ufeff", "").replace("\u00ad", "")


def quote_matches_source(quotation: str, source_text: str) -> bool:
    """Compare a quotation without forgiving altered words, digits, or values."""
    if not isinstance(quotation, str) or not isinstance(source_text, str):
        return False
    needle = normalize_quote_text(quotation)
    haystack = normalize_quote_text(source_text)
    return bool(needle) and needle in haystack
