"""Build Databook's school register: the `school_register` table (owner, 2026-11-30; modules/schoolregister).

    python build_school_register.py            # dry run: fetches, matches, prints the counts, writes nothing
    python build_school_register.py --apply

One row per current school (DBN, from DOE's newest School Quality Reports), placed on its building (DOE
Building Space Usage) at the Facilities Database's address and point. It replaces the 2019-20 School
Locations file as the school pages' source. scripts/map-tiles-refresh.sh runs it monthly, after the SCA
building locations: its sources change yearly (Quality Reports in spring, Space Usage in January, FacDB in
July), so a month is the most a new school waits.

⚠ EVERY FETCH IS RECORDED: the shared Socrata client keeps a page manifest of the exact bytes (each page
archived to R2 by its hash), saved beside the map tiles' under _provenance/, which record_lake_provenance.py
turns into one provenance record per source.
⚠ A SOURCE THAT RETURNS NOTHING, OR A RESULT UNDER THE FLOORS, FAILS THE RUN and the table is left as it
was: a short register would silently take schools off their pages.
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
from modules import dbcreds, maptiles as mt, scamap, schoolregister as sr  # noqa: E402
from refresh_district_copies import Socrata, _pagelog, _save_manifest  # noqa: E402

try:
    from config import Config
except ImportError:  # pragma: no cover
    Config = None

PAGE = 50_000
# Measured 2026-11-30: 1,874 schools in report year 2025, 1,863 placed (99.4%), 1,871 FacDB rows. Under a
# floor, a source has come back short or changed shape: refuse rather than shrink the register.
MIN_SCHOOLS = 1_500
MIN_PLACED_SHARE = 0.9
MIN_FACDB = 1_500

# The building files' fields beyond code, address and point: the BIN and BBL that find a FacDB row.
BUILDING_EXTRA = {"active": ["bin", "bbl"], "state_aid": ["bin", "bbl"], "locations_2019": ["borough_block_lot"]}


def _url(sid: str) -> str:
    return f"https://data.cityofnewyork.us/resource/{sid}.json"


async def _fetch(api, key: str, sid: str, params: dict, base: str, apply: bool, paged: bool) -> list:
    """Every row a query returns, paged by Socrata's own id when `paged` (a grouped query is one page and
    must come back under PAGE rows, or the run fails rather than keep a cut list)."""
    log = _pagelog() if apply else None
    api.log = log
    rows, last = [], None
    try:
        while True:
            p = dict(params, **{"$limit": str(PAGE)})
            if paged:
                p["$select"] = ":id, " + p["$select"]
                p["$order"] = ":id"
                if last:
                    p["$where"] = f"({p['$where']}) AND :id > '{last}'" if p.get("$where") else f":id > '{last}'"
            page = await api.get(_url(sid), p)
            if not page:
                break
            rows.extend(page)
            if not paged:
                if len(page) >= PAGE:
                    raise RuntimeError(f"{key} ({sid}): a grouped query returned {len(page):,} rows, the page size")
                break
            last = page[-1].get(":id")
            if len(page) < PAGE or not last:
                break
    finally:
        api.log = None
    if not rows:
        raise RuntimeError(f"{key} ({sid}): no rows")
    if apply:
        _save_manifest(base, f"school-register-{key}", log, "full", len(rows), source_rows=len(rows))
    print(f"  {key:15s} {sid}: {len(rows):,} rows", flush=True)
    return rows


async def _newest(api, sid: str, col: str) -> str:
    out = await api.get(_url(sid), {"$select": f"max({col}) AS v"})
    v = (out or [{}])[0].get("v")
    if not v:
        raise RuntimeError(f"{sid}: no {col}")
    return v


async def fetch_all(api, base: str, apply: bool) -> dict:
    qr_key, qr_sid = sr.QUALITY_REPORTS
    year = await _newest(api, qr_sid, "report_year")
    cols = "dbn, school_name, report_type, school_type, report_year"
    qr = await _fetch(api, qr_key, qr_sid, {"$select": cols, "$group": cols, "$where": f"report_year = '{year}'",
                                            "$order": "dbn"}, base, apply, paged=False)

    su_key, su_sid = sr.SPACE_USAGE
    snap = await _newest(api, su_sid, "data_as_of")
    su = await _fetch(api, su_key, su_sid, {"$select": "bldg_id, org_code, data_as_of, count(*) AS rooms",
                                            "$group": "bldg_id, org_code, data_as_of",
                                            "$where": f"data_as_of = '{snap}'", "$order": "bldg_id, org_code"},
                      base, apply, paged=False)

    fd_key, fd_sid = sr.FACDB
    fd = await _fetch(api, fd_key, fd_sid, {
        "$select": "uid, facname, address, zipcode, bin, bbl, latitude, longitude, borocode, schooldist, "
                   "capacity, factype, nta2020, cd, council, datasource",
        "$where": f"datasource = '{sr.FACDB_DATASOURCE}'"}, base, apply, paged=True)

    buildings = {}
    for key, sid, code_f, addr_f in scamap.SOURCES:
        fields = ", ".join([code_f, addr_f, "latitude", "longitude"] + BUILDING_EXTRA.get(key, []))
        buildings[key] = await _fetch(api, f"bldg-{key}", sid, {
            "$select": fields, "$where": f"{code_f} IS NOT NULL AND latitude IS NOT NULL"}, base, apply, paged=True)
    # The 2019-20 file's SCHOOLS, for the pages of codes no longer listed (schoolregister.former): never a
    # current school's source.
    loc = await _fetch(api, "locations_2019", "wg9x-4ke6", {
        "$select": "location_code, system_code, location_name, status_descriptions, fiscal_year",
        "$where": "location_code IS NOT NULL"}, base, apply, paged=True)
    return {"quality_reports": qr, "space_usage": su, "facdb": fd, "buildings": buildings, "locations_2019": loc}


def build(src: dict) -> tuple[list, dict, dict]:
    """The register's rows, their counts and what they were built from. Pure: tests feed it rows."""
    schools, year = sr.current_schools(src["quality_reports"])
    org_bldgs, snap = sr.buildings_by_org(src["space_usage"])
    places = sr.building_places(src["buildings"], scamap.SOURCES)
    facdb = sr.facdb_rows(src["facdb"])
    rows, counts = sr.match(schools, org_bldgs, places, facdb)
    return rows, counts, {"report_year": year, "space_as_of": snap, "buildings_located": len(places)}


