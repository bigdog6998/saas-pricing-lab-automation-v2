"""Shared non-negotiable quotation contract for every AI and publication stage."""

QUOTATION_INTEGRITY_POLICY = """
SHARED QUOTATION INTEGRITY CONTRACT — ALL PIPELINE STAGES:
1. A direct quotation is copied literally from the exact original fetched website text. It is never reconstructed, paraphrased inside quotation marks, polished, corrected, shortened by editing, or assembled from separate passages.
2. Research may mark a claim DIRECT only when its exact_quote is a contiguous, character-for-character passage from that claim's own fetched source. Preserve case, punctuation, whitespace, digits, currency symbols, Unicode, qualifiers, and conditions exactly.
3. The claim ledger is the only permitted source of quotations for drafting. A writer or repair agent may use a direct quote only when the complete exact_quote value is copied unchanged and the article cites that same source URL. If any doubt exists, remove quotation marks and paraphrase only the supported claim.
4. Never invent quotations, attribute a paraphrase as a quote, quote from model memory, or use a quote merely because it sounds plausible. Never alter source wording to improve grammar or style.
5. Reviewers must independently compare every article quotation against the complete fetched source text and the DIRECT claim ledger entry for the same URL. Any mismatch is a blocking failure, not a stylistic issue.
6. A correction may remove an invalid quotation or replace it with an exact ledger passage. It must not relax, reinterpret, or bypass any evidence rule. The corrected article must pass all original deterministic and independent checks again.
7. The publisher is a final fail-closed handoff, not an editor. It may accept only an article whose complete evidence audit and pipeline gate passed. It must never repair, normalize, or silently publish a failed quotation.
8. These requirements override stylistic, length, SEO, and fluency preferences. When exact quotation integrity cannot be guaranteed, do not quote.
""".strip()
