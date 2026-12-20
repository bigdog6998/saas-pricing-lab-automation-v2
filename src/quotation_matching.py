"""Strict source-quotation matching with only non-substantive text normalization."""

from __future__ import annotations

import html
import re
import unicodedata


_ZERO_WIDTH = ("\u200b", "\u200c", "\u200d", "\ufeff")
_NONBREAKING_SPACES = ("\u00a0", "\u202f", "\u2007")


def normalize_quote_text(value: str) -> str:
    """Normalize HTML entities, canonical Unicode, and whitespace only.

    Case, spelling, punctuation, quotation glyphs, and dash glyphs remain
    significant so a quote cannot pass after a substantive wording change.
    """
    if not isinstance(value, str):
        return ""
    text = html.unescape(value)
    text = unicodedata.normalize("NFC", text)
    for character in _ZERO_WIDTH:
        text = text.replace(character, "")
    for character in _NONBREAKING_SPACES:
        text = text.replace(character, " ")
    return re.sub(r"\s+", " ", text).strip()


def quote_matches_source(quotation: str, source_text: str) -> bool:
    """Return True only when exact case-sensitive wording is contiguous in source."""
    normalized_quote = normalize_quote_text(quotation)
    normalized_source = normalize_quote_text(source_text)
    return bool(normalized_quote and normalized_quote in normalized_source)
