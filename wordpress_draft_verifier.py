#!/usr/bin/env python3
"""Verify WordPress post records created by the article workflow without changing article generation."""
import argparse
import base64
import datetime as dt
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


LINE = re.compile(r"^WordPress (draft|future): (https?://\S+|[0-9]+)\s*$", re.MULTILINE)


def request_json(url, username, app_password):
    token = base64.b64encode(f"{username}:{app_password}".encode("utf-8")).decode("ascii")
    request = urllib.request.Request(
        url,
        headers={"Authorization": "Basic " + token, "Accept": "application/json", "User-Agent": "SaaSPricingLabOpsVerifier/1.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:500]
        raise RuntimeError(f"WordPress verification returned HTTP {exc.code}: {detail}") from exc


def verify_log(log_path, site, username, app_password, expected_status=None):
    host = urllib.parse.urlparse(site).hostname
    if host not in {"saaspricinglab.com", "www.saaspricinglab.com"}:
        raise ValueError("Refusing verification against a non-production WordPress host.")
    base = site.rstrip("/")
    log = Path(log_path).read_text(encoding="utf-8") if Path(log_path).exists() else ""
    matches = LINE.findall(log)
    report = {"verified_at": dt.datetime.now(dt.timezone.utc).isoformat(), "site": base, "found": len(matches), "verified": 0, "failed": 0, "posts": []}
    for status, reference in matches:
        if expected_status and status != expected_status:
            report["failed"] += 1
            report["posts"].append({"reference": reference, "expected_status": expected_status, "reported_status": status, "verified": False})
            continue
        if reference.isdigit():
            endpoint = f"{base}/wp-json/wp/v2/posts/{reference}?context=edit&_fields=id,slug,status,link"
            result = request_json(endpoint, username, app_password)
            candidates = [result] if isinstance(result, dict) else []
        else:
            slug = urllib.parse.unquote(urllib.parse.urlparse(reference).path.rstrip("/").split("/")[-1])
            query = urllib.parse.urlencode({"slug": slug, "status": "any", "context": "edit", "_fields": "id,slug,status,link"})
            candidates = request_json(f"{base}/wp-json/wp/v2/posts?{query}", username, app_password)
            if not isinstance(candidates, list):
                candidates = []
        matched = next((item for item in candidates if item.get("status") == status and (reference.isdigit() or item.get("slug") == slug)), None)
        item = {"reference": reference, "expected_status": status, "verified": matched is not None}
        if matched:
            item.update({"id": matched.get("id"), "slug": matched.get("slug"), "link": matched.get("link")})
            report["verified"] += 1
        else:
            report["failed"] += 1
        report["posts"].append(item)
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--log", required=True)
    parser.add_argument("--output", default="run-state/wp-verification.json")
    parser.add_argument("--expected-status", choices=("draft", "future"))
    args = parser.parse_args()
    report = verify_log(args.log, os.environ["WP_URL"], os.environ["WP_USER"], os.environ["WP_APP_PASSWORD"], args.expected_status)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + ".tmp")
    temporary.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, output)
    print(f"WordPress upload verification: {report['verified']} confirmed, {report['failed']} not confirmed, {report['found']} log entries.")
    if report["failed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
