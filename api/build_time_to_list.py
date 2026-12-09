"""Build `exam_time_to_list`: each exam window's days from application close to list.

Handoff 2026-10-19 §7 A6, the per-title view of the civil-service-reform site's
"Time to hire" document, by that document's own method:

1. One application window per (exam number padded to 4, open date, close date),
   newest snapshot winning (modules/examschedule.windows, the exam pages' rule).
2. A window's list is the earliest list ESTABLISHED on that exam number after the
   window closed. When a number was reused, a list belongs to the nearer, later
   window, and the earlier one counts as not joined.
3. Lists are BOTH the active (NYC Open Data vx8i-nprf) and the terminated
   (qu8g-sxqf) eligible lists: most windows' lists have since been terminated.

The lists are fetched as one SoQL summary each, one row per (exam number,
established date, list title): 876 and 1,251 rows on 2026-10-19, not 1.1 million
named candidates. Each fetch is hashed (modules/provenance) and archived
(modules/rawarchive) like every City fetch, and recorded against this table.

⚠ The schedule names a title on only 367 of its 2,901 rows, so a window reaches a
title through its LIST's title code (or the schedule's code when the window has
no list). A window with neither is in the table with no title.

Known answer (test_time_to_list.py): over windows closing July 2019 to March
2025 this reproduces the site's 914 windows, 477 joined, median 350 days.

Weekly, by cron: `docker compose run --rm --no-deps api python build_time_to_list.py --apply`.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import os
import statistics
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from modules import dbcreds, examschedule, provenance, rawarchive
except ImportError:                                  # pragma: no cover
    import dbcreds, examschedule, provenance, rawarchive  # noqa: E401
try:
    from config import Config
except ImportError:
    Config = None

TABLE = "exam_time_to_list"
SOURCES = {"active": "vx8i-nprf", "terminated": "qu8g-sxqf"}
SOQL = ("https://data.cityofnewyork.us/resource/{id}.json?$select=exam_no,established_date,"
        "list_title_code,list_title_desc,count(*)%20as%20candidates"
        "&$group=exam_no,established_date,list_title_code,list_title_desc"
        "&$order=exam_no,established_date&$limit=50000")
UA = "Databook (databook.nyc; sarapis.org) time-to-list"


def fetch(source: str) -> tuple[list[dict], dict]:
    """(rows, provenance digest) of one list dataset's summary. Raises on a short or
    truncated answer: 50,000 rows would mean the summary was cut."""
    url = SOQL.format(id=SOURCES[source])
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        body = resp.read()
    src = provenance.digest(body, url)
    rows = json.loads(body)
    if not isinstance(rows, list) or not rows:
        raise RuntimeError(f"{source} lists: an empty or unreadable summary")
    if len(rows) >= 50000:
        raise RuntimeError(f"{source} lists: {len(rows)} rows, the summary was truncated")
    return rows, {**src, "body": body}


def lists_by_exam(summaries: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """exam_key -> its lists' (established date, title, candidates), earliest first."""
    out: dict[str, list[dict]] = {}
    for source, rows in summaries.items():
        for r in rows:
            d = (r.get("established_date") or "")[:10]
            if not d:
                continue
            out.setdefault(examschedule.exam_key(r.get("exam_no")), []).append({
                "established": dt.date.fromisoformat(d), "source": source,
                "title_code": (r.get("list_title_code") or "").strip().rjust(5, "0") or None,
                "title_desc": (r.get("list_title_desc") or "").strip() or None,
                "candidates": int(float(r.get("candidates") or 0))})
    for v in out.values():
        v.sort(key=lambda x: (x["established"], x["title_code"] or ""))
    return out


def join(wins: list[dict], lists: dict[str, list[dict]]) -> list[dict]:
    """One row per (window, title of its first list), or per window when it has none.
    The document's rule: each list date belongs to the latest window on its number
    that closed before it, and a window's list is the earliest date it was given."""
    by_key: dict[str, list[dict]] = {}
    for w in wins:
        if w["application_period_start"] and w["application_period_end_date"]:
            by_key.setdefault(w["exam_key"], []).append(w)
    out = []
    for key, ws in by_key.items():
        ws.sort(key=lambda w: w["application_period_end_date"])
        closes = [dt.date.fromisoformat(w["application_period_end_date"][:10]) for w in ws]
        first: dict[int, dt.date] = {}
        for lst in lists.get(key, []):
            owner = None
            for i, c in enumerate(closes):
                if c < lst["established"]:
                    owner = i                      # the latest window closed before this list
            if owner is not None and owner not in first:
                first[owner] = lst["established"]
        for i, w in enumerate(ws):
            close = closes[i]
            est = first.get(i)
            titles = [l for l in lists.get(key, []) if l["established"] == est] if est else []
            base = {"exam_key": key, "exam_title": (w.get("exam_title") or "").split("\n")[0].strip(),
                    "kind": w.get("open_competitive_promotion"),
                    "opened": dt.date.fromisoformat(w["application_period_start"][:10]), "closed": close,
                    "established": est, "days": (est - close).days if est else None}
            if titles:
                for t in titles:
                    out.append({**base, "title_code": t["title_code"], "title_desc": t["title_desc"],
                                "candidates": t["candidates"], "list_source": t["source"]})
            else:
                code = (w.get("title_code") or "").strip()
                out.append({**base, "title_code": code.rjust(5, "0") if code else None, "title_desc": None,
                            "candidates": None, "list_source": None})
    return out


