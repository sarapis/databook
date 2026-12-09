"""Google Analytics (GA4) for /admin/usage's Analytics tab: what the nightly job fetches, how it is
stored, and how the api reads it back (owner, 2026-12-07: phase 3 of the Usage section).

The api never calls Google per request (only the district live tabs read a source per request):
build_ga_usage.py runs nightly in its own container, fetches the last days from the GA4 Data API with
a service-account key mounted into that run only, and writes them here. The api reads the tables.

What is counted, and why ("readers"):
- Property 285203392, filtered to ONE stream by its ID (STREAM_ID). Before 2026-12-02 the tag sent
  every hit to two streams, so an unfiltered query counts it twice. Never filter on the stream's name.
- Raw traffic is mostly bots (Singapore, Direct, desktop). A READER is a session from the United
  States that GA counts as engaged; reading time is userEngagementDuration. Everything but the
  `total` scope is United States only, and the page says so.
- The tag was broken 2026-10-28 -> 2026-11-17 (#1335): those days are missing data, not low traffic
  (TAG_GAPS); the page names them inside a window.
- Users do not add up across days (a person on two days is one user): users are fetched per WINDOW
  (7, 30, 90 days to yesterday), never summed from days. Sessions, views, seconds and events add up.

Storage (one long table, so a new breakdown needs no DDL):
  ga_usage_daily (day, scope, key, metric, value): scope total|us|section|channel|page|event; key is
    the section, channel, page path or event name ('' for total and us).
  ga_usage_window (ending, days, scope, metric, value): exact users over each window.
  ga_usage_runs (day, fetched_at, stream_id): which days were fetched; coverage reads it.
Counts only: no person, no query string (pagePath has none), and no bearer link: a key page's path
(KEY_PREFIXES, the pages sub/head keeps GA off) is stored as its template (page_key). GA recorded the
/follow/ links until #1651, and a backfill pulls that history. The tables are REVOKEd from the open
MCP's role on every run (modules/mcpprivate), as the brief asks of anything about who reads what.
"""
from __future__ import annotations

import datetime as dt

PROPERTY = "285203392"
STREAM_ID = "2778222570"          # "Databook.NYC" (formerly databook.wegov.nyc): ALWAYS filter on this
COUNTRY = "United States"
TAG_GAPS = (("2026-10-28", "2026-11-17"),)     # the tag was broken (#1335): missing, not low
WINDOWS = (7, 30, 90)
PAGES_PER_DAY = 200               # the most-viewed paths kept per day (US); the rest are summed under ''
REFRESH_DAYS = 4                  # GA revises the last ~72 hours: each night re-fetches these
# The site's own events worth counting (web-vitals and GA's automatic events left out).
EVENTS = ("view_search_results", "follow_open", "follow_submit", "follow_confirmed", "sign_up",
          "exam_site_click", "file_download", "select_content")
EVENT_LABELS = {
    "view_search_results": "Searches", "follow_open": "Follow form opened", "follow_submit": "Follow asked for",
    "follow_confirmed": "Follow confirmed", "sign_up": "Sign-ups", "exam_site_click": "Clicks to the exam site",
    "file_download": "File downloads", "select_content": "Content picked",
}
TABLES = ("ga_usage_daily", "ga_usage_window", "ga_usage_runs")

DDL = """
CREATE TABLE IF NOT EXISTS ga_usage_daily (
  day date NOT NULL, scope text NOT NULL, key text NOT NULL, metric text NOT NULL, value float8 NOT NULL,
  PRIMARY KEY (day, scope, key, metric));
CREATE TABLE IF NOT EXISTS ga_usage_window (
  ending date NOT NULL, days int NOT NULL, scope text NOT NULL, metric text NOT NULL, value float8 NOT NULL,
  PRIMARY KEY (ending, days, scope, metric));
CREATE TABLE IF NOT EXISTS ga_usage_runs (
  day date PRIMARY KEY, fetched_at timestamptz NOT NULL DEFAULT now(), stream_id text NOT NULL)
"""

# ── what the job asks GA (one report each) ─────────────────────────────────

def _filter(us: bool, events: bool = False) -> dict:
    ex = [{"filter": {"fieldName": "streamId", "stringFilter": {"value": STREAM_ID}}}]
    if us:
        ex.append({"filter": {"fieldName": "country", "stringFilter": {"value": COUNTRY}}})
    if events:
        ex.append({"filter": {"fieldName": "eventName", "inListFilter": {"values": list(EVENTS)}}})
    return {"andGroup": {"expressions": ex}}


def _body(dims, mets, start: str, end: str, *, us: bool = True, events: bool = False) -> dict:
    return {"dateRanges": [{"startDate": start, "endDate": end}],
            "dimensions": [{"name": d} for d in dims], "metrics": [{"name": m} for m in mets],
            "dimensionFilter": _filter(us, events), "limit": 100000}


