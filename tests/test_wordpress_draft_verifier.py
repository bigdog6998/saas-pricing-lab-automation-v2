import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

import wordpress_draft_verifier


class WordPressDraftVerifierTests(unittest.TestCase):
    def test_rejects_non_production_host_before_request(self):
        with tempfile.TemporaryDirectory() as temp:
            log = Path(temp) / "log.txt"
            log.write_text("", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "non-production"):
                wordpress_draft_verifier.verify_log(str(log), "https://staging.saaspricinglab.com", "user", "password")

    def test_no_post_lines_returns_zero_without_network(self):
        with tempfile.TemporaryDirectory() as temp:
            log = Path(temp) / "log.txt"
            log.write_text("Finished. Created 0; skipped 1.\n", encoding="utf-8")
            report = wordpress_draft_verifier.verify_log(str(log), "https://saaspricinglab.com", "user", "password")
            self.assertEqual(report["found"], 0)
            self.assertEqual(report["verified"], 0)
            self.assertEqual(report["failed"], 0)


    def test_verifies_logged_draft_slug_against_wordpress_response(self):
        with tempfile.TemporaryDirectory() as temp:
            log = Path(temp) / "log.txt"
            log.write_text("WordPress draft: https://saaspricinglab.com/sample-pricing-review/\\n", encoding="utf-8")
            response = [{"id": 42, "slug": "sample-pricing-review", "status": "draft", "link": "https://saaspricinglab.com/sample-pricing-review/"}]
            with patch.object(wordpress_draft_verifier, "request_json", return_value=response):
                report = wordpress_draft_verifier.verify_log(str(log), "https://saaspricinglab.com", "user", "password")
            self.assertEqual(report["verified"], 1)
            self.assertEqual(report["failed"], 0)
            self.assertEqual(report["posts"][0]["id"], 42)


if __name__ == "__main__":
    unittest.main()
