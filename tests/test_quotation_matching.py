from src.quotation_matching import normalize_quote_text, quote_matches_source


def test_html_entities_and_nonbreaking_spaces_are_representation_equivalent():
    assert normalize_quote_text("The Basic&nbsp;plan costs $10 monthly.") == normalize_quote_text(
        "The Basic plan costs $10 monthly."
    )


def test_smart_quotes_and_dashes_are_not_silently_rewritten():
    assert normalize_quote_text("The “Pro” plan costs $10–$20 monthly.") != normalize_quote_text(
        'The "Pro" plan costs $10-$20 monthly.'
    )


def test_quote_matching_rejects_word_prefix_matches():
    assert quote_matches_source("The Basic plan", "The Basic plans are available.") is False


def test_quote_matching_accepts_exact_source_wording():
    quote = "The Basic plan costs $10 monthly."
    assert quote_matches_source(quote, "Current pricing: " + quote + " Contact sales.") is True


def test_quote_matching_normalizes_line_wrapping_but_preserves_punctuation():
    assert quote_matches_source(
        "The Basic plan costs $10 monthly.",
        "The Basic\n    plan costs $10 monthly.",
    ) is True
    assert quote_matches_source(
        "The Basic plan costs $10 monthly.",
        "The Basic plan costs $10 monthly",
    ) is False
