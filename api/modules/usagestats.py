"""/admin/usage's figures from the nightly rollups (routers/usage.py): counts only, never a person.
The MCP server's own figures are routers/mcp_usage.py's (one owner); this module reads the rest.

The rollups are host scripts that read logs the api cannot (docker and nginx), and write daily rows:
  scripts/usage-rollup.sh   mcp_usage_daily (tool x client class: calls, sessions), api_usage_daily
                            (the public api's path groups x client class: requests, distinct IPs),
                            usage_rollup_runs (which days, from how far back, partial or not)
  scripts/timing-rollup.sh  page_timing_daily (page class x reader | crawler: requests, speed, errors),
                            timing_rollup_runs
Both run as the database superuser, so their tables are its; each run grants the api's role SELECT
(the api never reads them otherwise). A table the rollup never made reads as "not collected", never
as zero: a day with no row is MISSING, a partial day is marked (usage-report.sh's rule).

What the counts can and cannot say, and the page says so:
- a "reader" page request is one whose User-Agent does not name a crawler. Most of them are still
  automated (GA4 on 2026-10-27: ~95% of raw users were bots), so it is an upper bound on people.

Also the one weekly-count spelling the contribution stores use for their own site-wide counts
(`weekly_sql`): each store's owner runs it on its own table, so every store keeps one reader.
"""
from __future__ import annotations

import datetime as dt

DEFAULT_DAYS = 30
MAX_DAYS = 120
DEFAULT_WEEKS = 12
MAX_WEEKS = 52
TOP = 25                         # rows in any ranked list

API_TABLES = ("api_usage_daily", "usage_rollup_runs")
ROLLUP_GRANTS = ("mcp_usage_daily", "api_usage_daily", "usage_rollup_runs")   # usage-rollup.sh grants these
TRAFFIC_TABLES = ("page_timing_daily", "timing_rollup_runs")
ROLLUP_TABLES = ROLLUP_GRANTS + TRAFFIC_TABLES

EXISTS_SQL = "SELECT to_regclass($1) IS NOT NULL"

# The window: the last $1 COMPLETE days (a rollup covers yesterday at the latest), oldest first.
_DAYS = "generate_series(current_date - $1::int, current_date - 1, interval '1 day')"

API_PATHS_SQL = """SELECT path, client, sum(requests) AS requests, sum(distinct_ips) AS ip_days
FROM api_usage_daily WHERE day >= current_date - $1::int AND day < current_date
GROUP BY path, client ORDER BY requests DESC, path, client LIMIT 50"""

TRAFFIC_COVERAGE_SQL = f"""SELECT d::date::text AS day,
    CASE WHEN r.day IS NULL THEN 'missing' WHEN r.fpm_partial THEN 'partial' ELSE 'ok' END AS status
FROM {_DAYS} AS d LEFT JOIN timing_rollup_runs r ON r.day = d::date ORDER BY 1"""
TRAFFIC_DAYS_SQL = f"""SELECT d::date AS day,
    coalesce(sum(p.requests) FILTER (WHERE p.client = 'reader'), 0)  AS reader,
    coalesce(sum(p.requests) FILTER (WHERE p.client <> 'reader'), 0) AS crawler,
    coalesce(sum(p.n_5xx), 0) AS errors, coalesce(sum(p.n_ge5), 0) AS slow
FROM {_DAYS} AS d LEFT JOIN page_timing_daily p ON p.day = d::date GROUP BY 1 ORDER BY 1"""
# The most-requested page classes, by readers and by crawlers apart. p95 is the worst day's.
TRAFFIC_PAGES_SQL = f"""SELECT path_class, client, sum(requests) AS requests, max(p95_s) AS worst_p95_s,
    sum(n_ge5) AS slow, sum(n_5xx) AS errors
FROM page_timing_daily WHERE day >= current_date - $1::int AND day < current_date
GROUP BY path_class, client ORDER BY requests DESC, path_class"""


def weekly_sql(table: str, at: str, person: str = "person_id") -> tuple[str, str]:
    """(weeks, totals) for one store's site-wide counts, run by that store's owner on its own table:
    per week (Monday, UTC) of the last $1 weeks, how many and from how many people; and all time.
    `table`, `at` and `person` are the owner's own constants, never caller input."""
    weeks = (f"SELECT date_trunc('week', {at})::date AS week, count(*) AS n, count(DISTINCT {person}) AS people "
             f"FROM {table} WHERE {at} >= date_trunc('week', now()) - make_interval(weeks => $1::int - 1) "
             f"GROUP BY 1 ORDER BY 1")
    totals = (f"SELECT count(*) AS n, count(DISTINCT {person}) AS people, "
              f"count(*) FILTER (WHERE {person} IS NULL) AS anonymous, max({at}) AS newest FROM {table}")
    return weeks, totals


def week_starts(weeks: int, today: dt.date) -> list[dt.date]:
    """The Mondays of the last `weeks` weeks, this one included, oldest first."""
    monday = today - dt.timedelta(days=today.weekday())
    return [monday - dt.timedelta(weeks=i) for i in range(weeks - 1, -1, -1)]


def weekly(rows, totals, weeks: int, today: dt.date) -> dict:
    """One store's weekly rows (only weeks with something) filled to every week, and its totals."""
    by = {r["week"]: r for r in rows}
    return {"weeks": [{"week": w.isoformat(), "n": int((by.get(w) or {}).get("n") or 0),
                       "people": int((by.get(w) or {}).get("people") or 0)} for w in week_starts(weeks, today)],
            "total": int(totals["n"] or 0) if totals else 0,
            "people": int(totals["people"] or 0) if totals else 0,
            "anonymous": int(totals["anonymous"] or 0) if totals else 0,
            "newest": totals["newest"].isoformat() if totals and totals["newest"] else None}


def _days(rows, *nums) -> list[dict]:
    return [{"day": r["day"].isoformat(), **{n: int(r[n] or 0) for n in nums}} for r in rows]


def coverage(rows) -> dict:
    """The window's days by state, the shape routers/mcp_usage.coverage_of gives: one partial reads both."""
    days = list(rows)
    return {"days": len(days), "ok": sum(r["status"] == "ok" for r in days),
            "partial": [r["day"] for r in days if r["status"] == "partial"],
            "missing": [r["day"] for r in days if r["status"] == "missing"]}


def api(paths) -> dict:
    """The public api's path groups by client class over the window."""
    return {"api": [{"path": r["path"], "client": r["client"], "requests": int(r["requests"]), "ip_days": int(r["ip_days"])}
                    for r in paths]}


def traffic(cov, days, pages) -> dict:
    """The page-traffic figures, shaped: by day, and the top page classes for readers and crawlers apart."""
    day_rows = _days(days, "reader", "crawler", "errors", "slow")
    top = {"reader": [], "crawler": []}
    for r in pages:
        side = "reader" if r["client"] == "reader" else "crawler"
        if len(top[side]) < TOP:
            top[side].append({"path_class": r["path_class"], "requests": int(r["requests"]),
                              "worst_p95_s": round(float(r["worst_p95_s"]), 2) if r["worst_p95_s"] is not None else None,
                              "slow": int(r["slow"] or 0), "errors": int(r["errors"] or 0)})
    return {"coverage": coverage(cov), "days": day_rows,
            "totals": {k: sum(d[k] for d in day_rows) for k in ("reader", "crawler", "errors", "slow")},
            "top": top}
