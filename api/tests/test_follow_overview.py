"""/admin/people's following stats (owner, 2026-12-07): who follows what, counted.

Pinned:
  - the endpoint is a signed-in ADMIN's, under /restricted (never the edge-cached /oce/), never cached;
  - it carries counts and the follows' own labels, never an address, a hash or a person id
    (the real-Postgres test seeds addresses and looks for them in the answer);
  - a `near` follow is counted but never ranked: its target is one person's own place;
  - the counts mean what the page says: active / waiting / stopped, by email vs signed in, readers
    by account and cadence, week by week;
  - each follower on the people list carries its active follows by kind.

The Postgres test needs ASK_TEST_PG_DSN (a throwaway server), as test_follows_review_lows.py; CI sets it.
"""
import asyncio
import datetime as dt
import importlib.util
import json
import os

import pytest

import routers.follows as r

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DSN = os.environ.get("ASK_TEST_PG_DSN")
NOW = dt.datetime(2026, 12, 7, 12, 0, tzinfo=dt.timezone.utc)


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, "api", *path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


fl = _load("_follows_overview", "modules", "follows.py")


def _read(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


# ── the endpoint's door ──────────────────────────────────────────────────────

def test_the_overview_needs_a_signed_in_admin_and_is_never_cached():
    src = _read("api", "routers", "follows.py")
    body = src[src.index("async def admin_overview"):src.index("async def admin_followers")]
    assert '@router.get("/restricted/follows/overview"' in src, "under /restricted, never the edge-cached /oce/"
    assert "/oce/follows/overview" not in src
    assert 'await gate(request, "admin")' in body and "if person is None" in body, \
        "the machine key alone must not read who follows what"
    assert "headers=NO_STORE" in body
    assert "logger" not in body and "print(" not in body, "nothing about followers goes to a log"


def test_the_mcp_never_reads_the_overview():
    """The follow tables are REVOKEd from the MCP role (fl.ensure); no MCP tool names the endpoint."""
    mcp = os.path.join(ROOT, "api", "mcp_server.py")
    if os.path.exists(mcp):
        assert "follows/overview" not in _read("api", "mcp_server.py")
    assert "follow" in fl.TABLES


# ── the shape ────────────────────────────────────────────────────────────────

def _krow(kind, **n):
    base = {k: 0 for k in ("active", "waiting", "stopped", "by_email", "signed_in", "feed_only", "readers", "targets",
                           "started_7d", "stopped_7d")}
    return {"kind": kind, **base, **n}


def test_kinds_come_in_the_kinds_files_order_with_their_top_targets_and_near_is_never_ranked():
    kinds = [_krow("near", active=4, readers=4), _krow("org", active=2, readers=2), _krow("title", active=9, readers=5),
             _krow("retired_kind", active=1)]
    top = [{"kind": "title", "target": "70467", "label": "Captain", "followers": 3},
           {"kind": "title", "target": "70210", "label": "", "followers": 2},
           {"kind": "org", "target": "12", "label": "Department of Correction", "followers": 2}]
    readers = {"readers": 7, "with_account": 6}
    weeks = [{"week": dt.date(2026, 12, 7), "started": 3, "stopped": 1, "active": 15, "new_readers": 2}]
    out = fl.overview(kinds, readers, weeks, top)
    assert [k["kind"] for k in out["kinds"]] == ["title", "org", "near", "retired_kind"], "the kinds file's order, unknown last"
    title = out["kinds"][0]
    assert title["name"] == "Title" and [t["target"] for t in title["top"]] == ["70467", "70210"]
    assert title["top"][1]["label"] == "title 70210", "an unlabelled target still says what it is"
    near = next(k for k in out["kinds"] if k["kind"] == "near")
    assert near["ranked"] is False and near["top"] == []
    assert out["totals"]["active"] == 16 and "readers" not in out["totals"], "readers are not summed across kinds"
    assert out["readers"] == readers and out["weeks"][0]["week"] == "2026-12-07"


def test_every_kind_has_its_own_name_on_the_admin_page():
    names = [fl.kind_name(k) for k in fl.KINDS]
    assert len(set(names)) == len(names), "four kinds share the noun 'search': each needs its own admin name"


def test_the_ranking_query_skips_the_unranked_kinds():
    """Whether an address leaves is the real-Postgres test's (it seeds addresses and looks for them)."""
    assert "kind <> ALL($1::text[])" in fl.OVERVIEW_TOP_SQL and "near" in fl.UNRANKED_KINDS


def test_each_follower_carries_its_active_follows_by_kind():
    t = lambda d: NOW - dt.timedelta(days=d)
    row = lambda kind, confirmed=None, stopped=None: {
        "email_hash": "a", "email": "a@x.org", "person_id": None, "kind": kind, "target": "1", "label": "",
        "created_at": t(1), "confirmed_at": confirmed, "unsubscribed_at": stopped}
    e = fl.followers([row("org", t(1)), row("title", t(1)), row("title", t(1)), row("title"), row("org", t(2), t(1))])[0]
    assert e["kinds"] == {"title": 2, "org": 1}, "active only, most first"
    assert list(e["kinds"]) == ["title", "org"]


# ── on a real Postgres ───────────────────────────────────────────────────────

pg = pytest.mark.skipif(not DSN, reason="ASK_TEST_PG_DSN not set (needs a throwaway Postgres)")
DB = "follow_overview_test"


class _Keep:
    def __init__(self, conn):
        self._c = conn

    def __getattr__(self, name):
        return getattr(self._c, name)

    async def close(self):
        pass


async def _db():
    import asyncpg
    admin = await asyncpg.connect(DSN)
    try:
        await admin.execute(f"DROP DATABASE IF EXISTS {DB}")
        await admin.execute(f"CREATE DATABASE {DB}")
    finally:
        await admin.close()
    conn = await asyncpg.connect(f"{DSN.rsplit('/', 1)[0]}/{DB}")
    await fl.ensure(conn)
    return conn


async def _drop():
    import asyncpg
    admin = await asyncpg.connect(DSN)
    try:
        await admin.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
    finally:
        await admin.close()


async def _follow(conn, email, kind, target, *, label="", person=None, by_email=True, confirmed_days=1,
                  stopped_days=None, delivery="digest"):
    """One follow row, as the routes write them: by email (a confirm_hash) or signed in; a stop blanks the address."""
    h = "" if stopped_days is not None else f"h-{email}"
    e = "" if stopped_days is not None else email
    return await conn.fetchval(
        "INSERT INTO follow (kind, target, label, delivery, person_id, email, email_hash, confirm_hash, created_at, "
        "confirmed_at, unsubscribed_at) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, now() - interval '30 days', "
        "CASE WHEN $9::int IS NULL THEN NULL ELSE now() - make_interval(days => $9::int) END, "
        "CASE WHEN $10::int IS NULL THEN NULL ELSE now() - make_interval(days => $10::int) END) RETURNING id",
        kind, target, label, delivery, person, e, h, (os.urandom(32).hex() if by_email else None),
        confirmed_days, stopped_days)


@pg
def test_the_overview_counts_on_a_real_store_and_names_no_one(monkeypatch):
    async def body(conn):
        # ann: an account, signed in, follows two titles and an org; weekly.
        await _follow(conn, "ann@example.org", "title", "70467", label="Captain", person=1, by_email=False)
        await _follow(conn, "ann@example.org", "title", "70210", label="Police Officer", person=1, by_email=False)
        await _follow(conn, "ann@example.org", "org", "12", label="Department of Correction", person=1, by_email=False,
                      confirmed_days=20)
        await conn.execute("INSERT INTO follow_reader (email_hash, cadence) VALUES ('h-ann@example.org', 'weekly')")
        # bob: by email, confirmed, no account yet; the same title; and a place of his own (never ranked).
        await _follow(conn, "bob@example.org", "title", "70467", label="Captain")
        await _follow(conn, "bob@example.org", "near", "p1", label="Within ½ mile of Home", delivery="none")
        # cy: feed only; one org.
        await _follow(conn, "cy@example.org", "org", "12", label="Department of Correction", person=3, delivery="none")
        # dee: asked, never confirmed.
        await _follow(conn, "dee@example.org", "title", "70467", confirmed_days=None)
        # a stopped follow: its address is gone.
        await _follow(conn, "eve@example.org", "title", "70467", confirmed_days=10, stopped_days=2)

        async def admin_gate(request, role, scope=None, **kw):
            assert role == "admin"
            return None, object()
        monkeypatch.setattr(r, "gate", admin_gate)
        resp = await r.admin_overview(None)
        assert resp.headers["cache-control"] == r.NO_STORE["Cache-Control"]
        raw = resp.body.decode()
        for private in ("ann@", "bob@", "cy@", "dee@", "eve@", "h-ann", "person_id", "Home"):
            assert private not in raw, f"{private!r} must not be in the overview"
        o = json.loads(raw)["overview"]
        kinds = {k["kind"]: k for k in o["kinds"]}
        t = kinds["title"]
        assert (t["active"], t["waiting"], t["stopped"]) == (3, 1, 1)
        assert (t["by_email"], t["signed_in"], t["readers"], t["targets"]) == (1, 2, 2, 2)
        assert [(x["target"], x["followers"], x["label"]) for x in t["top"]] == [("70467", 2, "Captain"),
                                                                                ("70210", 1, "Police Officer")]
        assert kinds["org"]["top"] == [{"target": "12", "followers": 2, "label": "Department of Correction"}]
        assert kinds["near"]["active"] == 1 and kinds["near"]["top"] == [] and kinds["near"]["ranked"] is False
        assert kinds["near"]["feed_only"] == 1
        rd = o["readers"]
        assert (rd["readers"], rd["with_account"], rd["without_account"]) == (3, 2, 1)
        assert (rd["weekly"], rd["daily"], rd["no_email"]) == (1, 1, 1), "ann weekly, bob daily by default, cy feed only"
        assert (rd["one_follow"], rd["two_to_five"], rd["over_five"], rd["several_kinds"]) == (1, 2, 0, 2)
        assert rd["waiting_only"] == 1 and rd["most_follows"] == 3
        assert len(o["weeks"]) == fl.OVERVIEW_WEEKS
        this_week = o["weeks"][-1]
        assert this_week["active"] == 6, "every follow confirmed and not stopped by the end of this week"
        assert sum(w["started"] for w in o["weeks"]) == 7 and sum(w["stopped"] for w in o["weeks"]) == 1
        assert sum(w["new_readers"] for w in o["weeks"]) == 3, "the stopped reader's address is gone"

    async def go():
        conn = await _db()
        try:
            async def keep():
                return _Keep(conn)
            monkeypatch.setattr(r, "_conn", keep)
            await body(conn)
        finally:
            await conn.close()
            await _drop()
    asyncio.run(go())
