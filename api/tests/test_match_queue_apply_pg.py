"""MatchQueue.apply_live's bound UPDATE against a REAL Postgres (review 2026-11-20 L23: it
was tested only on Python fakes, which cannot tell whether the SQL binds, casts and
refuses as written). Both crosswalks a MatchQueue writes: NYCHA (text key) and the
org register (integer key, its own SET clause reusing $2).

Runs only when ASK_TEST_PG_DSN names a throwaway database (CI sets it with REQUIRE_PG=1;
test_ci_runs_the_postgres_tests.py). Each test creates and drops its own table:
    docker run -d --rm --name mqpg -e POSTGRES_PASSWORD=x -p 127.0.0.1:55432:5432 postgres:17-alpine
    ASK_TEST_PG_DSN=postgresql://postgres:x@127.0.0.1:55432/postgres python3 -m pytest tests/test_match_queue_apply_pg.py
"""
import asyncio
import importlib.util
import os

import pytest

asyncpg = pytest.importorskip("asyncpg")
DSN = os.environ.get("ASK_TEST_PG_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="ASK_TEST_PG_DSN not set (needs a throwaway Postgres)")

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), ".."))


def _rq():
    spec = importlib.util.spec_from_file_location("reviewqueue_apply_pg", os.path.join(ROOT, "modules", "reviewqueue.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rq = _rq()

NYCHA = """
CREATE TABLE nycha_vendor_crosswalk (
    nycha_vendor_name text PRIMARY KEY, passport_supplier_id text, passport_vendor_name text,
    confidence text DEFAULT 'exact', match_source text DEFAULT 'normalized-name',
    match_score double precision, derived_at timestamptz DEFAULT now(),
    curated boolean DEFAULT false, curated_note text, candidate_supplier_id text);
INSERT INTO nycha_vendor_crosswalk (nycha_vendor_name, candidate_supplier_id, confidence, match_score)
VALUES ('ACME CORP', '111', 'fuzzy-review', 0.9), ('EMPTY CORP', NULL, 'fuzzy-review', 0.5);
"""

ORG = """
CREATE TABLE org_vendor_crosswalk (
    org_id integer NOT NULL PRIMARY KEY, org_name text, matched_variant text,
    passport_supplier_id text, candidate_supplier_id text, vendor_name text,
    match_tier text NOT NULL, match_score double precision,
    curated boolean NOT NULL DEFAULT false, curated_note text, derived_at timestamptz NOT NULL DEFAULT now());
INSERT INTO org_vendor_crosswalk (org_id, org_name, candidate_supplier_id, match_tier, match_score)
VALUES (42, 'Acme Inc', '111', 'fuzzy', 0.9);
"""


def run(ddl, table, body):
    async def go():
        conn = await asyncpg.connect(DSN)
        try:
            await conn.execute(f"DROP TABLE IF EXISTS {table}")
            await conn.execute(ddl)
            return await body(conn)
        finally:
            await conn.execute(f"DROP TABLE IF EXISTS {table}")
            await conn.close()
    return asyncio.run(go())


def _d(item, verb, seen=None, sig="s"):
    return rq.Decision(item_id=item, verb=verb, actor="person:1", proposal_sig=sig if seen is not None else "",
                       seen=seen)


def test_a_bound_yes_links_the_supplier_it_was_shown_and_nothing_else():
    q = rq.NychaVendorQueue()

    async def body(conn):
        # shown 222, the row proposes 111: refused, the row untouched
        with pytest.raises(rq.ProposalChanged):
            await q.apply_live(conn, _d("ACME CORP", rq.ACCEPT, seen="222"))
        r = await conn.fetchrow("SELECT * FROM nycha_vendor_crosswalk WHERE nycha_vendor_name = 'ACME CORP'")
        assert (r["passport_supplier_id"], r["candidate_supplier_id"], r["curated"]) == (None, "111", False)
        # shown 111 (as an int, the shape a page posts back): linked, curated, the builder's tiers set
        out = await q.apply_live(conn, _d("ACME CORP", rq.ACCEPT, seen=111))
        assert out == {"applied": True, "linked": "111"}
        r = await conn.fetchrow("SELECT * FROM nycha_vendor_crosswalk WHERE nycha_vendor_name = 'ACME CORP'")
        assert (r["passport_supplier_id"], r["candidate_supplier_id"], r["curated"]) == ("111", None, True)
        assert (r["confidence"], r["match_source"]) == ("curated", "review-decision")
        # a changed mind (NO, bound to the same 111 now in the link column): the candidate is kept, unlinked
        out = await q.apply_live(conn, _d("ACME CORP", rq.REJECT, seen="111"))
        assert out == {"applied": True, "linked": None}
        r = await conn.fetchrow("SELECT * FROM nycha_vendor_crosswalk WHERE nycha_vendor_name = 'ACME CORP'")
        assert (r["passport_supplier_id"], r["candidate_supplier_id"]) == (None, "111")
    run(NYCHA, "nycha_vendor_crosswalk", body)


def test_a_yes_on_a_row_with_no_supplier_refuses_and_a_vanished_row_applies_nothing():
    q = rq.NychaVendorQueue()

    async def body(conn):
        with pytest.raises(ValueError):
            await q.apply_live(conn, _d("EMPTY CORP", rq.ACCEPT))           # unbound, no id at all
        assert await q.apply_live(conn, _d("GONE CORP", rq.ACCEPT, seen="111")) == {"applied": False, "linked": None}
    run(NYCHA, "nycha_vendor_crosswalk", body)


def test_the_org_register_binds_too_and_sets_its_own_tiers():
    q = rq.OrgVendorQueue()

    async def body(conn):
        with pytest.raises(rq.ProposalChanged):
            await q.apply_live(conn, _d("42", rq.ACCEPT, seen="999"))
        assert await q.apply_live(conn, _d("42", rq.ACCEPT, seen="111")) == {"applied": True, "linked": "111"}
        assert await conn.fetchval("SELECT match_tier FROM org_vendor_crosswalk WHERE org_id = 42") == "curated"
        assert await q.apply_live(conn, _d("42", rq.REJECT, seen="111")) == {"applied": True, "linked": None}
        assert await conn.fetchval("SELECT match_tier FROM org_vendor_crosswalk WHERE org_id = 42") == "rejected"
    run(ORG, "org_vendor_crosswalk", body)