# scope -> (the dimension that is its key, or None; metrics; US only?)
DAILY = {
    "total":   (None, ("activeUsers", "sessions"), False),
    "us":      (None, ("activeUsers", "sessions", "engagedSessions", "userEngagementDuration",
                       "screenPageViews", "newUsers"), True),
    "section": ("contentGroup", ("engagedSessions", "screenPageViews", "userEngagementDuration"), True),
    "channel": ("sessionDefaultChannelGroup", ("engagedSessions", "sessions"), True),
    "page":    ("pagePath", ("screenPageViews", "userEngagementDuration"), True),
    "event":   ("eventName", ("eventCount",), True),
}


def daily_requests(start: str, end: str) -> dict:
    """{scope: request body} for the days start..end (ISO dates)."""
    out = {}
    for scope, (dim, mets, us) in DAILY.items():
        out[scope] = _body(["date"] + ([dim] if dim else []), mets, start, end, us=us, events=scope == "event")
    return out


def window_requests(ending: dt.date) -> dict:
    """{(days, scope): body}: exact users over each window to `ending`, for everyone and the US."""
    return {(n, scope): _body([], ("activeUsers",), (ending - dt.timedelta(days=n - 1)).isoformat(),
                              ending.isoformat(), us=scope == "us")
            for n in WINDOWS for scope in ("total", "us")}


def rows_of(response: dict, dims, mets) -> list[dict]:
    """A runReport response's rows as {dim: str, metric: float}. An error response raises."""
    if "error" in response:
        raise RuntimeError(f"GA4: {response['error'].get('message', response['error'])}")
    return [dict(zip(list(dims) + list(mets),
                     [v["value"] for v in r.get("dimensionValues", [])] + [float(v["value"]) for v in r["metricValues"]]))
            for r in response.get("rows", [])]


# The pages whose address IS a key: sub/head.blade.php's $dbKeyPage list, as paths.
KEY_PREFIXES = ("/follow/", "/a/", "/r/", "/reply/", "/invite/", "/artifact/", "/preview/", "/updates/confirm/")
FOLLOW_ACTIONS = ("confirm", "off", "stop", "stop-all", "postings", "manage")


def page_key(path: str) -> str:
    """The path as stored: a key page's path becomes its template ('/follow/manage/…', '/a/…'), so no
    link a reader was sent is ever kept; any other path as it is (without a query string)."""
    path = (path or "").split("?", 1)[0].split("#", 1)[0]
    for pre in KEY_PREFIXES:
        if path.startswith(pre) and len(path) > len(pre):
            if pre == "/follow/":
                action = path[len(pre):].split("/", 1)[0]
                return f"/follow/{action}/…" if action in FOLLOW_ACTIONS else "/follow/…"
            return pre + "…"
    return path


def _day(yyyymmdd: str) -> dt.date:
    return dt.date(int(yyyymmdd[:4]), int(yyyymmdd[4:6]), int(yyyymmdd[6:]))


def daily_values(scope: str, rows: list[dict]) -> list[tuple]:
    """(day, scope, key, metric, value) rows for one scope. Pages keep the PAGES_PER_DAY most viewed
    per day and sum the rest under key '' (so a day's views still add up)."""
    dim, mets, _ = DAILY[scope]
    out: dict = {}
    if scope == "page":
        merged: dict = {}
        for r in rows:          # bearer links folded into their template BEFORE the per-day cut
            k = (r["date"], page_key(r["pagePath"]))
            m = merged.setdefault(k, {"date": k[0], "pagePath": k[1], **{x: 0.0 for x in mets}})
            for x in mets:
                m[x] += r[x]
        by_day: dict = {}
        for r in merged.values():
            by_day.setdefault(r["date"], []).append(r)
        kept = []
        for d, rs in by_day.items():
            rs.sort(key=lambda r: (-r["screenPageViews"], r["pagePath"]))
            kept += rs[:PAGES_PER_DAY]
            if len(rs) > PAGES_PER_DAY:
                rest = {"date": d, "pagePath": ""}
                for m in mets:
                    rest[m] = sum(r[m] for r in rs[PAGES_PER_DAY:])
                kept.append(rest)
        rows = kept
    for r in rows:
        key = (r[dim] if dim else "") or ""
        for m in mets:
            k = (_day(r["date"]), scope, key, m)
            out[k] = out.get(k, 0.0) + r[m]
    return [k + (v,) for k, v in out.items()]


def days_between(start: dt.date, end: dt.date) -> list[dt.date]:
    return [start + dt.timedelta(days=i) for i in range((end - start).days + 1)]


def gap_days(start: dt.date, end: dt.date) -> list[str]:
    """The days in start..end on which the tag was broken (TAG_GAPS)."""
    out = []
    for a, b in TAG_GAPS:
        lo, hi = max(start, dt.date.fromisoformat(a)), min(end, dt.date.fromisoformat(b))
        out += [d.isoformat() for d in days_between(lo, hi)] if lo <= hi else []
    return out


# ── how the api reads it back ($1 = window days, the last $1 complete days) ─

