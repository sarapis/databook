"""Which districts overlap which, and by how much: the `district_overlap` table (owner, 2026-11-12).

    python build_district_overlaps.py            # dry run: computes, prints counts, writes nothing
    python build_district_overlaps.py --apply

Every pair of shapes from two DIFFERENT boundary sets that share area (modules/districtgeo: 16 sets,
Databook's own files, read from nginx), with BOTH shares, because they answer different questions:
  share_this  = how much of THIS district lies in the other  ("Council District 33 covers 62% of it")
  share_other = how much of the OTHER lies in this one        ("the tract is 100% inside it")
A pair is kept when either share is at least MIN_SHARE: two shapes that only touch along a shared
street (a sliver from slightly different line work) are not an overlap a reader should see.

⚠ AREAS ARE MEASURED IN FEET (EPSG:2263, New York Long Island state plane), never in degrees: a
square degree is not the same area at every latitude, and the shares would drift north to south.
⚠ THE SPATIAL ENGINE IS DUCKDB, as in build_capital_geography.py: this Postgres has no PostGIS.
⚠ A shape repeated across features (a multipolygon split in the file) is unioned first, so its
share is one share, not several that add past 100%.

Map1's overlaps.json (precomputed once, 2026-03-23) kept one direction and a rounded percent.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

import asyncpg
import duckdb

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "modules"))

try:
    from modules import dbcreds, districtgeo as dg
except ImportError:  # pragma: no cover
    import dbcreds, districtgeo as dg  # type: ignore  # noqa: E401

try:
    from config import Config
except ImportError:
    Config = None

TABLE = "district_overlap"
MIN_SHARE = 0.01           # one percent of either shape: what the panel can state ("under 1%" is not an overlap)
PUBLIC_FALLBACK = "https://databook.nyc/data"


def load_shapes(db, base: str) -> dict:
    """Every set into one table `shapes(type, id, label, g, area)`, unioned by id. {code: shapes}."""
    db.execute("CREATE OR REPLACE TABLE shapes (type VARCHAR, id VARCHAR, label VARCHAR, g GEOMETRY, area DOUBLE)")
    counts = {}
    for code in dg.TYPES:
        url = dg.file_url(code, base)
        try:
            db.execute(f"CREATE OR REPLACE TABLE raw AS SELECT * FROM st_read('{url}')")
        except duckdb.Error:
            db.execute(f"CREATE OR REPLACE TABLE raw AS SELECT * FROM st_read('{dg.file_url(code, PUBLIC_FALLBACK)}')")
        cols = [r[0] for r in db.execute("DESCRIBE raw").fetchall()]
        props = [c for c in cols if c != "geom"]
        select = ", ".join('CAST("%s" AS VARCHAR)' % c for c in props)
        rows = db.execute(f"SELECT {select}, ST_AsWKB(geom) FROM raw").fetchall()
        recs = []
        for r in rows:
            p = dict(zip(props, r[:-1]))
            sid = dg.shape_id(code, p)
            if sid:
                recs.append((code, sid, dg.label(code, p), bytes(r[-1])))
        db.execute("CREATE OR REPLACE TABLE part (type VARCHAR, id VARCHAR, label VARCHAR, wkb BLOB)")
        db.executemany("INSERT INTO part VALUES (?, ?, ?, ?)", recs)
        db.execute("""
            INSERT INTO shapes
            SELECT type, id, min(label),
                   ST_Union_Agg(ST_MakeValid(ST_Transform(ST_GeomFromWKB(wkb), 'EPSG:4326', 'EPSG:2263', true))) AS g,
                   NULL
            FROM part GROUP BY type, id
        """)
        counts[code] = db.execute("SELECT count(*) FROM shapes WHERE type = ?", [code]).fetchone()[0]
    db.execute("UPDATE shapes SET area = ST_Area(g)")
    return counts


def overlaps(db) -> list:
    db.execute(f"""
        CREATE OR REPLACE TABLE pairs AS
        SELECT a.type, a.id, b.type AS other_type, b.id AS other_id, b.label AS other_label,
               ST_Area(ST_Intersection(a.g, b.g)) AS inter, a.area AS a_area, b.area AS b_area
        FROM shapes a JOIN shapes b ON a.type <> b.type AND ST_Intersects(a.g, b.g)
    """)
    return db.execute(f"""
        SELECT type, id, other_type, other_id, other_label,
               least(inter / nullif(a_area, 0), 1.0) AS share_this,
               least(inter / nullif(b_area, 0), 1.0) AS share_other
        FROM pairs
        WHERE inter > 0 AND (inter / nullif(a_area, 0) >= {MIN_SHARE} OR inter / nullif(b_area, 0) >= {MIN_SHARE})
        ORDER BY type, id, other_type, share_this DESC
    """).fetchall()


async def write(conn, rows):
    async with conn.transaction():
        await conn.execute(f"DROP TABLE IF EXISTS {TABLE}_next")
        await conn.execute(f"""
            CREATE TABLE {TABLE}_next (
                type        text NOT NULL,
                id          text NOT NULL,
                other_type  text NOT NULL,
                other_id    text NOT NULL,
                other_label text NOT NULL,
                share_this  double precision NOT NULL,
                share_other double precision NOT NULL,
                built_at    timestamptz NOT NULL DEFAULT now(),
                PRIMARY KEY (type, id, other_type, other_id)
            )
        """)
        await conn.copy_records_to_table(f"{TABLE}_next", records=rows,
                                         columns=["type", "id", "other_type", "other_id", "other_label",
                                                  "share_this", "share_other"])
        await conn.execute(f"DROP TABLE IF EXISTS {TABLE}")
        await conn.execute(f"ALTER TABLE {TABLE}_next RENAME TO {TABLE}")
        # The PRIMARY KEY's index serves the one read (type, id); it is renamed with the table.


async def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    db = duckdb.connect()
    db.execute("PRAGMA memory_limit='2GB'")
    db.execute("PRAGMA temp_directory='/tmp'")
    db.execute("INSTALL spatial; LOAD spatial;")
    counts = load_shapes(db, dg.base_url())
    for code, n in counts.items():
        print(f"  {code:10s} {n:6,d} shapes")
    empty = [c for c, n in counts.items() if n == 0]
    if empty:
        print(f"FAIL: no shapes read for {empty}")
        return 1
    rows = overlaps(db)
    print(f"  {len(rows):,} overlapping pairs (either share >= {MIN_SHARE:.1%})")
    if not rows:
        print("FAIL: no overlaps computed")
        return 1
    if not a.apply:
        print("  dry run: nothing written")
        return 0
    cfg = getattr(Config, "db", {}) if Config else {}
    conn = await asyncpg.connect(**dbcreds.settings(cfg))
    try:
        await write(conn, rows)
    finally:
        await conn.close()
    print(f"  ✓ {TABLE}: {len(rows):,} rows swapped in")
    write_tracts(rows)
    return 0


def write_tracts(rows, path: str | None = None) -> dict:
    """The census tab's tract lists, {type: {id: [GEOIDs]}}: the tracts mostly inside each district
    (census.TRACT_SHARE), for the types whose census is a selection. A file on the lake disk, because the
    district-data router reads files, never Postgres; swapped in whole."""
    from modules import census
    want = {c for c, d in dg.DEFS.items() if d.get("census") == "tracts"}
    out: dict = {}
    for t, i, ot, oid, _label, _st, so in rows:
        if t in want and ot == "ct" and so >= census.TRACT_SHARE:
            out.setdefault(t, {}).setdefault(i, []).append(oid)
    path = path or census.DISTRICT_TRACTS_FILE
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".next", "w", encoding="utf-8") as fh:
        json.dump({"built_from": TABLE, "share": census.TRACT_SHARE, "tracts": out}, fh)
    os.replace(path + ".next", path)
    print(f"  ✓ tract lists: {sum(len(v) for v in out.values()):,} districts → {path}")
    return out


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
