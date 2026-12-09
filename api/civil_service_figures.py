#!/usr/bin/env python3
"""Measure the Civil Service Reform site's figures: the project's measurements in the figures
gate (modules/sitefigures, decision 50). A number its documents mark `<i data-figure="key">`
must equal the measurement here, or a save, a preview or a publish is refused; Home shows the
marked figures its config names (project.home_plan.figures; ProjectSite::homeFigures).

Each key is measured from the same tables the site's pages read, by the method the document
that states it describes:

| key | from | method |
|---|---|---|
| time_to_hire.windows / .joined / .joined_pct / .median_days | exam_time_to_list | Time to hire's cohort: application windows (exam, opened, closed) that closed July 2019 - March 2025; a window's days are its earliest list's |
| provisionals.total / .long / .long_pct / .report_date | provisionals_by_title, newest report | "long" = served 25 months or more (pure_25 + step_25) |
| titles.people_total / .people_outside_list | title_summary, the newest Civil List year | everyone on it; those in codes the City's titles list omits |
| titles.used / .used_with_spec / .used_without_spec | /titles' dashboard analysis (generate_dashboard) | titles in the City's list with positions or people; with a released specification |
| titles.dormant | the same analysis | listed titles with no positions, no one on the Civil List and no active list |

Dry run by default: prints every measurement and the stored ones it would replace.

    docker compose run --rm --no-deps -T api python3 civil_service_figures.py [--apply]

Replaces the project's measurements WHOLE (sitefigures.save). Run it after the data a figure
reads changes; a document stating an old number is then refused until it is updated, which is
the point. Owner, 2026-10-27 (Home's figure band).
"""
import argparse
import asyncio
import datetime as dt
import json
import os
import sys

import asyncpg

try:
    from modules import dbcreds, sitefigures
except ImportError:                                     # pragma: no cover
    import dbcreds
    import sitefigures

try:
    from config import Config
except ImportError:                                     # pragma: no cover
    Config = None

PROJECT = "civil-service-reform"
BY = "civil_service_figures.py"
# Time to hire's cohort (its method, step 2): windows that closed July 2019 - March 2025.
COHORT = (dt.date(2019, 7, 1), dt.date(2025, 3, 31))
# The app mounts the shared volume at /var/shared, the api (where this runs) at /app/shared: without
# the second, the documented command stored no titles.* figures and the gate refused Home (2026-11-15).
DASHBOARD = ("/var/shared/dashboard_data.json", "/app/shared/dashboard_data.json", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "dashboard_data.json"))

TTH_SQL = """
SELECT count(*)::int AS windows, count(d)::int AS joined,
       percentile_disc(0.5) WITHIN GROUP (ORDER BY d) AS median_days
FROM (SELECT exam_key, opened, closed, min(days) AS d FROM exam_time_to_list
      WHERE closed BETWEEN $1 AND $2 GROUP BY 1, 2, 3) w
"""
PROV_SQL = """
SELECT report_date, sum(total)::int AS total, sum(coalesce(pure_25, 0) + coalesce(step_25, 0))::int AS long
FROM provisionals_by_title WHERE report_date = (SELECT max(report_date) FROM provisionals_by_title)
GROUP BY 1
"""
PEOPLE_SQL = """
SELECT coalesce(sum(people), 0)::int AS total,
       coalesce(sum(people) FILTER (WHERE NOT in_titles_dataset), 0)::int AS outside
FROM title_summary
"""


def pct(n, d):
    return round(100.0 * n / d, 1) if d else None


def measure(tth, prov, people, analysis) -> dict:
    """The rows each query returned (and /titles' analysis) -> {key: value}. Pure: tested."""
    f = {}
    if tth and tth["windows"]:
        f.update({"time_to_hire.windows": tth["windows"], "time_to_hire.joined": tth["joined"],
                  "time_to_hire.joined_pct": round(pct(tth["joined"], tth["windows"])),
                  "time_to_hire.median_days": tth["median_days"]})
    if prov and prov["total"]:
        f.update({"provisionals.total": prov["total"], "provisionals.long": prov["long"],
                  "provisionals.long_pct": pct(prov["long"], prov["total"]),
                  "provisionals.report_date": str(prov["report_date"])})
    if people and people["total"]:
        f.update({"titles.people_total": people["total"], "titles.people_outside_list": people["outside"]})
    specs = (analysis or {}).get("specs") or {}
    if specs.get("used_titles"):
        f.update({"titles.used": specs["used_titles"], "titles.used_with_spec": specs["used_with_spec"],
                  "titles.used_without_spec": specs["used_titles"] - specs["used_with_spec"]})
    if isinstance((analysis or {}).get("dormant"), list):
        f["titles.dormant"] = len(analysis["dormant"])
    return f


def _analysis():
    for p in DASHBOARD:
        if os.path.exists(p):
            with open(p, encoding="utf-8") as fh:
                return (json.load(fh) or {}).get("analysis")
    return None


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="store the measurements (default: dry run)")
    args = ap.parse_args()
    cfg = getattr(Config, "db", {}) if Config else {}
    conn = await asyncpg.connect(**dbcreds.settings(cfg))
    try:
        tth = await conn.fetchrow(TTH_SQL, *COHORT)
        prov = await conn.fetchrow(PROV_SQL)
        people = await conn.fetchrow(PEOPLE_SQL)
        figs = measure(tth, prov, people, _analysis())
        # A job that measures nothing must fail, never store an empty set (CLAUDE.md).
        if len(figs) < 10:
            print(f"measured only {sorted(figs)}: refusing to store an incomplete set")
            return 1
        old = await sitefigures.load(conn, PROJECT)
        for k in sorted(figs):
            was = ((old or {}).get("figures") or {}).get(k)
            print(f"  {k:32} {figs[k]}" + (f"   (was {was})" if was is not None and str(was) != str(figs[k]) else ""))
        export = {"figures": figs, "generated_from": BY, "generated_at": dt.date.today().isoformat()}
        export = sitefigures.clean_export(export)
        if not args.apply:
            print("dry run: nothing stored. Re-run with --apply.")
            return 0
        await sitefigures.ensure_tables(conn)
        await sitefigures.save(conn, PROJECT, export, BY)
        print(f"{PROJECT}: {len(figs)} measurements stored")
        return 0
    finally:
        await conn.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
