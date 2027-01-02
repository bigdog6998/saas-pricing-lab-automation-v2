import tempfile
import unittest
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


if __name__ == "__main__":
    unittest.main()
