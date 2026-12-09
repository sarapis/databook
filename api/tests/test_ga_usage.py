"""Google Analytics for /admin/usage (modules/ga4usage, build_ga_usage.py, routers/usage.py /analytics).
What holds:
- every request GA gets is filtered to ONE stream (a hit before 2026-12-02 was sent to two);
- users are fetched per window, never summed from days; pages keep the most viewed per day and the
  rest still add up;
- a day GA gave nothing for fails the run, except inside the known tag gap; a dry run writes nothing;
- the tables are REVOKEd from the open MCP's role; the api never calls Google (only the job does).
The Postgres tests need ASK_TEST_PG_DSN (a throwaway server), as test_usage.py."""
import asyncio
import datetime as dt
import importlib.util
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DSN = os.environ.get("ASK_TEST_PG_DSN")


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *path))
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


def _read(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


ga = _load("_ga4usage", "api", "modules", "ga4usage.py")
mcpprivate = _load("_mcpprivate_ga", "api", "modules", "mcpprivate.py")
D = dt.date


def _job():
    b = _load("_build_ga_usage", "api", "build_ga_usage.py")
    b.ga, b.mcpprivate = ga, mcpprivate        # conftest mocks `modules`: use the real ones
    return b


# ── the requests ────────────────────────────────────────────────────────────

def _stream(body):
    ex = body["dimensionFilter"]["andGroup"]["expressions"]
    return [e["filter"] for e in ex]


def test_every_request_is_one_stream_and_all_but_total_are_the_us():
    bodies = list(ga.daily_requests("2026-12-01", "2026-12-06").items()) + \
        [(f"window-{k[1]}", v) for k, v in ga.window_requests(D(2026, 12, 6)).items()]
    for scope, body in bodies:
        f = _stream(body)
        assert {"fieldName": "streamId", "stringFilter": {"value": ga.STREAM_ID}} in f, scope
        us = {"fieldName": "country", "stringFilter": {"value": "United States"}} in f
        assert us == (scope not in ("total", "window-total")), scope
    assert ga.STREAM_ID == "2778222570"
    ev = _stream(ga.daily_requests("2026-12-01", "2026-12-06")["event"])
    assert {"fieldName": "eventName", "inListFilter": {"values": list(ga.EVENTS)}} in ev


def test_users_are_fetched_per_window_to_yesterday():
    w = ga.window_requests(D(2026, 12, 6))
    assert set(w) == {(n, s) for n in (7, 30, 90) for s in ("total", "us")}
    assert w[(7, "us")]["dateRanges"] == [{"startDate": "2026-11-30", "endDate": "2026-12-06"}]
    assert [m["name"] for m in w[(30, "total")]["metrics"]] == ["activeUsers"]
    assert "activeUsers" not in ga.SERIES_SQL        # never summed from days


def _resp(rows):
    return {"rowCount": len(rows), "rows": [{"dimensionValues": [{"value": v} for v in r[0]],
                                              "metricValues": [{"value": str(v)} for v in r[1]]} for r in rows]}


def test_pages_keep_the_most_viewed_per_day_and_the_rest_still_adds_up(monkeypatch):
    monkeypatch.setattr(ga, "PAGES_PER_DAY", 2)
    rows = ga.rows_of(_resp([(["20261205", "/a"], [10, 60]), (["20261205", "/b"], [5, 30]), (["20261205", "/c"], [3, 6]),
                             (["20261205", "/d"], [1, 1])]), ["date", "pagePath"], ["screenPageViews", "userEngagementDuration"])
    out = {(r[2], r[3]): r[4] for r in ga.daily_values("page", rows)}
    assert out[("/a", "screenPageViews")] == 10 and out[("/b", "screenPageViews")] == 5
    assert out[("", "screenPageViews")] == 4 and ("/c", "screenPageViews") not in out
    assert sum(v for (k, m), v in out.items() if m == "screenPageViews") == 19


def test_a_bearer_link_in_gas_history_is_stored_only_as_its_template():
    # GA recorded the /follow/ links until #1651; a backfill pulls that history. No link is kept.
    rows = ga.rows_of(_resp([(["20260710", "/follow/manage/h1abc/sigxyz"], [2, 20]),
                             (["20260710", "/follow/manage/h2def/sigqrs"], [1, 5]),
                             (["20260710", "/follow/confirm/tok_abcdefghijkl"], [1, 3]),
                             (["20260710", "/follow/zzz/secret"], [1, 1]),
                             (["20260710", "/a/signin-key-123"], [1, 1]),
                             (["20260710", "/jobs"], [9, 90])]),
                      ["date", "pagePath"], ["screenPageViews", "userEngagementDuration"])
    out = {(r[2], r[3]): r[4] for r in ga.daily_values("page", rows)}
    keys = {k for k, _ in out}
    assert keys == {"/follow/manage/…", "/follow/confirm/…", "/follow/…", "/a/…", "/jobs"}
    assert out[("/follow/manage/…", "screenPageViews")] == 3
    assert not any(t in k for k in keys for t in ("sig", "tok_", "h1abc", "secret", "key-123"))


def test_the_key_paths_are_the_pages_that_load_no_analytics():
    import re
    head = open(os.path.join(ROOT, "app", "resources", "views", "sub", "head.blade.php")).read()
    listed = re.search(r"\$dbKeyPage = request\(\)->is\(([^)]*)\)", head).group(1)
    pats = {"/" + p[:-1] for p in re.findall(r"'([^']+)'", listed)}
    assert pats == set(ga.KEY_PREFIXES), "ga4usage.KEY_PREFIXES must match sub/head's $dbKeyPage"


def test_a_ga_error_raises_never_reads_as_no_rows():
    with pytest.raises(RuntimeError):
        ga.rows_of({"error": {"message": "quota"}}, [], ["activeUsers"])


def test_the_job_pages_through_a_long_report():
    b = _job()
    calls = []

    def post(body):
        calls.append(body["offset"])
        rows = [(["20261201", f"/p{i}"], [1, 1]) for i in range(body["offset"], min(body["offset"] + 3, 7))]
        r = _resp(rows)
        r["rowCount"] = 7
        return r
    got = b.report(post, {"limit": 3})
    assert calls == [0, 3, 6] and len(got["rows"]) == 7


def test_the_tag_gap_is_named_inside_a_window():
    assert ga.gap_days(D(2026, 11, 15), D(2026, 11, 20)) == ["2026-11-15", "2026-11-16", "2026-11-17"]
    assert ga.gap_days(D(2026, 12, 1), D(2026, 12, 6)) == []
    cov = ga.coverage([{"day": "2026-11-17", "status": "ok"}, {"day": "2026-11-18", "status": "missing"}])
    assert cov["tag_broken"] == ["2026-11-17"] and cov["missing"] == ["2026-11-18"] and cov["ok"] == 1


def test_a_missing_key_fails_the_run():
    with pytest.raises(FileNotFoundError):
        _job().session("/nonexistent/key.json")


def test_only_the_job_calls_google():
    assert "analyticsdata.googleapis.com" in _read("api", "build_ga_usage.py")
    for d in ("routers", "modules"):
        for f in os.listdir(os.path.join(ROOT, "api", d)):
            if f.endswith(".py"):
                assert "analyticsdata" not in _read("api", d, f), f"{d}/{f}: the api reads the tables, never Google"


def test_the_job_runs_in_its_own_container_with_the_key_mounted_into_that_run_only():
    doc = _read("api", "build_ga_usage.py")
    assert 'docker compose run --rm --no-deps -T -v "$PWD/secrets/ga4:/run/ga4:ro" api python build_ga_usage.py --apply </dev/null' in doc
    assert "ga4" not in _read("docker-compose.yml"), "the long-running api never gets the key"


# ── on a real Postgres ──────────────────────────────────────────────────────

pg = pytest.mark.skipif(not DSN, reason="ASK_TEST_PG_DSN not set (needs a throwaway Postgres)")
DB = "ga_usage_test"


async def _db():
    import asyncpg
    admin = await asyncpg.connect(DSN)
    try:
        await admin.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
        await admin.execute(f"CREATE DATABASE {DB}")
        if not await admin.fetchval("SELECT 1 FROM pg_roles WHERE rolname = 'databook_mcp'"):
            await admin.execute("CREATE ROLE databook_mcp")
    finally:
        await admin.close()
    return await asyncpg.connect(f"{DSN.rsplit('/', 1)[0]}/{DB}")


async def _drop():
    import asyncpg
    admin = await asyncpg.connect(DSN)
    try:
        await admin.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
    finally:
        await admin.close()


def _fake_ga(empty_days=()):
    """A GA that answers every request from a small, fixed world (2 sections, 1 channel, 3 pages)."""
    def post(body):
        start = D.fromisoformat(body["dateRanges"][0]["startDate"])
        end = D.fromisoformat(body["dateRanges"][0]["endDate"])
        dims = [d["name"] for d in body["dimensions"]]
        mets = [m["name"] for m in body["metrics"]]
        us = any(e["filter"]["fieldName"] == "country" for e in body["dimensionFilter"]["andGroup"]["expressions"])
        if not dims:                                     # a window's users
            return _resp([([], [100 if us else 1000])])
        keys = {"contentGroup": ["Jobs", "Procurement"], "sessionDefaultChannelGroup": ["Organic Search"],
                "pagePath": ["/titles", "/", "/jobs"], "eventName": ["sign_up"]}
        rows = []
        for d in ga.days_between(start, end):
            if d.isoformat() in empty_days:
                continue
            for k in (keys[dims[1]] if len(dims) > 1 else [None]):
                rows.append(([d.strftime("%Y%m%d")] + ([k] if k else []), [10 if us else 50] * len(mets)))
        return _resp(rows)
    return post


def test_a_dry_run_touches_the_database_not_at_all():
    # CLAUDE.md: dry runs must touch nothing (no DDL before the --apply check).
    class Untouchable:
        def __getattr__(self, name):
            raise AssertionError(f"a dry run called conn.{name}")
    end = D(2026, 12, 6)
    got = _job().fetch(_fake_ga(), end - dt.timedelta(days=2), end)
    assert asyncio.run(_job().write(Untouchable(), got, apply=False))["status"] == "dry-run"


@pg
def test_the_job_writes_each_day_whole_and_the_api_reads_it_back():
    b = _job()

    async def run():
        conn = await _db()
        try:
            end = D.today() - dt.timedelta(days=1)
            start = end - dt.timedelta(days=6)
            got = b.fetch(_fake_ga(), start, end)
            dry = await b.write(conn, got, apply=False)
            assert dry["status"] == "dry-run" and await conn.fetchval("SELECT to_regclass('ga_usage_daily')") is None
            res = await b.write(conn, got, apply=True)
            assert res["status"] == "ok" and res["mcp_revoked"] is True
            for t in ga.TABLES:
                assert not await conn.fetchval("SELECT has_table_privilege('databook_mcp', $1, 'SELECT')", t)
            # Again: each day is replaced, not added to.
            assert (await b.write(conn, b.fetch(_fake_ga(), start, end), apply=True))["status"] == "ok"

            days = 7
            cov = ga.coverage(await conn.fetch(ga.COVERAGE_SQL, days))
            body = ga.shape(cov, await conn.fetch(ga.SERIES_SQL, days),
                            *[await conn.fetch(ga.BREAKDOWN_SQL, days, s) for s in ("section", "channel", "page", "event")],
                            await conn.fetch(ga.WINDOW_SQL, days), await conn.fetchrow(ga.NEWEST_SQL), days)
            assert cov["ok"] == 7 and cov["missing"] == []
            assert body["totals"]["readers"] == 70 and body["totals"]["all_sessions"] == 350
            assert body["users"] == {"us": 100, "all": 1000, "ending": end.isoformat()}
            assert [s["section"] for s in body["sections"]] == ["Jobs", "Procurement"] and body["sections"][0]["readers"] == 70
            assert {p["path"] for p in body["pages"]} == {"/titles", "/", "/jobs"}
            assert {e["event"]: e["count"] for e in body["events"]}["sign_up"] == 70
            assert body["users"] is not None and ga.shape(cov, [], [], [], [], [], [], None, 9)["users"] is None
        finally:
            await conn.close()
            await _drop()
    asyncio.run(run())


@pg
def test_a_day_ga_gave_nothing_for_fails_the_run_except_in_the_tag_gap():
    b = _job()

    async def run():
        conn = await _db()
        try:
            got = b.fetch(_fake_ga(empty_days={"2026-12-02"}), D(2026, 12, 1), D(2026, 12, 3))
            res = await b.write(conn, got, apply=True)
            assert res["status"] == "fail" and "2026-12-02" in res["error"]
            assert await conn.fetchval("SELECT to_regclass('ga_usage_daily')") is None     # nothing written
            got = b.fetch(_fake_ga(empty_days={"2026-11-10"}), D(2026, 11, 9), D(2026, 11, 11))
            assert (await b.write(conn, got, apply=True))["status"] == "ok"
        finally:
            await conn.close()
            await _drop()
    asyncio.run(run())