def refusal(counts: dict) -> str | None:
    """Why this result must not replace the table, or None."""
    if counts.get("schools", 0) < MIN_SCHOOLS:
        return f"only {counts.get('schools', 0):,} schools (< {MIN_SCHOOLS:,})"
    if counts.get("facdb_rows", 0) < MIN_FACDB:
        return f"only {counts.get('facdb_rows', 0):,} Facilities Database school rows (< {MIN_FACDB:,})"
    share = counts.get("placed", 0) / counts["schools"]
    if share < MIN_PLACED_SHARE:
        return f"only {share:.0%} of schools placed (< {MIN_PLACED_SHARE:.0%})"
    return None


async def _old(conn, table: str, cols: str) -> list:
    """The previous build's rows, or [] on the first build (the table does not exist yet)."""
    if not await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", table):
        return []
    return [dict(r) for r in await conn.fetch(f"SELECT {cols} FROM {table}")]


async def write(conn, rows: list, meta: dict, locations_2019: list) -> int:
    """Swap in the register and its no-longer-listed rows together; returns how many former rows."""
    from datetime import date

    import data_scheduler
    cols = [c for c, _t in sr.COLUMNS] + ["report_year", "space_as_of"]
    snap = date.fromisoformat(meta["space_as_of"]) if meta.get("space_as_of") else None
    nxt = f"{sr.TABLE}_next"
    fcols = [c for c, _t in sr.FORMER_COLUMNS]
    fnxt = f"{sr.FORMER_TABLE}_next"
    async with conn.transaction():
        former = sr.former([r["location_code"] for r in rows], locations_2019,
                           await _old(conn, sr.TABLE, "location_code, dbn, name, report_year"),
                           await _old(conn, sr.FORMER_TABLE, ", ".join(fcols)))
        await conn.execute(f"DROP TABLE IF EXISTS {fnxt}")
        await conn.execute(sr.former_create_sql(fnxt))
        await conn.copy_records_to_table(fnxt, columns=fcols, records=[tuple(f[c] for c in fcols) for f in former])
        await conn.execute(f"DROP TABLE IF EXISTS {sr.FORMER_TABLE}")
        await conn.execute(f"ALTER TABLE {fnxt} RENAME TO {sr.FORMER_TABLE}")
        await conn.execute(f"DROP TABLE IF EXISTS {nxt}")
        await conn.execute(sr.create_sql(nxt))
        await conn.copy_records_to_table(
            nxt, columns=cols,
            records=[tuple(r[c] for c in cols[:-2]) + (meta["report_year"], snap) for r in rows])
        await conn.execute(f"DROP TABLE IF EXISTS {sr.TABLE}")
        await conn.execute(f"ALTER TABLE {nxt} RENAME TO {sr.TABLE}")
        # its key indexes keep their _next names (Postgres picks a free name each run); nothing reads them by name
    # The declared indexes (data_scheduler.TABLE_INDEXES, searchindexes) — the one place they live.
    failed = await data_scheduler.recreate_table_indexes(conn, sr.TABLE)
    if failed:
        raise RuntimeError(f"indexes not created: {failed}")
    return len(former)


async def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    base = mt.tiles_dir()
    print(f"school register: {'APPLY' if a.apply else 'DRY RUN'}", flush=True)
    api = Socrata()
    try:
        src = await fetch_all(api, base, a.apply)
    finally:
        await api.close()
    rows, counts, meta = build(src)
    print(f"  report year {meta['report_year']}, Space Usage as of {meta['space_as_of']}, "
          f"{meta['buildings_located']:,} building codes located", flush=True)
    gone = sr.former([r["location_code"] for r in rows], src["locations_2019"], [], [])
    print(f"  no longer listed (from the 2019-20 file alone; a build adds the previous register's) {len(gone):,}",
          flush=True)
    for k in ("schools", "placed", "with_facdb", sr.PLACE_FACDB_BUILDING, sr.PLACE_FACDB_NAME, sr.PLACE_BUILDING,
              sr.UNPLACED_NO_BUILDING, sr.UNPLACED_BUILDING_UNLOCATED, "facdb_rows", "facdb_unmatched"):
        print(f"  {k:20s} {counts.get(k, 0):6,d}", flush=True)
    why = refusal(counts)
    if why:
        print(f"FAIL: {why}; the table is left as it was")
        return 1
    if not a.apply:
        print("  dry run: nothing written")
        return 0
    cfg = getattr(Config, "db", {}) if Config else {}
    conn = await asyncpg.connect(**dbcreds.settings(cfg))
    try:
        n_former = await write(conn, rows, meta, src["locations_2019"])
    finally:
        await conn.close()
    print(f"  ✓ {sr.TABLE}: {len(rows):,} rows swapped in; {sr.FORMER_TABLE}: {n_former:,} no longer listed")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    except RuntimeError as e:
        print(f"FAIL: {e}", flush=True)
        sys.exit(1)
