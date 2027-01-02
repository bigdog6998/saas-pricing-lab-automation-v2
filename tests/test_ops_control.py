import json
import tempfile
import unittest
from pathlib import Path

import ops_control


class OpsControlTests(unittest.TestCase):
    def test_preflight_accepts_main_site_only_with_credentials_and_draft_mode(self):
        result = ops_control.preflight("https://saaspricinglab.com", "user", "password", "key")
        self.assertEqual(result["mode"], "draft-only")

    def test_preflight_rejects_staging_and_unknown_hosts(self):
        for site in ("https://staging.saaspricinglab.com", "https://example.com", ""):
            with self.subTest(site=site), self.assertRaises(ValueError):
                ops_control.preflight(site, "user", "password", "key")

    def test_preflight_rejects_non_https_and_credential_bearing_urls(self):
        for site in ("http://saaspricinglab.com", "https://user:pass@saaspricinglab.com"):
            with self.subTest(site=site), self.assertRaises(ValueError):
                ops_control.preflight(site, "user", "password", "key")

    def test_preflight_rejects_missing_credentials(self):
        with self.assertRaisesRegex(ValueError, "credentials"):
            ops_control.preflight("https://saaspricinglab.com", "user", "", "key")

    def test_preflight_rejects_scheduling_and_publishing(self):
        with self.assertRaisesRegex(ValueError, "Scheduling"):
            ops_control.preflight("https://saaspricinglab.com", "u", "p", "k", scheduling="true")
        with self.assertRaisesRegex(ValueError, "Publishing"):
            ops_control.preflight("https://saaspricinglab.com", "u", "p", "k", publishing="true")

    def test_report_separates_batch_counts_from_verified_wordpress_posts(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            log = root / "production.log"
            log.write_text(
                "WordPress draft: 101\nFinished. Created 2; skipped 3.\n"
                "WordPress draft: https://saaspricinglab.com/example/\nFinished. Created 1; skipped 4.\n",
                encoding="utf-8",
            )
            checkpoint = root / "checkpoint.json"
            checkpoint.write_text(json.dumps({"completed_batches": 2, "failed_batches": 1, "phase": "batch_failed", "last_batch": 3, "last_completed_batch": 2, "outcome": "exit 1", "run_id": "run-xyz"}), encoding="utf-8")
            verification = root / "verification.json"
            verification.write_text(json.dumps({"verified": 2, "failed": 0}), encoding="utf-8")
            ledger = root / "ledger.json"
            ledger.write_text(json.dumps({"version": 1, "records": [{}, {}, {}]}), encoding="utf-8")
            report = ops_control.make_report(log, checkpoint, verification, ledger)
            self.assertEqual(report["created_reported"], 3)
            self.assertEqual(report["skipped_reported"], 7)
            self.assertEqual(report["wordpress_log_confirmations"], 2)
            self.assertEqual(report["wordpress_verified"], 2)
            self.assertEqual(report["completed_batches"], 2)
            self.assertEqual(report["failed_batches"], 1)
            self.assertEqual(report["last_checkpoint_phase"], "batch_failed")
            self.assertEqual(report["last_checkpoint_batch"], 3)
            self.assertEqual(report["last_completed_campaign_batch"], 2)
            self.assertEqual(report["run_id"], "run-xyz")
            self.assertEqual(report["topic_ledger_records"], 3)
            self.assertIsNone(report["gemini_usage"]["dollar_cost"])

    def test_report_aggregates_provider_reported_gemini_tokens(self):
        import os
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            usage_dir = root / "run-state"
            usage_dir.mkdir()
            usage = usage_dir / "gemini-usage.jsonl"
            usage.write_text(
                json.dumps({"usage_metadata_available": True, "prompt_tokens": 100, "candidate_tokens": 40, "total_tokens": 140}) + "\n" +
                json.dumps({"usage_metadata_available": True, "prompt_tokens": 60, "candidate_tokens": 20, "total_tokens": 80}) + "\n" +
                "not-json\n",
                encoding="utf-8",
            )
            old_cwd = Path.cwd()
            try:
                os.chdir(root)
                report = ops_control.make_report(root / "missing.log")
            finally:
                os.chdir(old_cwd)
            self.assertEqual(report["gemini_usage"]["calls_recorded"], 2)
            self.assertEqual(report["gemini_usage"]["prompt_tokens"], 160)
            self.assertEqual(report["gemini_usage"]["candidate_tokens"], 60)
            self.assertEqual(report["gemini_usage"]["total_tokens"], 220)
            self.assertIsNone(report["gemini_usage"]["dollar_cost"])

    def test_report_includes_storage_warning_threshold(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = root / "archive"
            archive.mkdir()
            archive_file = archive / "large.jsonl.gz"
            with archive_file.open("wb") as handle:
                handle.truncate(100 * 1024 * 1024)
            report = ops_control.make_report(root / "missing.log", archive_dir=archive)
            self.assertTrue(report["storage_warning"])
            self.assertEqual(report["archive_bytes"], 100 * 1024 * 1024)
            self.assertEqual(report["storage_warning_threshold_bytes"], 100 * 1024 * 1024)

    def test_archive_backup_rejects_corrupt_gzip(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "topic-history"
            source.mkdir()
            (source / "broken.jsonl.gz").write_bytes(b"not a gzip file")
            with self.assertRaises(Exception):
                ops_control.backup_archive(source, root / "backup")

    def test_archive_backup_is_byte_verified_and_repeatable(self):
        import gzip
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "topic-history"
            source.mkdir()
            with gzip.open(source / "2027-01.jsonl.gz", "wt", encoding="utf-8") as f:
                f.write('{"topic":"test"}\n')
            destination = root / "backup"
            result = ops_control.backup_archive(source, destination)
            self.assertEqual(result["files"], 1)
            self.assertEqual((source / "2027-01.jsonl.gz").read_bytes(),
                             (destination / "2027-01.jsonl.gz").read_bytes())


if __name__ == "__main__":
    unittest.main()
