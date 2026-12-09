#!/usr/bin/env python3
"""Generate dashboard_data.json for the Civil Service Titles page.

Why: /titles and the Civil Service Reform project site's analysis pages
(/sites/civil-service-reform/titles and /descriptions) read pre-computed
analytics from this JSON file. It contains aggregated metrics, chart data, and curated lists
that would be too expensive to compute on every page load.

Data sources:
  - nyccivilservicetitles table (Socrata nzjr-3966): Title codes, descriptions,
    salary rates, assignment levels, union info
  - title_summary and title_agency (build_title_rollups): every per-title count:
    positions (newest Position Schedule), people (newest Civil List calendar year),
    active lists, and the same per organisation
  - titles_analysis.csv: which titles have a DCAS title specification, and its
    effective date (scripts/rebuild-titles-analysis.py, from the FOIL specs)

This script is called:
  1. Manually: docker exec databook-api python3 api/generate_dashboard.py
  2. Automatically: by build_title_rollups' hook, right after each rollup build
     (every ingest of the titles, the Position Schedule, the Civil List, the
     active lists, provisionals or NYC Jobs)
"""
import asyncio
import csv
import json
import os
from datetime import datetime

import asyncpg

# Loaded by path: dependency-free, and the tests that mock `modules` still get the real curve.
import importlib.util as _ilu
_tc_spec = _ilu.spec_from_file_location(
    "_titlecoverage", os.path.join(os.path.dirname(os.path.abspath(__file__)), "modules", "titlecoverage.py"))
titlecoverage = _ilu.module_from_spec(_tc_spec)
_tc_spec.loader.exec_module(titlecoverage)


# Path to enrichment CSV — check multiple possible locations
# (repo root during local dev, or /app/ inside Docker container)
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
_CANDIDATES = [
    os.path.join(_SCRIPT_DIR, "..", "titles_analysis.csv"),   # api/ → repo root
    os.path.join(_SCRIPT_DIR, "titles_analysis.csv"),         # same dir (Docker /app/)
    "/app/titles_analysis.csv",                                # explicit Docker path
]
ENRICHMENT_CSV = os.environ.get("TITLES_ENRICHMENT_CSV", "")
if not ENRICHMENT_CSV:
    for candidate in _CANDIDATES:
        if os.path.exists(candidate):
            ENRICHMENT_CSV = candidate
            break
    else:
        ENRICHMENT_CSV = _CANDIDATES[0]  # fallback for warning message

OUTPUT_PATH = os.environ.get(
    "DASHBOARD_OUTPUT",
    "/app/shared/dashboard_data.json",
)

def load_enrichment():
    """Load titles_analysis.csv into a dict keyed by Title Code.

    Why: whether a title has a DCAS title specification, and the spec's effective
    date, are not in the Socrata titles dataset. They come from the specs DCAS
    released under FOIL; scripts/rebuild-titles-analysis.py writes this CSV from
    them (one row per spec; a title with no row has no spec).
    """
    enrichment = {}
    path = ENRICHMENT_CSV
    if not os.path.exists(path):
        print(f"  Warning: enrichment CSV not found at {path}")
        return enrichment

    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            code = row.get("Title Code", "").strip()
            if code:
                enrichment[code] = {
                    "full_desc": row.get("Full Description", "").strip(),
                    "effective_date": row.get("Effective Date", "").strip(),
                }
    print(f"  Loaded enrichment for {len(enrichment)} titles")
    return enrichment


# Title codes are spelled three ways across the City's datasets: the titles
# dataset and the Civil List pad to five characters ("04905"), the position
# schedule drops the leading zeros ("4905"). Every join goes through this.
def _code(col):
    return f"lpad(trim(\"{col}\"), 5, '0')"


TITLES_BY_CODE = (
    f'SELECT DISTINCT ON ({_code("Title Code")}) '
    f'{_code("Title Code")} AS c, "Title Description" AS d, '
    'CAST(NULLIF("Minimum Salary Rate", \'\') AS NUMERIC) AS min_sal, '
    'CAST(NULLIF("Maximum Salary Rate", \'\') AS NUMERIC) AS max_sal '
    'FROM nyccivilservicetitles WHERE trim("Title Code") <> \'\' '
    f'ORDER BY {_code("Title Code")}, "Assignment Level"'
)


