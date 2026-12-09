"""Give every SCA building code a point: the `sca_building_location` table (owner, 2026-11-18).

    python build_sca_building_locations.py            # dry run: fetches, counts, writes nothing
    python build_sca_building_locations.py --apply

The Capital Planning map (/map/capital-planning) places each School Construction Authority project at its
building, but SCA's schedules file (2xh6-psuq) carries only the building CODE. This fetches the City's
three files that pair a code with coordinates (modules/scamap.SOURCES, best first), keeps one point per
code, and swaps the table in whole. scripts/map-tiles-refresh.sh runs it monthly with the map's tiles.

⚠ EVERY FETCH IS RECORDED: the shared Socrata client (retries, page manifests of the exact bytes) and a
manifest per source under the map tiles' _provenance/, which record_lake_provenance.py records.
⚠ A SOURCE THAT RETURNS NOTHING FAILS THE RUN and the table is left as it was: a short table would
silently drop buildings off the map. So does a result placing fewer than MIN_BUILDINGS codes.
⚠ DRY RUN TOUCHES NOTHING: no table, no file.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys

import asyncpg

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "modules"))
from modules import dbcreds, maptiles as mt, scamap  # noqa: E402
from refresh_district_copies import Socrata, _pagelog, _save_manifest  # noqa: E402

try:
    from config import Config
except ImportError:  # pragma: no cover
    Config = None

PAGE = 50_000
# Measured 2026-11-18: the three sources place 1,560 codes, among them 1,331 of the 1,456 the schedules
# use (91%). Under MIN_BUILDINGS, a source has come back short: refuse rather than shrink the map.
MIN_BUILDINGS = 1_000


async def fetch(api, key: str, sid: str, code_f: str, addr_f: str, base: str, apply: bool) -> list:
    """Every row of one source that has a code and coordinates, paged by Socrata's own id."""
    url = f"https://data.cityofnewyork.us/resource/{sid}.json"
    fields = ":id, " + ", ".join([code_f, addr_f, "latitude", "longitude"])
    log = _pagelog() if apply else None
    api.log = log
    rows, last = [], None
    try:
        while True:
            p = {"$select": fields, "$where": f"{code_f} IS NOT NULL AND latitude IS NOT NULL", "$order": ":id",
                 "$limit": str(PAGE)}
            if last:
                p["$where"] += f" AND :id > '{last}'"
            page = await api.get(url, p)
            if not page:
                break
            rows.extend(page)
            last = page[-1].get(":id")
            if len(page) < PAGE or not last:
                break
    finally:
        api.log = None
    if not rows:
        raise RuntimeError(f"{key} ({sid}): no rows with a building code and coordinates")
    if apply:
        _save_manifest(base, f"sca-locations-{key}", log, "full", len(rows), source_rows=len(rows))
    print(f"  {key:15s} {sid}: {len(rows):,} rows", flush=True)
    return rows


async def write(conn, placed: dict):
    async with conn.transaction():
        await conn.execute(f"DROP TABLE IF EXISTS {scamap.TABLE}_next")
        await conn.execute(f"""
            CREATE TABLE {scamap.TABLE}_next (
                bldg     text PRIMARY KEY,
                lng      double precision NOT NULL,
                lat      double precision NOT NULL,
                address  text,
                source   text NOT NULL,
                built_at timestamptz NOT NULL DEFAULT now()
            )
        """)
        await conn.copy_records_to_table(
            f"{scamap.TABLE}_next", columns=["bldg", "lng", "lat", "address", "source"],
            records=[(c, v["lng"], v["lat"], v["address"], v["source"]) for c, v in sorted(placed.items())])
        await conn.execute(f"DROP TABLE IF EXISTS {scamap.TABLE}")
        await conn.execute(f"ALTER TABLE {scamap.TABLE}_next RENAME TO {scamap.TABLE}")
        # the PRIMARY KEY's index serves the one join (bldg); the MCP role never reads this table


async def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    base = mt.tiles_dir()
    print(f"sca building locations: {'APPLY' if a.apply else 'DRY RUN'}", flush=True)
    api = Socrata()
    try:
        by_source = {}
        for key, sid, code_f, addr_f in scamap.SOURCES:
            by_source[key] = await fetch(api, key, sid, code_f, addr_f, base, a.apply)
    finally:
        await api.close()
    placed = scamap.merge(by_source)
    for key, _sid, _c, _a in scamap.SOURCES:
        print(f"  placed by {key:15s} {sum(1 for v in placed.values() if v['source'] == key):5,d}", flush=True)
    print(f"  {len(placed):,} building codes placed", flush=True)
    if len(placed) < MIN_BUILDINGS:
        print(f"FAIL: only {len(placed):,} codes placed (< {MIN_BUILDINGS:,}); the table is left as it was")
        return 1
    if not a.apply:
        print("  dry run: nothing written")
        return 0
    cfg = getattr(Config, "db", {}) if Config else {}
    conn = await asyncpg.connect(**dbcreds.settings(cfg))
    try:
        await write(conn, placed)
    finally:
        await conn.close()
    print(f"  ✓ {scamap.TABLE}: {len(placed):,} rows swapped in")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    except RuntimeError as e:
        print(f"FAIL: {e}", flush=True)
        sys.exit(1)
