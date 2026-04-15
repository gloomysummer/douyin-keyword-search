#!/usr/bin/env python3
import argparse
import json
import sys
from typing import Any

import requests


def main() -> int:
    parser = argparse.ArgumentParser(description="Query saved Douyin search results safely")
    parser.add_argument("keyword", help="keyword to search in saved results")
    parser.add_argument("--base-url", default="http://localhost:8010", help="douyin service base url")
    parser.add_argument("--limit", type=int, default=20, help="max matched keyword groups")
    parser.add_argument("--json", action="store_true", help="print raw json")
    args = parser.parse_args()

    try:
        resp = requests.get(
            f"{args.base_url.rstrip('/')}/results/search",
            params={"keyword": args.keyword, "limit": args.limit},
            timeout=15,
        )
        resp.raise_for_status()
        payload: dict[str, Any] = resp.json()
    except Exception as exc:
        print(f"ERROR: query douyin saved results failed: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    groups = payload.get("data") or []
    print(f"matched_groups={payload.get('count', 0)}")
    for group in groups:
        kw = group.get("keyword", "")
        items = group.get("data") or []
        print(f"关键词: {kw} | 结果数: {len(items)}")
        for item in items[:15]:
            print(f"  {item.get('published_at', '?')} | {item.get('nickname', '?')} | {item.get('title', '?')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
