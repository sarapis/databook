"""The scheduler: Alix's review lows of 2026-11-14, L32 and L33 (L34 is in test_completeness_check.py).

L32: _CsvTextStream held lines until the quotes balanced, bounded only by csv's process-wide
field limit, which /import-csv raises to sys.maxsize: one stray quote then buffered the rest
of the file. Its own bound now refuses the record, naming the line it began on.

L33: the hooks-pending marker lives in dataset_registry.last_error, and a later ingest
failure overwrote it, so the owed hooks were forgotten. An ingest write now keeps the marker
as the first line; only the hooks themselves clear it. The SQL runs against a real Postgres
(ASK_TEST_PG_DSN, a throwaway server; CI sets it).
"""
import asyncio
import csv
import os
import sys

import pytest

import data_scheduler as s

DSN = os.environ.get("ASK_TEST_PG_DSN")


# ── L32 ─────────────────────────────────────────────────────────────────────

def test_a_stray_quote_fails_at_the_streams_own_bound_even_with_csvs_limit_raised(monkeypatch):
    old = csv.field_size_limit()
    csv.field_size_limit(sys.maxsize)              # what /import-csv does to this process
    try:
        monkeypatch.setattr(s._CsvTextStream, "MAX_OPEN_RECORD", 10_000)
        stream = s._CsvTextStream()
        assert stream.feed('id,name\n1,ok\n2,"stray\n') == [["id", "name"], ["1", "ok"]]
        with pytest.raises(csv.Error, match="starting on line 3") as e:
            for _ in range(1000):                  # the rest of the file: ~50 KB of plain rows
                stream.feed("3,plain row with no quote at all, padding padding\n")
        assert "10,000" in str(e.value)
        assert stream._record_len <= 10_000 + 60, "it stopped at the bound, not at the end of the file"
    finally:
        csv.field_size_limit(old)


def test_csvs_own_limit_still_applies_when_it_is_the_smaller(monkeypatch):
    stream = s._CsvTextStream()
    old = csv.field_size_limit(1000)
    try:
        stream.feed('a,"open\n')
        with pytest.raises(csv.Error, match="1,000"):
            for _ in range(100):
                stream.feed("x" * 50 + "\n")
    finally:
        csv.field_size_limit(old)


def test_a_long_but_closed_quoted_record_is_fine():
    stream = s._CsvTextStream()
    rows = stream.feed('a,"' + "line\n" * 2000 + '",b\n') + stream.close()
    assert len(rows) == 1 and rows[0][2] == "b"


# ── L33 ─────────────────────────────────────────────────────────────────────

class _Conn:
    def __init__(self):
        self.sql = []

    async def execute(self, sql, *a):
        self.sql.append((sql, a))


def test_update_registry_writes_last_error_through_the_marker_keeper():
    conn = _Conn()
    asyncio.run(s.update_registry(conn, 7, last_checked_at=None, last_error="HTTP 503"))
    sql, args = conn.sql[0]
    assert "last_error = CASE WHEN last_error LIKE 'post-ingest hooks%'" in sql and args == (7, None, "HTTP 503")
    asyncio.run(s.update_registry(conn, 7, row_count=5))
    assert "last_error" not in conn.sql[1][0], "a write that names no error leaves it alone"


pg = pytest.mark.skipif(not DSN, reason="ASK_TEST_PG_DSN not set (needs a throwaway Postgres)")


def _with_registry(body):
    async def go():
        import asyncpg
        conn = await asyncpg.connect(DSN)
        try:
            await conn.execute("CREATE TEMP TABLE dataset_registry (id int PRIMARY KEY, table_name text, "
                               "is_active boolean DEFAULT true, last_error text, last_checked_at timestamptz)")
            await conn.execute("INSERT INTO dataset_registry (id, table_name) VALUES (7, 'hooked_t')")
            await body(conn)
        finally:
            await conn.close()
    asyncio.run(go())


async def _err(conn):
    return await conn.fetchval("SELECT last_error FROM dataset_registry WHERE id = 7")


@pg
def test_an_ingest_failure_after_owed_hooks_keeps_them_owed_and_the_rerun_clears_only_the_marker(monkeypatch):
    ran = []

    async def hook(conn):
        ran.append(1)
    monkeypatch.setitem(s.POST_INGEST_HOOKS, "hooked_t", [hook])

    async def body(conn):
        await s._set_hooks_marker(conn, "hooked_t", "post-ingest hooks failed: x (re-run next cycle)")
        await s.update_registry(conn, 7, last_error="HTTP 503 from Socrata")          # the next cycle's ingest fails
        assert await _err(conn) == "post-ingest hooks failed: x (re-run next cycle)\nHTTP 503 from Socrata"
        await s.update_registry(conn, 7, last_error="timeout")                         # and again: replaced, marker kept
        assert await _err(conn) == "post-ingest hooks failed: x (re-run next cycle)\ntimeout"
        assert await s.rerun_pending_hooks(conn) == ["hooked_t"] and ran == [1], "the owed hooks are found and run"
        assert await _err(conn) == "timeout", "the hooks passed: their marker goes, the ingest's error stays"
        await s.update_registry(conn, 7, last_error=None)                              # an ingest succeeds
        assert await _err(conn) is None
    _with_registry(body)


@pg
def test_a_success_write_keeps_an_owed_marker_until_the_hooks_clear_it(monkeypatch):
    async def body(conn):
        await s._set_hooks_marker(conn, "hooked_t", "post-ingest hooks pending since X (not finished)")
        await s.update_registry(conn, 7, last_error=None)
        assert await _err(conn) == "post-ingest hooks pending since X (not finished)"
        await s._set_hooks_marker(conn, "hooked_t", None)
        assert await _err(conn) is None
        await s.update_registry(conn, 7, last_error="plain error")                     # no marker: written as is
        assert await _err(conn) == "plain error"
        await s._set_hooks_marker(conn, "hooked_t", None)
        assert await _err(conn) == "plain error", "a clear never wipes another error"
    _with_registry(body)


@pg
def test_a_marker_for_a_table_with_no_hooks_any_more_is_cleared_not_kept_forever(monkeypatch):
    monkeypatch.delitem(s.POST_INGEST_HOOKS, "hooked_t", raising=False)

    async def body(conn):
        await s._set_hooks_marker(conn, "hooked_t", "post-ingest hooks failed: gone")
        assert await s.rerun_pending_hooks(conn) == ["hooked_t"]
        assert await _err(conn) is None
    _with_registry(body)