FULL_NAMES_SQL = "SELECT title_code AS c, full_name FROM title_name WHERE source <> 'titles'"


def _year(d):
    try:
        return int(d.split("/")[-1])
    except (ValueError, AttributeError, IndexError):
        return None


async def generate(conn=None):
    """Generate dashboard_data.json from DB + the title specifications.

    Two readers: /titles (the City's titles: directory and popular titles) and the
    Civil Service Reform project site's analysis pages (`analysis`: how the title
    system is used, and which titles have a specification). Can be called directly
    or imported by data_scheduler.py.
    """
    own_conn = conn is None
    if own_conn:
        # Credentials through modules/dbcreds (the secret file on prod), as every
        # other batch script connects (test_dbcreds.py).
        try:
            from modules import dbcreds
        except ImportError:
            import dbcreds
        try:
            from config import Config
            cfg = Config.db
        except Exception:
            cfg = {}
        conn = await asyncpg.connect(**dbcreds.settings(cfg))

    specs = load_enrichment()
    data = {"metrics": {}, "charts": {}, "top_lists": {}, "lists": {}, "analysis": {}}

    # ⚠ ONE OWNER: every per-title count comes from the Title Explorer's rollups
    # (build_title_rollups: title_summary, title_agency), so /titles, the title
    # pages, MCP and this analysis print the same figure (site_consistency checks
    # /titles against it). The rollup hook calls this generator AFTER each build.
    if not await conn.fetchval("SELECT to_regclass('public.title_summary') IS NOT NULL"):
        raise RuntimeError("title_summary is missing: run build_title_rollups.py --apply first")
    summ = [dict(r) for r in await conn.fetch(
        "SELECT title_code AS c, title, people, salaried, in_titles_dataset, positions, positions_agencies, lists, cl_year, ps_publication "
        "FROM title_summary")]
    if not summ:
        raise RuntimeError("title_summary is empty: run build_title_rollups.py --apply first")
    pubd = next((r["ps_publication"] for r in summ if r["ps_publication"]), None)
    latest_pub = pubd.strftime("%Y%m%d") if pubd else None
    print(f"  Using PUBLICATION DATE = {latest_pub}")

    titles = {r["c"]: dict(r) for r in await conn.fetch(TITLES_BY_CODE)}
    # The full name where the titles dataset cut it at 30 characters (title_name, built by
    # build_title_rollups just before this runs; modules/titlenames owns the rule).
    if await conn.fetchval("SELECT to_regclass('public.title_name') IS NOT NULL"):
        for r in await conn.fetch(FULL_NAMES_SQL):
            if r["c"] in titles:
                titles[r["c"]]["d"] = r["full_name"]
    # The shapes the code below has always read: positions, the agencies holding them
    # (organisations, merged by identity: agencyalias), a name for unlisted codes.
    ps = {r["c"]: {"pos": r["positions"], "agencies": r["positions_agencies"], "name": r["title"]}
          for r in summ if r["positions"]}
    # Text, as the Civil List stores "CALENDAR YEAR" and the pages have always read it.
    cl_year = next((str(r["cl_year"]) for r in summ if r["cl_year"]), None)
    cl = {r["c"]: r["people"] for r in summ if r["people"]}
    on_list = {r["c"] for r in summ if r["lists"]}

    def pos(c):
        return int((ps.get(c) or {}).get("pos") or 0)

    def has_spec(c):
        return specs.get(c, {}).get("full_desc") == "Yes"

    # --- /titles: the City's titles ---
    total_positions = sum(int(r["pos"] or 0) for r in ps.values())
    data["metrics"]["total_rows"] = len(titles)
    data["metrics"]["cnt_titles_pos"] = sum(1 for c in titles if pos(c) > 0)
    data["metrics"]["total_positions"] = total_positions
    data["metrics"]["pct_titles_pos"] = (
        round(data["metrics"]["cnt_titles_pos"] / len(titles) * 100, 1) if titles else 0
    )
    data["metrics"]["publication_date"] = str(latest_pub or "")

    master = []
    for c, t in titles.items():
        master.append({
            "Title Code": c,
            "Title Description": t["d"],
            "Minimum Salary": t["min_sal"],
            "Maximum Salary": t["max_sal"],
            "Scheduled Positions": pos(c),
            "Agencies": int((ps.get(c) or {}).get("agencies") or 0),
            "Full Description": "Yes" if has_spec(c) else "No",
        })
    master.sort(key=lambda r: r["Scheduled Positions"], reverse=True)
    data["lists"]["master_list"] = master
    data["top_lists"]["agencies"] = [
        {
            "Title Code": r["Title Code"],
            "Title Description": r["Title Description"],
            "Minimum Salary": r["Minimum Salary"],
            "Maximum Salary": r["Maximum Salary"],
            "Total Positions using this Title": r["Scheduled Positions"],
        }
        for r in master[:8]
    ]

    # --- analysis: the Civil Service Reform project site ---
    a = data["analysis"]
    a["civil_list_year"] = cl_year
    a["publication_date"] = str(latest_pub or "")

    # Where each title in the City's titles dataset turns up: scheduled positions,
    # people on the Civil List in its latest year, an active eligible list.
    combos = {}
    for c in titles:
        key = (pos(c) > 0, c in cl, c in on_list)
        combos[key] = combos.get(key, 0) + 1
    a["presence"] = [
        {"positions": k[0], "civil_list": k[1], "active_list": k[2], "titles": n}
        for k, n in sorted(combos.items(), reverse=True)
    ]
    dormant = [c for c in titles if pos(c) == 0 and c not in cl and c not in on_list]
    a["dormant"] = sorted(
        [
            {
                "code": c,
                "title": titles[c]["d"],
                "effective": specs.get(c, {}).get("effective_date", ""),
                "spec": has_spec(c),
            }
            for c in dormant
        ],
        key=lambda r: r["code"],
    )
    # How few titles hold how much of the salaried workforce (modules/titlecoverage; an
    # agency user's suggestion, 2026-11-14). From the rollup's own counts, so it agrees with
    # the /titles explorer's totals (site_consistency checks the listed total).
    a["coverage"] = titlecoverage.coverage(summ)
    a["in_use_no_positions"] = sum(1 for c in titles if pos(c) == 0 and (c in cl or c in on_list))

    # Positions per title (the old /titles bucket chart, with codes matched).
    buckets = [("0", 0, 0), ("1-5", 1, 5), ("6-20", 6, 20), ("21-50", 21, 50),
               ("51-100", 51, 100), ("101-500", 101, 500), ("500+", 501, 10**9)]
    a["buckets"] = [
        {"label": lbl, "titles": sum(1 for c in titles if lo <= pos(c) <= hi)}
        for lbl, lo, hi in buckets
    ]

    # Codes in use that the titles dataset does not list (the Department of
    # Education's pedagogical titles, CUNY, the Transit Authority).
    unlisted_ps = sorted(
        [{"code": c, "title": r["name"], "positions": int(r["pos"] or 0)}
         for c, r in ps.items() if c not in titles],
        key=lambda r: r["positions"], reverse=True,
    )
    a["unlisted_positions"] = {
        "codes": len(unlisted_ps),
        "positions": sum(r["positions"] for r in unlisted_ps),
        "of_positions": total_positions,
        "top": unlisted_ps[:15],
    }
    cl_total = sum(cl.values())
    # Per agency from title_agency (title x organisation, the Civil List's newest
    # calendar year), the one owner of a title's people at an agency.
    unlisted_cl = await conn.fetch(
        'SELECT agency, SUM(people)::int AS people, COUNT(DISTINCT title_code) AS codes '
        'FROM title_agency WHERE people > 0 AND title_code <> ALL($1::text[]) '
        'GROUP BY 1 ORDER BY 2 DESC, 1',
        list(titles),
    )
    a["unlisted_civil_list"] = {
        "people": sum(r["people"] for r in unlisted_cl),
        "codes": sum(1 for c in cl if c not in titles),
        "of_people": cl_total,
        "agencies": [dict(r) for r in unlisted_cl[:12]],
    }

    # Title specifications: which listed titles have one, measured against the
    # titles that are used (positions or people), not against all 2,600 codes.
    used = [c for c in titles if pos(c) > 0 or c in cl]
    listed_positions = sum(pos(c) for c in titles)
    listed_people = sum(n for c, n in cl.items() if c in titles)
    a["specs"] = {
        "files": len(specs),
        "titles": sum(1 for c in titles if has_spec(c)),
        "of_titles": len(titles),
        "used_titles": len(used),
        "used_with_spec": sum(1 for c in used if has_spec(c)),
        "positions_with_spec": sum(pos(c) for c in titles if has_spec(c)),
        "of_listed_positions": listed_positions,
        "people_with_spec": sum(n for c, n in cl.items() if c in titles and has_spec(c)),
        "of_listed_people": listed_people,
        "not_in_titles": sum(1 for c in specs if c not in titles),
    }
    a["missing_specs"] = sorted(
        [{"code": c, "title": titles[c]["d"], "positions": pos(c), "people": cl.get(c, 0)}
         for c in used if not has_spec(c)],
        key=lambda r: (r["people"], r["positions"]), reverse=True,
    )
    by_agency = await conn.fetch(
        'SELECT agency, SUM(positions)::int AS positions FROM title_agency '
        'WHERE positions > 0 AND title_code = ANY($1::text[]) AND agency IS NOT NULL '
        'GROUP BY 1 ORDER BY 2 DESC, 1',
        [c for c in titles if not has_spec(c)],
    )
    a["missing_by_agency"] = [dict(r) for r in by_agency]

    # How old the specifications are: decade of the effective date, for every spec
    # and for the specs of titles still in use; and the oldest specs still in use.
    decades, used_decades, old_in_use = {}, {}, []
    for c, info in specs.items():
        y = _year(info.get("effective_date", ""))
        if not y:
            continue
        dec = f"{y // 10 * 10}s"
        decades[dec] = decades.get(dec, 0) + 1
        if c in titles and (pos(c) > 0 or c in cl):
            used_decades[dec] = used_decades.get(dec, 0) + 1
            old_in_use.append({
                "code": c, "title": titles[c]["d"], "effective": info["effective_date"],
                "year": y, "positions": pos(c), "people": cl.get(c, 0),
            })
    a["spec_decades"] = [
        {"decade": d, "specs": decades[d], "in_use": used_decades.get(d, 0)}
        for d in sorted(decades)
    ]
    old_in_use.sort(key=lambda r: (r["year"], -r["people"]))
    a["oldest_in_use"] = old_in_use[:100]
    pre1990 = [r for r in old_in_use if r["year"] < 1990]
    a["pre1990_in_use"] = {
        "titles": len(pre1990),
        "people": sum(r["people"] for r in pre1990),
        "positions": sum(r["positions"] for r in pre1990),
    }
    years = sorted(r["year"] for r in old_in_use)
    a["median_spec_year_in_use"] = years[len(years) // 2] if years else None

    if own_conn:
        await conn.close()

    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)

    def decimal_default(obj):
        """Handle Decimal and other non-serializable types."""
        if hasattr(obj, "__float__"):
            return float(obj)
        raise TypeError(f"Object of type {type(obj)} is not JSON serializable")

    with open(OUTPUT_PATH, "w") as f:
        json.dump(data, f, indent=2, default=decimal_default)

    print(f"  Generated {OUTPUT_PATH}")
    print(f"    Titles: {len(titles)}  positions: {total_positions:,}")
    print(f"    Specs: {a['specs']['titles']} of {len(titles)} titles; "
          f"dormant {len(dormant)}; unlisted positions {a['unlisted_positions']['positions']:,}")
    return data


if __name__ == "__main__":
    asyncio.run(generate())