_DAYS = "generate_series(current_date - $1::int, current_date - 1, interval '1 day')"
COVERAGE_SQL = f"""SELECT d::date::text AS day, CASE WHEN r.day IS NULL THEN 'missing' ELSE 'ok' END AS status
FROM {_DAYS} AS d LEFT JOIN ga_usage_runs r ON r.day = d::date ORDER BY 1"""
SERIES_SQL = f"""SELECT d::date AS day,
    coalesce(sum(g.value) FILTER (WHERE g.scope = 'us' AND g.metric = 'engagedSessions'), 0)        AS readers,
    coalesce(sum(g.value) FILTER (WHERE g.scope = 'us' AND g.metric = 'sessions'), 0)               AS us_sessions,
    coalesce(sum(g.value) FILTER (WHERE g.scope = 'us' AND g.metric = 'userEngagementDuration'), 0) AS seconds,
    coalesce(sum(g.value) FILTER (WHERE g.scope = 'us' AND g.metric = 'screenPageViews'), 0)        AS views,
    coalesce(sum(g.value) FILTER (WHERE g.scope = 'total' AND g.metric = 'sessions'), 0)            AS all_sessions
FROM {_DAYS} AS d LEFT JOIN ga_usage_daily g ON g.day = d::date GROUP BY 1 ORDER BY 1"""
BREAKDOWN_SQL = """SELECT key, metric, sum(value) AS value FROM ga_usage_daily
WHERE scope = $2 AND day >= current_date - $1::int AND day < current_date GROUP BY key, metric"""
WINDOW_SQL = """SELECT ending, scope, value FROM ga_usage_window
WHERE days = $1 AND metric = 'activeUsers' AND ending = (SELECT max(ending) FROM ga_usage_window WHERE days = $1)"""
NEWEST_SQL = "SELECT max(fetched_at) AS fetched_at, max(day) AS newest_day FROM ga_usage_runs"


def coverage(rows, start: dt.date | None = None, end: dt.date | None = None) -> dict:
    """usagestats.coverage's shape, plus the tag-gap days inside the window (fetched, but not data)."""
    days = list(rows)
    out = {"days": len(days), "ok": sum(r["status"] == "ok" for r in days), "partial": [],
           "missing": [r["day"] for r in days if r["status"] == "missing"]}
    if days:
        gaps = set(gap_days(dt.date.fromisoformat(days[0]["day"]), dt.date.fromisoformat(days[-1]["day"])))
        out["tag_broken"] = sorted(gaps)
    else:
        out["tag_broken"] = []
    return out


def breakdown(rows, rank: str, top: int) -> list[dict]:
    """[{key, <metric>: value, ...}] ranked by `rank`, the top `top` (a page's '' remainder left out)."""
    by: dict = {}
    for r in rows:
        if r["key"] == "":
            continue
        by.setdefault(r["key"], {"key": r["key"]})[r["metric"]] = float(r["value"])
    out = sorted(by.values(), key=lambda x: (-x.get(rank, 0), x["key"]))
    return out[:top]


def shape(cov, series, sections, channels, pages, events, window, newest, days: int) -> dict:
    s = [{"day": r["day"].isoformat(), "readers": int(r["readers"]), "us_sessions": int(r["us_sessions"]),
          "hours": round(float(r["seconds"]) / 3600, 1), "views": int(r["views"]),
          "all_sessions": int(r["all_sessions"])} for r in series]
    users = {r["scope"]: int(r["value"]) for r in window}
    ending = window[0]["ending"].isoformat() if window else None
    ev = {e["key"]: int(e.get("eventCount", 0)) for e in breakdown(events, "eventCount", 50)}
    return {
        "collected": True, "window_days": days, "coverage": cov,
        "property": PROPERTY, "stream_id": STREAM_ID,
        "fetched_at": newest["fetched_at"].isoformat() if newest and newest["fetched_at"] else None,
        "days": s,
        "totals": {"readers": sum(d["readers"] for d in s), "us_sessions": sum(d["us_sessions"] for d in s),
                   "hours": round(sum(d["hours"] for d in s), 1), "views": sum(d["views"] for d in s),
                   "all_sessions": sum(d["all_sessions"] for d in s)},
        # Exact users over the window, when the job fetched that window (7, 30, 90); else None.
        "users": {"us": users.get("us"), "all": users.get("total"), "ending": ending} if users else None,
        "sections": [{"section": x["key"], "readers": int(x.get("engagedSessions", 0)), "views": int(x.get("screenPageViews", 0)),
                      "hours": round(x.get("userEngagementDuration", 0) / 3600, 1)}
                     for x in breakdown(sections, "userEngagementDuration", 25)],
        "channels": [{"channel": x["key"], "readers": int(x.get("engagedSessions", 0)), "sessions": int(x.get("sessions", 0))}
                     for x in breakdown(channels, "engagedSessions", 15)],
        "pages": [{"path": x["key"], "views": int(x.get("screenPageViews", 0)),
                   "hours": round(x.get("userEngagementDuration", 0) / 3600, 1)}
                  for x in breakdown(pages, "screenPageViews", 25)],
        "events": [{"event": e, "label": EVENT_LABELS.get(e, e), "count": ev.get(e, 0)} for e in EVENTS],
    }
