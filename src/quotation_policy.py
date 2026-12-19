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
9. EVERY AI stage that researches, drafts, repairs, reviews, or approves an article must follow this same contract. No stage may replace it with a weaker or conflicting quotation instruction.
10. Copy a selected quotation directly from the exact_quote field of its matching DIRECT ledger entry. Reproduce the complete selected passage exactly as stored; do not explain it, introduce explanatory words inside it, add bracketed clarifications, correct it, or change any word or character.
11. Do not paraphrase, summarize, interpret, or explain text while presenting it as a direct quotation. Quotation marks may contain only the exact source passage, and nothing added by the model.
12. If a requested quotation cannot be copied exactly from a matching DIRECT ledger entry and verified against that same source, do not manufacture a replacement quotation. Remove the quotation marks and do not claim that the altered wording is a direct quote. The evidence gate must still independently validate the remaining claim.
13. A quotation correction must first use an exact matching DIRECT ledger passage, copied without modification. It must never instruct the model to paraphrase as a substitute quotation or to explain the quoted passage. All original deterministic checks must run again.
14. The final article writer must never invent, reconstruct, or compose a quotation. It may use only a complete exact passage copied from the matching DIRECT ledger entry.
15. The repair stage must never create a new direct quotation. If it changes, corrects, shortens, expands, or paraphrases wording that was previously quoted, that wording must no longer be presented as a direct quotation. Remove the quotation marks; do not keep or add quotation marks around repaired wording.
16. Exact original quotations may retain quotation marks only when their wording remains completely unchanged and they still match the same source's DIRECT ledger entry. Removing quotation marks does not make a claim approved: the unquoted wording must still pass the full evidence audit.
""".strip()
