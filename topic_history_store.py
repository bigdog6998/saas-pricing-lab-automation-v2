#!/usr/bin/env python3
"""Import/export compact, monthly gzip-compressed topic-history shards."""
import argparse
import datetime as dt
import gzip
import json
import os
from pathlib import Path


def _month(record):
    value = str(record.get("recorded_at", ""))
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.strftime("%Y-%m")
    except ValueError:
        return "undated"


def import_history(directory, ledger_path):
    root = Path(directory)
    records = []
    seen = set()
    for shard in sorted(root.rglob("*.jsonl.gz")):
        with gzip.open(shard, "rt", encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, 1):
                if not line.strip():
                    continue
                item = json.loads(line)
                if not isinstance(item, dict):
                    raise ValueError(f"{shard}:{line_number} is not a JSON object")
                identity = json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                if identity not in seen:
                    seen.add(identity)
                    records.append(item)
    records.sort(key=lambda item: str(item.get("recorded_at", "")))
    target = Path(ledger_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump({"version": 1, "records": records}, handle, ensure_ascii=False, separators=(",", ":"))
    os.replace(temporary, target)
    print(f"Imported {len(records)} topic-history records from compressed monthly shards.")


def export_history(ledger_path, directory):
    with open(ledger_path, "r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if payload.get("version") != 1 or not isinstance(payload.get("records"), list):
        raise ValueError("Topic ledger is invalid; refusing to overwrite permanent history.")
    groups = {}
    for item in payload["records"]:
        if not isinstance(item, dict):
            raise ValueError("Topic ledger contains a non-object record; refusing to export.")
        groups.setdefault(_month(item), []).append(item)
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    for month, records in groups.items():
        target = root / f"{month}.jsonl.gz"
        temporary = target.with_name(target.name + ".tmp")
        with temporary.open("wb") as raw:
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=9) as compressed:
                for item in records:
                    line = json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
                    compressed.write(line.encode("utf-8"))
        os.replace(temporary, target)
    print(f"Exported {len(payload['records'])} topic-history records across {len(groups)} compressed monthly shards.")


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("import", "export"):
        command = sub.add_parser(name)
        command.add_argument("--directory", required=True)
        command.add_argument("--ledger", required=True)
    args = parser.parse_args()
    if args.command == "import":
        import_history(args.directory, args.ledger)
    else:
        export_history(args.ledger, args.directory)


if __name__ == "__main__":
    main()
