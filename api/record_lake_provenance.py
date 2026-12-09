#!/usr/bin/env python3
"""Record the Parquet lake's Checkbook page manifests as provenance (kind 'pages').

Checkbook is not a file: a fiscal year is dozens of paged API calls. The extractors
hash every page as fetched and write a MANIFEST (extractors.write_page_manifest);
this turns each manifest the lake holds into ONE source_provenance row, the owner's
2026-10-05 decision (one record per fetch, a manifest for a paged source):

    /data/<domain>/fiscal_year=<FY>/_provenance.jsonl   -> lake:<domain>/fiscal_year=<FY>
    /data/<domain>/_provenance/FY<FY>.jsonl              -> lake:<domain>/FY<FY>   (single-file domains)
    /data/district-copies/_provenance/<key>.full.jsonl   -> copy:<key>   (status 'success')
    /data/district-copies/_provenance/<key>.incremental.jsonl -> copy:<key>   (status 'incremental':
        it fetched only the changed rows, so it is history, never "the file this copy came from")
    /data/map-tiles/_provenance/<key>.full.jsonl         -> tiles:<key>  (the /map's footprints and lots)

Idempotent: a manifest already recorded (same table_name and digest) is skipped, so
the refresh scripts run it after every swap. A manifest that does not check out
(page count or digest) is refused, logged, and fails the run.

    docker run ... databook-api python record_lake_provenance.py --data /data
    python record_lake_provenance.py --data /data --dry-run      # verify only, writes nothing
"""
from __future__ import annotations

import argparse
import asyncio
import glob
import os
import re
import sys

import asyncpg

try:
    from modules import dbcreds, provenance, rawarchive
except ImportError:  # pragma: no cover - path differs between run styles
    import dbcreds, provenance, rawarchive  # type: ignore  # noqa: E401


def manifests(data: str) -> list:
    """[(table_name, path)] for every manifest under the lake root, sorted."""
    out = []
    for path in glob.glob(os.path.join(data, "*", "fiscal_year=*", "_provenance.jsonl")):
        domain, part = path.split(os.sep)[-3], path.split(os.sep)[-2]
        out.append((f"lake:{domain}/{part}", path))
    for path in glob.glob(os.path.join(data, "*", "_provenance", "FY*.jsonl")):
        domain = path.split(os.sep)[-3]
        m = re.match(r"FY(\d{4})\.jsonl$", os.path.basename(path))
        if m:
            out.append((f"lake:{domain}/FY{m.group(1)}", path))
    for path in glob.glob(os.path.join(data, "district-copies", "_provenance", "*.jsonl")):
        m = re.match(r"(.+)\.(full|incremental)\.jsonl$", os.path.basename(path))
        if m:
            out.append((f"copy:{m.group(1)}", path))
    # The /map's tiles (build_map_tiles.py): the GeoJSON each tile file was built from.
    for path in glob.glob(os.path.join(data, "map-tiles", "_provenance", "*.full.jsonl")):
        m = re.match(r"(.+)\.full\.jsonl$", os.path.basename(path))
        if m:
            out.append((f"tiles:{m.group(1)}", path))
    return sorted(out)


def status_of(body: bytes) -> str:
    """The status the loader wrote into the manifest's summary ('success' unless it
    says otherwise: an incremental district copy says 'incremental')."""
    import json
    s = json.loads(body.decode("utf-8").splitlines()[0]).get("status") or "success"
    return s if s in ("success", "incremental") else "success"


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=os.environ.get("SPENDING_DATA_BASE", "/data"))
    ap.add_argument("--dry-run", action="store_true", help="verify every manifest; write nothing")
    args = ap.parse_args()

    found = manifests(args.data)
    if not found:
        print(f"FAIL: no page manifests under {args.data}")
        return 1
    conn = None if args.dry_run else await asyncpg.connect(**dbcreds.settings({}))
    recorded = skipped = bad = 0
    try:
        if conn is not None:
            await conn.execute(provenance.DDL)
        for table, path in found:
            with open(path, "rb") as fh:
                body = fh.read()
            try:
                src = provenance.manifest_source(body, archive=False)
            except Exception as e:  # noqa: BLE001 - one bad manifest must not hide the rest
                bad += 1
                print(f"  ✗ {table}: manifest refused: {e}")
                continue
            if args.dry_run:
                print(f"  ✓ {table}: {src['pages']} pages, digest {src['sha256'][:12]}… (dry run)")
                continue
            if await conn.fetchval(
                    f"SELECT 1 FROM {provenance.TABLE} WHERE table_name = $1 AND sha256 = $2 LIMIT 1",
                    table, src["sha256"]):
                skipped += 1
                continue
            rawarchive.archive(body, src["manifest_sha256"], source_url=src["url"], kind="page-manifest",
                               digest=src["sha256"], table=table)
            import json
            rows = json.loads(body.decode("utf-8").splitlines()[0]).get("records")
            if await provenance.record(conn, table, {"source": src, "status": status_of(body), "rows": rows}):
                recorded += 1
                print(f"  + {table}: {src['pages']} pages, digest {src['sha256'][:12]}…")
            else:
                bad += 1
    finally:
        if conn is not None:
            await conn.close()
    print(f"Done: {len(found)} manifests; {recorded} recorded, {skipped} already recorded, {bad} refused")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
