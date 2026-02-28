#!/usr/bin/env python3
import argparse
import gzip
import json
import os
import sys
import time
from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

SUPABASE_URL_DEFAULT = "https://fabxmporizzqflnftavs.supabase.co"
# Public anon key published in community-archive docs.
SUPABASE_ANON_DEFAULT = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
    "eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6ImZhYnhtcG9yaXp6cWZsbmZ0YXZzIiwicm9sZSI6"
    "ImFub24iLCJpYXQiOjE3MjIyNDQ5MTIsImV4cCI6MjAzNzgyMDkxMn0."
    "UIEJiUNkLsW28tBHmG-RQDW-I5JNlJLt62CSk9D_qG8"
)

DEFAULT_TABLES = [
    "account",
    "profile",
    "tweets",
    "likes",
    "user_mentions",
    "tweet_urls",
    "tweet_media",
    "retweets",
    "quote_tweets",
    "conversations",
    "followers",
    "following",
]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def api_get_json(
    base_url: str,
    api_key: str,
    table: str,
    *,
    offset: int,
    limit: int,
    select: str = "*",
    count_mode: Optional[str] = None,
) -> tuple[List[dict], Optional[str]]:
    params = {
        "select": select,
        "limit": str(limit),
        "offset": str(offset),
    }
    url = f"{base_url}/rest/v1/{table}?{urlencode(params)}"
    req = Request(url)
    req.add_header("apikey", api_key)
    req.add_header("Authorization", f"Bearer {api_key}")
    if count_mode:
        req.add_header("Prefer", f"count={count_mode}")

    with urlopen(req, timeout=90) as resp:
        raw = resp.read().decode("utf-8")
        rows = json.loads(raw)
        content_range = resp.headers.get("content-range")
        return rows, content_range


def estimate_row_count(base_url: str, api_key: str, table: str) -> Optional[int]:
    try:
        _, content_range = api_get_json(
            base_url,
            api_key,
            table,
            offset=0,
            limit=1,
            select="*",
            count_mode="planned",
        )
    except Exception:
        return None

    if not content_range or "/" not in content_range:
        return None
    total = content_range.split("/")[-1].strip()
    if total == "*":
        return None
    try:
        return int(total)
    except ValueError:
        return None


def write_chunk(path: str, rows: Iterable[dict]) -> int:
    count = 0
    with gzip.open(path, "wt", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False))
            f.write("\n")
            count += 1
    return count


def export_table(
    base_url: str,
    api_key: str,
    table: str,
    out_dir: str,
    page_size: int,
    sleep_secs: float,
    max_rows: Optional[int],
) -> Dict[str, object]:
    table_dir = os.path.join(out_dir, table)
    os.makedirs(table_dir, exist_ok=True)

    estimated = estimate_row_count(base_url, api_key, table)
    total_fetched = 0
    chunk_index = 0
    offset = 0
    started = utc_now()

    while True:
        if max_rows is not None and total_fetched >= max_rows:
            break

        page_limit = page_size
        if max_rows is not None:
            page_limit = min(page_limit, max_rows - total_fetched)
            if page_limit <= 0:
                break

        try:
            rows, _ = api_get_json(
                base_url,
                api_key,
                table,
                offset=offset,
                limit=page_limit,
                select="*",
                count_mode=None,
            )
        except HTTPError as e:
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(max(2.0, sleep_secs * 4))
                continue
            raise
        except URLError:
            time.sleep(max(2.0, sleep_secs * 4))
            continue

        if not rows:
            break

        chunk_index += 1
        file_name = f"{table}_{chunk_index:06d}.jsonl.gz"
        file_path = os.path.join(table_dir, file_name)
        rows_written = write_chunk(file_path, rows)
        total_fetched += rows_written
        offset += rows_written

        print(f"[{table}] chunk={chunk_index} rows={rows_written} total={total_fetched}")

        if rows_written < page_limit:
            break
        if sleep_secs > 0:
            time.sleep(sleep_secs)

    return {
        "table": table,
        "started_at": started,
        "finished_at": utc_now(),
        "estimated_rows": estimated,
        "fetched_rows": total_fetched,
        "chunks": chunk_index,
        "path": f"data/{table}",
    }


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Export Community Archive tables to gzip JSONL shards")
    p.add_argument("--base-url", default=os.getenv("CA_URL", SUPABASE_URL_DEFAULT))
    p.add_argument("--api-key", default=os.getenv("CA_KEY", SUPABASE_ANON_DEFAULT))
    p.add_argument("--out-dir", default="data")
    p.add_argument("--page-size", type=int, default=1000)
    p.add_argument("--sleep", type=float, default=0.1, help="Sleep seconds between requests")
    p.add_argument("--max-rows", type=int, default=None, help="Limit rows per table (for testing)")
    p.add_argument("--tables", nargs="*", default=DEFAULT_TABLES)
    return p.parse_args()


def main() -> int:
    args = parse_args()
    os.makedirs(args.out_dir, exist_ok=True)

    manifest = {
        "source": "community-archive",
        "base_url": args.base_url,
        "generated_at": utc_now(),
        "page_size": args.page_size,
        "tables": [],
    }

    for table in args.tables:
        info = export_table(
            args.base_url,
            args.api_key,
            table,
            args.out_dir,
            args.page_size,
            args.sleep,
            args.max_rows,
        )
        manifest["tables"].append(info)

    manifest_path = os.path.join(args.out_dir, "manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

    print(f"wrote manifest: {manifest_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
