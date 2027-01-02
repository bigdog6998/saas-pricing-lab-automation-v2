import gzip
import json
import tempfile
import unittest
from pathlib import Path

import operations_guard


class OperationsGuardTests(unittest.TestCase):
    def test_validates_ledger_and_compressed_archive(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ledger = root / "ledger.json"
            archive = root / "topic-history"
            archive.mkdir()
            records = [{"topic": "API metering"}, {"topic": "Seat limits"}]
            ledger.write_text(json.dumps({"version": 1, "records": records}), encoding="utf-8")
            with gzip.open(archive / "2027-01.jsonl.gz", "wt", encoding="utf-8") as handle:
                for item in records:
                    handle.write(json.dumps(item) + "\n")
            self.assertEqual(operations_guard.verify_export(str(ledger), str(archive)), {"ledger_records": 2, "archive_records": 2, "shards": 1, "archive_bytes": (archive / "2027-01.jsonl.gz").stat().st_size})

    def test_fails_when_archive_is_missing_records(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ledger = root / "ledger.json"
            ledger.write_text('{"version":1,"records":[{"topic":"A"}]}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "does not match"):
                operations_guard.verify_export(str(ledger), str(root / "empty"))

    def test_detects_corrupt_gzip_or_json(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = root / "archive"
            archive.mkdir()
            (archive / "broken.jsonl.gz").write_bytes(b"not gzip")
            with self.assertRaises(Exception):
                operations_guard.validate_archive(str(archive))

    def test_checkpoint_counts_completed_batches_and_recovers_same_run(self):
        with tempfile.TemporaryDirectory() as temp:
            path = str(Path(temp) / "checkpoint.json")
            operations_guard.checkpoint(path, "run-1", "started")
            result = operations_guard.checkpoint(path, "run-1", "batch_completed", 1, "success")
            result = operations_guard.checkpoint(path, "run-1", "batch_completed", 2, "success")
            self.assertEqual(result["completed_batches"], 2)
            self.assertEqual(result["last_batch"], 2)
            failed = operations_guard.checkpoint(path, "run-1", "batch_failed", 3, "exit 1")
            self.assertEqual(failed["failed_batches"], 1)

    def test_checkpoint_preserves_campaign_position_only_when_requested(self):
        with tempfile.TemporaryDirectory() as temp:
            path = str(Path(temp) / "checkpoint.json")
            operations_guard.checkpoint(path, "run-1", "started")
            operations_guard.checkpoint(path, "run-1", "batch_completed", 4)
            fresh = operations_guard.checkpoint(path, "run-2", "started")
            self.assertEqual(fresh["last_completed_batch"], 0)
            resumed = operations_guard.checkpoint(path, "run-3", "started", preserve_campaign=True)
            self.assertEqual(resumed["last_completed_batch"], 0)
            operations_guard.checkpoint(path, "run-3", "batch_completed", 5)
            resumed_again = operations_guard.checkpoint(path, "run-4", "started", preserve_campaign=True)
            self.assertEqual(resumed_again["last_completed_batch"], 5)

    def test_failed_batch_does_not_advance_resume_position(self):
        with tempfile.TemporaryDirectory() as temp:
            path = str(Path(temp) / "checkpoint.json")
            operations_guard.checkpoint(path, "run-1", "started")
            operations_guard.checkpoint(path, "run-1", "batch_completed", 1)
            result = operations_guard.checkpoint(path, "run-1", "batch_failed", 2, "exit 1")
            self.assertEqual(result["last_completed_batch"], 1)
            resumed = operations_guard.checkpoint(path, "run-2", "started", preserve_campaign=True)
            self.assertEqual(resumed["last_completed_batch"], 1)

    def test_new_run_does_not_inherit_old_batch_count(self):
        with tempfile.TemporaryDirectory() as temp:
            path = str(Path(temp) / "checkpoint.json")
            operations_guard.checkpoint(path, "run-1", "batch_completed", 4)
            result = operations_guard.checkpoint(path, "run-2", "started")
            self.assertEqual(result["completed_batches"], 0)
            self.assertEqual(result["failed_batches"], 0)


if __name__ == "__main__":
    unittest.main()
