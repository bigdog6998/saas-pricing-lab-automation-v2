#!/usr/bin/env python3
"""Operational integrity checks and run checkpoints; deliberately independent of article generation."""
import argparse
import datetime as dt
import gzip
import json
import os
from pathlib import Path


def load_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def validate_ledger(path):
    payload = load_json(path)
    if not isinstance(payload, dict) or payload.get("version") != 1 or not isinstance(payload.get("records"), list):
        raise ValueError("Topic ledger is missing, malformed, or has an unsupported version.")
    if any(not isinstance(item, dict) for item in payload["records"]):
        raise ValueError("Topic ledger contains a non-object record.")
    return payload


def validate_archive(directory):
    root = Path(directory)
    shards = sorted(root.rglob("*.jsonl.gz")) if root.exists() else []
    count = 0
    archive_bytes = sum(shard.stat().st_size for shard in shards)
    for shard in shards:
        with gzip.open(shard, "rt", encoding="utf-8") as handle:
            for line_no, line in enumerate(handle, 1):
                if not line.strip():
                    continue
                record = json.loads(line)
                if not isinstance(record, dict):
                    raise ValueError(f"{shard}:{line_no} is not a JSON object.")
                count += 1
    return len(shards), count, archive_bytes


def verify_export(ledger_path, archive_dir):
    ledger = validate_ledger(ledger_path)
    shards, archived, archive_bytes = validate_archive(archive_dir)
    if archived != len(ledger["records"]):
        raise ValueError(f"Archive record count {archived} does not match ledger count {len(ledger['records'])}.")
    if len(ledger["records"]) and not shards:
        raise ValueError("Non-empty topic ledger produced no compressed archive shards.")
    return {"ledger_records": len(ledger["records"]), "archive_records": archived, "shards": shards, "archive_bytes": archive_bytes}


def checkpoint(path, run_id, phase, batch=0, outcome="", preserve_campaign=False):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    previous = load_json(path) if target.exists() else {}
    same_run = previous.get("run_id") == str(run_id)
    current = {
        "version": 2,
        "run_id": str(run_id),
        "updated_at": now,
        "phase": phase,
        "last_batch": int(batch),
        "last_completed_batch": int(previous.get("last_completed_batch", 0)) if (same_run or preserve_campaign) else 0,
        "outcome": outcome,
        "completed_batches": int(previous.get("completed_batches", 0)) if same_run else 0,
        "failed_batches": int(previous.get("failed_batches", 0)) if same_run else 0,
        "started_at": (previous.get("started_at") or previous.get("updated_at")) if same_run else now,
    }
    if phase == "batch_completed":
        current["completed_batches"] += 1
        current["last_completed_batch"] = max(current["last_completed_batch"], int(batch))
    elif phase == "batch_failed":
        current["failed_batches"] += 1
    temp = target.with_name(target.name + ".tmp")
    with temp.open("w", encoding="utf-8") as handle:
        json.dump(current, handle, indent=2)
        handle.write("\\n")
    os.replace(temp, target)
    return current


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    v = sub.add_parser("validate")
    v.add_argument("--ledger", required=True)
    v.add_argument("--archive", required=True)
    l = sub.add_parser("ledger-check")
    l.add_argument("--ledger", required=True)
    c = sub.add_parser("checkpoint")
    c.add_argument("--path", default="run-state/checkpoint.json")
    c.add_argument("--run-id", required=True)
    c.add_argument("--phase", required=True)
    c.add_argument("--batch", type=int, default=0)
    c.add_argument("--outcome", default="")
    c.add_argument("--preserve-campaign", action="store_true", help="Carry the previous campaign's completed-batch position into a new run.")
    args = parser.parse_args()
    if args.command == "validate":
        print(json.dumps(verify_export(args.ledger, args.archive), sort_keys=True))
    elif args.command == "ledger-check":
        payload = validate_ledger(args.ledger)
        print("Topic ledger valid: " + str(len(payload["records"])) + " records.")
    else:
        print(json.dumps(checkpoint(args.path, args.run_id, args.phase, args.batch, args.outcome, args.preserve_campaign), sort_keys=True))


if __name__ == "__main__":
    main()
