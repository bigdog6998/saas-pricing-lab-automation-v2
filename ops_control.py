#!/usr/bin/env python3
"""Infrastructure-only safety, backup, telemetry and reporting helpers."""
import argparse
import datetime as dt
import gzip
import json
import os
import re
import shutil
from pathlib import Path
from urllib.parse import urlparse

PRODUCTION_HOSTS = {"saaspricinglab.com", "www.saaspricinglab.com"}
FINISHED = re.compile(r"Finished\. Created (\d+); skipped (\d+)\.")
DRAFT_LINE = re.compile(r"^WordPress draft: (https?://\S+|[0-9]+)\s*$", re.MULTILINE)


def preflight(site, username, password, api_key, scheduling="false", publishing="false"):
    parsed = urlparse(site or "")
    host = parsed.hostname
    if parsed.scheme != "https" or parsed.username or parsed.password:
        raise ValueError("Refusing to run: WP_URL must be a clean HTTPS production URL.")
    if host not in PRODUCTION_HOSTS:
        raise ValueError("Refusing to run: WP_URL must be the main SaaS Pricing Lab production domain.")
    if not all((username, password, api_key)):
        raise ValueError("Required credentials are missing; no article generation was started.")
    if str(scheduling).strip().lower() in {"1", "true", "yes", "on"}:
        raise ValueError("Scheduling is disabled by the infrastructure safety policy.")
    if str(publishing).strip().lower() in {"1", "true", "yes", "on"}:
        raise ValueError("Publishing is disabled by the infrastructure safety policy.")
    return {"site": "https://" + host, "mode": "draft-only", "credentials_present": True}


def make_report(log_path, checkpoint_path=None, verification_path=None, ledger_path=None, archive_dir=None):
    log = Path(log_path).read_text(encoding="utf-8") if Path(log_path).exists() else ""
    batches = [{"created": int(a), "skipped": int(b)} for a, b in FINISHED.findall(log)]
    checkpoint = json.loads(Path(checkpoint_path).read_text(encoding="utf-8")) if checkpoint_path and Path(checkpoint_path).exists() else {}
    verification = json.loads(Path(verification_path).read_text(encoding="utf-8")) if verification_path and Path(verification_path).exists() else {}
    ledger_records = None
    if ledger_path and Path(ledger_path).exists():
        ledger_records = len(json.loads(Path(ledger_path).read_text(encoding="utf-8")).get("records", []))
    archive_bytes = None
    if archive_dir and Path(archive_dir).exists():
        archive_bytes = sum(p.stat().st_size for p in Path(archive_dir).rglob("*.jsonl.gz"))
    storage_warning = archive_bytes is not None and archive_bytes >= 100 * 1024 * 1024
    usage_path = Path("run-state/gemini-usage.jsonl")
    usage_records = []
    if usage_path.exists():
        for line in usage_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    item = json.loads(line)
                    if isinstance(item, dict):
                        usage_records.append(item)
                except json.JSONDecodeError:
                    continue
    usage_available = [item for item in usage_records if item.get("usage_metadata_available")]
    def token_sum(field):
        return sum(int(item.get(field) or 0) for item in usage_available)
    return {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "mode": "draft-only",
        "batches_reported": len(batches),
        "batch_results": batches,
        "created_reported": sum(x["created"] for x in batches),
        "skipped_reported": sum(x["skipped"] for x in batches),
        "wordpress_log_confirmations": len(DRAFT_LINE.findall(log)),
        "wordpress_verified": int(verification.get("verified", 0)),
        "wordpress_unverified": int(verification.get("failed", 0)),
        "wordpress_verification_available": bool(verification),
        "completed_batches": int(checkpoint.get("completed_batches", 0)),
        "failed_batches": int(checkpoint.get("failed_batches", 0)),
        "last_checkpoint_phase": checkpoint.get("phase"),
        "last_checkpoint_batch": checkpoint.get("last_batch"),
        "last_completed_campaign_batch": int(checkpoint.get("last_completed_batch", 0)),
        "last_checkpoint_outcome": checkpoint.get("outcome"),
        "run_id": checkpoint.get("run_id"),
        "topic_ledger_records": ledger_records,
        "archive_bytes": archive_bytes,
        "storage_warning": storage_warning,
        "storage_warning_threshold_bytes": 100 * 1024 * 1024,
        "gemini_usage": {
            "calls_recorded": len(usage_records),
            "calls_with_provider_usage": len(usage_available),
            "prompt_tokens": token_sum("prompt_tokens"),
            "candidate_tokens": token_sum("candidate_tokens"),
            "total_tokens": token_sum("total_tokens"),
            "dollar_cost": None,
            "cost_note": "Token usage is provider-reported; dollar cost is not estimated without a verified model price schedule.",
        },
    }


