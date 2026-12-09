"""Fetch Google Analytics (GA4) into Postgres for /admin/usage's Analytics tab (modules/ga4usage).

Runs nightly in its OWN container, with the service-account key mounted into that run only, never
into the long-running api (which reads the tables and never calls Google). The line reads
HC_URL_GA_USAGE from the checkout's .env, as scripts/usage-rollup.sh reads its HC_URL_*:

  15 6 * * * cd /home/ubuntu/databook && { [ ! -f .env ] || . ./.env; } && if docker compose run --rm --no-deps -T -v "$PWD/secrets/ga4:/run/ga4:ro" api python build_ga_usage.py --apply </dev/null >> scripts/ga-usage.cron.log 2>&1; then curl -fsS -m 10 --retry 3 -o /dev/null "$HC_URL_GA_USAGE"; else curl -fsS -m 10 --retry 3 -o /dev/null "$HC_URL_GA_USAGE/fail"; fi

Each run re-fetches the last REFRESH_DAYS complete days (GA revises about 72 hours back) and the
exact users of each window to yesterday. `--since YYYY-MM-DD` backfills from that day (once, on the
first deploy: --since 2026-06-01). Every fetched day is replaced whole, in ONE transaction; a dry run
(the default) fetches and reports, and touches the database not at all (no DDL before the --apply check).

The key: GA4_KEY_FILE (default /run/ga4/key.json), a service account with Viewer on property
285203392 and scope analytics.readonly. A missing key, a GA error, or a run that fetched no rows for
a day fails the run (exit 1), so the healthcheck's /fail fires: never a quiet zero.

Guarded by test_ga_usage.py.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from modules import dbcreds, ga4usage as ga, mcpprivate
except ImportError:                                  # pragma: no cover
    import dbcreds, mcpprivate  # noqa: E401
    import ga4usage as ga
try:
    from config import Config
except ImportError:
    Config = None

KEY_FILE = os.environ.get("GA4_KEY_FILE", "/run/ga4/key.json")
SCOPE = "https://www.googleapis.com/auth/analytics.readonly"
URL = f"https://analyticsdata.googleapis.com/v1beta/properties/{ga.PROPERTY}:runReport"


def session(key_file: str = KEY_FILE):
    """An authorized session (google-auth; read-only scope). Raises if the key is missing."""
    if not os.path.isfile(key_file):
        raise FileNotFoundError(f"no GA4 key at {key_file}: mount it (see this file's cron line)")
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2 import service_account
    return AuthorizedSession(service_account.Credentials.from_service_account_file(key_file, scopes=[SCOPE]))


def report(post, body: dict) -> dict:
    """One report, every page of it (GA answers at most `limit` rows; rowCount says how many there are)."""
    out, offset = None, 0
    while True:
        r = post(dict(body, offset=offset))
        if "error" in r:
            return r
        if out is None:
            out = r
        else:
            out["rows"] = out.get("rows", []) + r.get("rows", [])
        offset += len(r.get("rows", []))
        if not r.get("rows") or offset >= int(r.get("rowCount", 0)):
            return out


def fetch(post, start: dt.date, end: dt.date) -> dict:
    """Everything one run writes, from GA: {"daily": [(day, scope, key, metric, value)…],
    "window": [(ending, days, scope, metric, value)…], "days": [day…]}. `post(body) -> dict` calls GA."""
    daily = []
    for scope, body in ga.daily_requests(start.isoformat(), end.isoformat()).items():
        dims = [d["name"] for d in body["dimensions"]]
        mets = [m["name"] for m in body["metrics"]]
        daily += ga.daily_values(scope, ga.rows_of(report(post, body), dims, mets))
    window = []
    for (n, scope), body in ga.window_requests(end).items():
        rows = ga.rows_of(post(body), [], ["activeUsers"])
        window.append((end, n, scope, "activeUsers", rows[0]["activeUsers"] if rows else 0.0))
    return {"daily": daily, "window": window, "days": ga.days_between(start, end)}


async def write(conn, got: dict, apply: bool) -> dict:
    """Replace each fetched day whole, in one transaction. A day GA gave nothing for fails the run
    (outside the known tag gap): bots alone visit every day, so an empty day is a broken fetch."""
    days = got["days"]
    with_rows = {r[0] for r in got["daily"] if r[1] == "total"}
    # The tag-gap days (ga.TAG_GAPS) may be empty: the tag was broken, which the page says.
    gaps = set(ga.gap_days(days[0], days[-1]))
    empty = [d.isoformat() for d in days if d not in with_rows and d.isoformat() not in gaps]
    res = {"days": len(days), "from": days[0].isoformat(), "to": days[-1].isoformat(),
           "daily_rows": len(got["daily"]), "window_rows": len(got["window"])}
    if empty:
        return {"status": "fail", "error": f"GA returned nothing for {', '.join(empty[:5])}"
                + (f" and {len(empty) - 5} more" if len(empty) > 5 else ""), **res}
    if not apply:
        return {"status": "dry-run", **res}
    async with conn.transaction():
        for stmt in [x.strip() for x in ga.DDL.split(";") if x.strip()]:
            await conn.execute(stmt)
        await conn.execute("DELETE FROM ga_usage_daily WHERE day = ANY($1::date[])", days)
        await conn.copy_records_to_table("ga_usage_daily", records=got["daily"],
                                         columns=["day", "scope", "key", "metric", "value"])
        for w in got["window"]:
            await conn.execute("INSERT INTO ga_usage_window (ending, days, scope, metric, value) VALUES ($1,$2,$3,$4,$5) "
                               "ON CONFLICT (ending, days, scope, metric) DO UPDATE SET value = EXCLUDED.value", *w)
        await conn.executemany("INSERT INTO ga_usage_runs (day, stream_id) VALUES ($1, $2) "
                               "ON CONFLICT (day) DO UPDATE SET fetched_at = now(), stream_id = EXCLUDED.stream_id",
                               [(d, ga.STREAM_ID) for d in days])
        # Who reads what stays away from the open MCP's role (modules/mcpprivate proves it).
        res["mcp_revoked"] = await mcpprivate.revoke(conn, ga.TABLES)
    return {"status": "ok", **res}


def window_of(today: dt.date, since: dt.date | None) -> tuple[dt.date, dt.date]:
    end = today - dt.timedelta(days=1)
    start = since or end - dt.timedelta(days=ga.REFRESH_DAYS - 1)
    if start > end:
        raise SystemExit(f"--since {start} is after yesterday ({end})")
    return start, end


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="write (default: dry run)")
    ap.add_argument("--since", type=dt.date.fromisoformat, help="backfill from this day (YYYY-MM-DD)")
    args = ap.parse_args()
    start, end = window_of(dt.date.today(), args.since)
    s = session()

    def post(body):
        r = s.post(URL, json=body, timeout=60)
        return r.json()

    got = fetch(post, start, end)
    import asyncpg
    cfg = getattr(Config, "db", {}) if Config else {}
    conn = await asyncpg.connect(**dbcreds.settings(cfg))
    try:
        res = await write(conn, got, args.apply)
    finally:
        await conn.close()
    for k, v in res.items():
        print(f"{k:12s}: {v}")
    if res["status"] == "fail":
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