def known_answer(rows: list[dict]) -> dict:
    """The site's figure: windows closing July 2019 to March 2025, one per window."""
    seen, joined = {}, []
    for r in rows:
        k = (r["exam_key"], r["opened"], r["closed"])
        if k in seen or not (dt.date(2019, 7, 1) <= r["closed"] <= dt.date(2025, 3, 31)):
            continue
        seen[k] = r
        if r["days"] is not None:
            joined.append(r["days"])
    return {"windows": len(seen), "joined": len(joined),
            "median_days": statistics.median(joined) if joined else None}


DDL = f"""CREATE TABLE {TABLE}_new (
    exam_key text NOT NULL, exam_title text, kind text, opened date NOT NULL, closed date NOT NULL,
    established date, days integer, title_code text, title_desc text, candidates integer,
    list_source text, built_at timestamptz NOT NULL DEFAULT now())"""
COLS = ("exam_key", "exam_title", "kind", "opened", "closed", "established", "days", "title_code",
        "title_desc", "candidates", "list_source")


class _Rollback(Exception):
    def __init__(self, result):
        self.result = result


async def build(conn, apply: bool = False, summaries=None, sources=None) -> dict:
    sched = await conn.fetch(examschedule.SQL)
    wins = examschedule.windows([dict(r) for r in sched])
    if summaries is None:
        summaries, sources = {}, {}
        for s in SOURCES:
            summaries[s], sources[s] = await asyncio.to_thread(fetch, s)
    rows = join(wins, lists_by_exam(summaries))
    check = known_answer(rows)
    res = {"rows": len(rows), "windows": len({(r['exam_key'], r['opened'], r['closed']) for r in rows}),
           "joined_rows": sum(1 for r in rows if r["days"] is not None), "known_answer": check}
    try:
        async with conn.transaction():
            await conn.execute(f"DROP TABLE IF EXISTS {TABLE}_new")
            await conn.execute(DDL)
            await conn.copy_records_to_table(f"{TABLE}_new", records=[tuple(r[c] for c in COLS) for r in rows],
                                             columns=list(COLS))
            if not rows or not res["joined_rows"]:
                raise _Rollback({"status": "fail", "error": "built no joined window", **res})
            if await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", f"public.{TABLE}"):
                live = await conn.fetchval(f"SELECT count(*) FROM {TABLE}")
                if live and len(rows) < live * 0.5:
                    raise _Rollback({"status": "fail", "error": f"refusing swap: {len(rows)} vs {live} live", **res})
            if not apply:
                raise _Rollback({"status": "dry-run", **res})
            await conn.execute(f"DROP TABLE IF EXISTS {TABLE}")
            await conn.execute(f"ALTER TABLE {TABLE}_new RENAME TO {TABLE}")
    except _Rollback as r:
        out = r.result
    else:
        out = {"status": "ok", **res}
    # With --apply, every City fetch is archived and recorded, whatever became of the
    # build (a failed load is evidence too). A dry run touches nothing, R2 included.
    for s, src in (sources or {}).items():
        body = src.pop("body", None)
        if not apply:
            continue
        if body is not None and rawarchive.configured():
            await rawarchive.archive_async(body, src["sha256"], table=TABLE, source_url=src["url"])
        await provenance.record(conn, TABLE, {"source": src, "status": "success" if out["status"] == "ok" else "fail",
                                              "rows": len(summaries[s])})
    return out


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="swap the new table in (default: dry run)")
    args = ap.parse_args()
    cfg = getattr(Config, "db", {}) if Config else {}
    import asyncpg
    conn = await asyncpg.connect(**dbcreds.settings(cfg))
    try:
        res = await build(conn, apply=args.apply)
        # The Title Explorer's rollups read this table (time to list, exam windows):
        # rebuild them after a swap, so the title pages never print last week's figures.
        if args.apply and res["status"] == "ok":
            from build_title_rollups import rebuild_title_rollups_hook
            await rebuild_title_rollups_hook(conn)
    finally:
        await conn.close()
    for k, v in res.items():
        print(f"{k:13s}: {v}")
    if res["status"] == "fail":
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