def backup_archive(archive_dir, backup_dir):
    source = Path(archive_dir)
    target = Path(backup_dir)
    target.mkdir(parents=True, exist_ok=True)
    if not source.exists():
        return {"files": 0, "bytes": 0}
    files = sorted(source.rglob("*.jsonl.gz"))
    copied = 0
    for item in files:
        relative = item.relative_to(source)
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, destination)
        # Verify the copy byte-for-byte before the artifact is considered a backup.
        if item.read_bytes() != destination.read_bytes():
            raise ValueError(f"Topic-history backup verification failed for {relative}.")
        # Also open and parse every archived JSONL record to verify the copied gzip is restorable.
        with gzip.open(destination, "rt", encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, 1):
                if line.strip() and not isinstance(json.loads(line), dict):
                    raise ValueError(f"Topic-history backup contains a non-object record: {relative}:{line_number}.")
        copied += 1
    return {"files": copied, "bytes": sum(p.stat().st_size for p in target.rglob("*.jsonl.gz"))}


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("preflight")
    p.add_argument("--site", default=os.getenv("WP_URL", ""))
    p.add_argument("--username", default=os.getenv("WP_USER", ""))
    p.add_argument("--password", default=os.getenv("WP_APP_PASSWORD", ""))
    p.add_argument("--api-key", default=os.getenv("GEMINI_API_KEY", ""))
    p.add_argument("--scheduling", default=os.getenv("ENABLE_SCHEDULING", "false"))
    p.add_argument("--publishing", default=os.getenv("ALLOW_AUTOPUBLISH", "false"))
    r = sub.add_parser("report")
    r.add_argument("--log", default="run-state/production.log")
    r.add_argument("--checkpoint", default="run-state/checkpoint.json")
    r.add_argument("--verification", default="run-state/wp-verification.json")
    r.add_argument("--ledger", default="duplicate-index/topic-ledger.json")
    r.add_argument("--archive", default="topic-history")
    r.add_argument("--output", default="run-state/run-report.json")
    a = sub.add_parser("backup")
    a.add_argument("--archive", default="topic-history")
    a.add_argument("--destination", default="run-state/topic-history-backup")
    args = parser.parse_args()
    if args.command == "preflight":
        result = preflight(args.site, args.username, args.password, args.api_key, args.scheduling, args.publishing)
        print("Infrastructure preflight passed: production host verified; credentials present; draft-only mode.")
    elif args.command == "report":
        report = make_report(args.log, args.checkpoint, args.verification, args.ledger, args.archive)
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        temporary = output.with_name(output.name + ".tmp")
        temporary.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, output)
        print(json.dumps(report, indent=2))
        if report["storage_warning"]:
            print("WARNING: compressed topic-history archive has reached the 100 MiB monitoring threshold.")
        if report["wordpress_unverified"]:
            raise SystemExit(1)
    else:
        print(json.dumps(backup_archive(args.archive, args.destination), sort_keys=True))


if __name__ == "__main__":
    main()
