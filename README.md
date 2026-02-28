# Community Archive Dataset Mirror

This repo is prepared to export and version Community Archive data from Supabase.

## What this does

- Exports tables to sharded `jsonl.gz` files under `data/<table>/`.
- Writes `data/manifest.json` with table-level row counts and chunk metadata.
- Tracks compressed data files with Git LFS.

## Quick start

```bash
python3 scripts/export_community_archive.py --page-size 1000
```

Optional test run (small sample):

```bash
python3 scripts/export_community_archive.py --max-rows 1000
```

## Environment overrides

```bash
export CA_URL='https://fabxmporizzqflnftavs.supabase.co'
export CA_KEY='YOUR_SUPABASE_KEY'
```

## Notes

- Full dataset export is large and will take time.
- Plain GitHub repo storage has strict size limits; use Git LFS for data shards.
