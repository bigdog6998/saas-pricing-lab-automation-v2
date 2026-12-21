"""One-request live diagnostic for Gemini's production evidence-audit path.

This is deliberately smaller than the article smoke test: one short factual
sentence, one controlled source excerpt, and one production audit request.
It does not research, write, save, or publish website content.
"""
import os

from src.evidence_assistant import audit_article_claims


TEST_URL = "https://example.com/diagnostic-pricing"
TEST_SOURCE = (
    "Diagnostic source for SaaS Pricing Lab. "
    "The Example service has a Starter plan priced at $10 per month. "
    "This sentence is synthetic test data and is not a real vendor claim."
)
TEST_ARTICLE = (
    "The Example service has a Starter plan priced at $10 per month."
)


def main():
    if not os.getenv("GEMINI_API_KEY", "").strip():
        raise RuntimeError("GEMINI_API_KEY is missing.")

    exact_evidence = "The Example service has a Starter plan priced at $10 per month."
    qualification = "Synthetic diagnostic fixture only."
    claim_evidence_map = [{
        "claim": TEST_ARTICLE,
        "source_url": TEST_URL,
        "quote": exact_evidence,
        "qualification": qualification,
        "evidence_status": "DIRECT",
    }]
    # The production auditor deliberately rebuilds the structured ledger from
    # the saved research brief and fetched sources. Keep this fixture identical
    # to that production handoff instead of supplying an untrusted map alone.
    research_text = (
        "## Claim-Level Evidence Map\n"
        f"Claim: {TEST_ARTICLE}\n"
        f"Source URL: {TEST_URL}\n"
        f"Exact quotation: {exact_evidence}\n"
        f"Qualification: {qualification}\n"
        "Evidence status: DIRECT\n"
    )
    research_record = {
        "research": research_text,
        "sources": [{
            "source_url": TEST_URL,
            "content": TEST_SOURCE,
        }],
        "claim_evidence_map": claim_evidence_map,
    }

    print("Starting one-request Gemini evidence diagnostic.")
    print("Input: 1 short sentence and 1 small synthetic source.")
    result = audit_article_claims(TEST_ARTICLE, research_record)

    print(f"Gemini model: {result.get('model', 'not reported')}")
    print(f"Sentences reviewed: {result.get('reviewed_count', 0)}")
    print(f"Supported: {result.get('supported_count', 0)}")
    print(f"Audit passed: {result.get('passed') is True}")

    if (
        result.get("passed") is not True
        or result.get("sentence_count") != 1
        or result.get("reviewed_count") != 1
        or result.get("supported_count") != 1
        or result.get("coverage_missing_count", 0) != 0
        or result.get("coverage_unexpected_count", 0) != 0
        or result.get("coverage_duplicate_count", 0) != 0
    ):
        raise RuntimeError(
            "Gemini diagnostic failed closed. "
            f"Audit errors: {result.get('errors', [])}"
        )

    print("GEMINI EVIDENCE DIAGNOSTIC PASSED.")
    print("No article was generated, saved, or published.")


if __name__ == "__main__":
    main()
