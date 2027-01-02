import gzip
import json
import tempfile
import unittest
from pathlib import Path

import topic_history_store


class TopicHistoryStoreTests(unittest.TestCase):
    def test_round_trip_uses_monthly_compressed_shards(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ledger = root / "topic-ledger.json"
            archive = root / "topic-history"
            records = [
                {"topic": "Usage metering", "status": "reserved", "recorded_at": "2027-01-02T12:00:00+00:00"},
                {"topic": "Renewal clauses", "status": "rejected", "recorded_at": "2027-02-03T12:00:00+00:00"},
            ]
            ledger.write_text(json.dumps({"version": 1, "records": records}), encoding="utf-8")
            topic_history_store.export_history(str(ledger), str(archive))
            self.assertTrue((archive / "2027-01.jsonl.gz").is_file())
            self.assertTrue((archive / "2027-02.jsonl.gz").is_file())
            self.assertLess((archive / "2027-01.jsonl.gz").stat().st_size, 300)
            restored = root / "restored.json"
            topic_history_store.import_history(str(archive), str(restored))
            self.assertEqual(json.loads(restored.read_text(encoding="utf-8"))["records"], records)

    def test_import_deduplicates_identical_records(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = root / "archive"
            archive.mkdir()
            item = {"topic": "API metering", "status": "rejected", "recorded_at": "2027-01-01T00:00:00+00:00"}
            with gzip.open(archive / "2027-01.jsonl.gz", "wt", encoding="utf-8") as handle:
                handle.write(json.dumps(item) + "\n")
                handle.write(json.dumps(item) + "\n")
            ledger = root / "ledger.json"
            topic_history_store.import_history(str(archive), str(ledger))
            self.assertEqual(len(json.loads(ledger.read_text(encoding="utf-8"))["records"]), 1)


    def test_import_finds_shards_in_branch_archive_subdirectory(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            nested = root / "topic-history"
            nested.mkdir()
            item = {"topic": "Seat-based pricing", "status": "reserved", "recorded_at": "2027-01-02T00:00:00+00:00"}
            with gzip.open(nested / "2027-01.jsonl.gz", "wt", encoding="utf-8") as handle:
                handle.write(json.dumps(item) + "\\n")
            ledger = root / "ledger.json"
            topic_history_store.import_history(str(root), str(ledger))
            self.assertEqual(json.loads(ledger.read_text(encoding="utf-8"))["records"], [item])

    def test_export_fails_closed_on_invalid_ledger(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ledger = root / "ledger.json"
            ledger.write_text('{"version":99,"records":[]}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "invalid"):
                topic_history_store.export_history(str(ledger), str(root / "archive"))


if __name__ == "__main__":
    unittest.main()
