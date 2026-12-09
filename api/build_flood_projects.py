"""Store OMB's flood-resilience-rated capital projects with their locations, for the Flood & resilience map.

    docker compose run --rm --no-deps -T -w /app api python build_flood_projects.py            # dry run
    docker compose run --rm --no-deps -T -w /app api python build_flood_projects.py --apply

Monthly, right after the building copies (scripts/building-copies-refresh.sh). modules/floodspend owns the rules;
this job joins the newest edition of OMB's Climate Budgeting copy (buildingcopies "climatebudget") to the capital
spine ONCE and stores the result, so the endpoint never joins per request.

OUTPUT (rebuilt whole on --apply, swapped atomically; a dry run writes nothing)
    <copies dir>/flood_projects.parquet   one row per OMB row shown (project, budget line, fiscal year), with the
                                          project's spine agency, its location (the spine's centroid) or none.

Exit non-zero when the copy is missing, the newest edition holds no shown row, or nothing joins the spine: a run that
stored nothing because it read nothing must not look like a city with no flood-resilience projects.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys

import asyncpg

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "modules"))

from modules import buildingcopies as bc  # noqa: E402
from modules import floodspend as fs  # noqa: E402

try:
    from modules import dbcreds
except ImportError:
    import dbcreds

try:
    from config import Config
except ImportError:
    Config = None

OUT = "flood_projects"


async def spine(conn) -> dict:
    """{(agency_key, fms_id): (agency acronym, lat, lng)} for every project in the capital spine."""
    rows = await conn.fetch(
        "SELECT p.agency_key, p.fms_id, p.agency_acro, g.centroid_lat, g.centroid_lng FROM capital_projects p "
        "LEFT JOIN capital_project_geometry g ON g.agency_key = p.agency_key AND g.fms_id = p.fms_id")
    return {(r["agency_key"], r["fms_id"]): (r["agency_acro"], r["centroid_lat"], r["centroid_lng"]) for r in rows}


def build(copy: str, places: dict, out: str | None) -> dict:
    """Read the newest edition's shown rows, join each to the spine, write `out` (None: a dry run)."""
    import duckdb
    con = duckdb.connect()
    try:
        rows = con.execute(f"SELECT published_date, financial_plan, project_id, project_description, budget_line, "
                           f"budget_line_title, flood_resiliency, flood_resiliency_tracking_category, first_fiscal_year, "
                           f"fiscal_year_amount FROM ({fs.newest_rows_sql()})", [copy, copy]).fetchall()
        if not rows:
            raise RuntimeError("the newest edition of the Climate Budgeting copy holds no flood-rated row")
        out_rows, projects, joined, located = [], set(), set(), set()
        for r in rows:
            a, f = fs.split_id(r[2])
            hit = places.get((a, f))
            projects.add(r[2])
            if hit:
                joined.add(r[2])
                if hit[1] is not None and hit[2] is not None:
                    located.add(r[2])
            out_rows.append((str(r[0])[:10], r[1], r[2], a, f, r[3], hit[0] if hit else None, r[4], r[5], r[6],
                             fs.category(r[7]), r[8], fs.amount(r[9]), bool(hit),
                             float(hit[1]) if hit and hit[1] is not None else None,
                             float(hit[2]) if hit and hit[2] is not None else None))
        if not joined:
            raise RuntimeError("no flood-rated project joins the capital spine: is capital_projects empty?")
        if out:
            con.execute("CREATE TABLE t (edition VARCHAR, financial_plan VARCHAR, project_id VARCHAR, agency_key VARCHAR, "
                        "fms_id VARCHAR, description VARCHAR, agency VARCHAR, budget_line VARCHAR, budget_line_title VARCHAR, "
                        "rating VARCHAR, category VARCHAR, fiscal_year VARCHAR, amount_thousands DOUBLE, in_spine BOOLEAN, "
                        "lat DOUBLE, lng DOUBLE)")
            con.executemany("INSERT INTO t VALUES (" + ", ".join("?" * 16) + ")", out_rows)
            con.execute(f"COPY (SELECT * FROM t ORDER BY project_id, budget_line, fiscal_year) TO '{out}.next' "
                        "(FORMAT parquet, COMPRESSION zstd)")
            os.replace(out + ".next", out)
        return {"edition": str(rows[0][0])[:10], "rows": len(out_rows), "projects": len(projects),
                "in_spine": len(joined), "located": len(located)}
    finally:
        con.close()


async def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    copy = bc.copy_file("climatebudget")
    if not os.path.exists(copy):
        print(f"flood projects: no Climate Budgeting copy at {copy}", flush=True)
        return 1
    cfg = getattr(Config, "db", {}) if Config else {}
    conn = await asyncpg.connect(**dbcreds.settings(cfg))
    try:
        places = await spine(conn)
    finally:
        await conn.close()
    out = bc.copy_file(OUT) if a.apply else None
    try:
        r = await asyncio.to_thread(build, copy, places, out)
    except RuntimeError as e:
        print(f"flood projects: {e}", flush=True)
        return 1
    print(f"flood projects ({'APPLY' if a.apply else 'DRY RUN'}): edition {r['edition']}, {r['rows']:,} rows, "
          f"{r['projects']:,} projects, {r['in_spine']:,} in the capital spine, {r['located']:,} with a location"
          + ("" if a.apply else ". Nothing written."), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
