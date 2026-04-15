#!/usr/bin/env python3
import argparse
import json
import sys
import time
from typing import Any

import requests


def main() -> int:
    parser = argparse.ArgumentParser(description="Submit douyin keyword search and wait for completion")
    parser.add_argument("keyword", help="keyword to submit")
    parser.add_argument("--base-url", default="http://localhost:8010", help="douyin service base url")
    parser.add_argument("--timeout", type=int, default=180, help="max wait seconds")
    parser.add_argument("--interval", type=float, default=2.0, help="poll interval seconds")
    parser.add_argument("--json", action="store_true", help="print raw task json")
    args = parser.parse_args()

    base = args.base_url.rstrip("/")
    try:
        resp = requests.post(
            f"{base}/search",
            json={"keyword": args.keyword},
            timeout=15,
        )
        resp.raise_for_status()
        submit_payload: dict[str, Any] = resp.json()
        request_id = submit_payload["request_id"]
    except Exception as exc:
        print(f"ERROR: submit douyin task failed: {exc}", file=sys.stderr)
        return 1

    deadline = time.time() + args.timeout
    last_payload: dict[str, Any] | None = None
    while time.time() < deadline:
        try:
            resp = requests.get(f"{base}/task/{request_id}", timeout=15)
            resp.raise_for_status()
            last_payload = resp.json()
        except Exception as exc:
            print(f"ERROR: poll douyin task failed: {exc}", file=sys.stderr)
            return 1

        status = last_payload.get("status")
        if status in {"completed", "failed"}:
            break
        time.sleep(args.interval)

    if last_payload is None:
        print("ERROR: no task payload received", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(last_payload, ensure_ascii=False, indent=2))
    else:
        result = last_payload.get("result") or {}
        items = result.get("data") or []
        print(f"request_id={request_id}")
        print(f"status={last_payload.get('status')}")
        print(f"keyword={last_payload.get('keyword')}")
        print(f"count={len(items)}")
        for item in items[:15]:
            print(f"  {item.get('published_at', '?')} | {item.get('nickname', '?')} | {item.get('title', '?')}")

    return 0 if last_payload.get("status") == "completed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
