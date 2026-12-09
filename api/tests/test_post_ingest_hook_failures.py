"""Post-ingest hook failures are ERRORs and are re-run (Alix's review 2026-11-10, M6).

A hook or index failure used to be print-only, AFTER the ingest was recorded as a
success (last_error = NULL), and an api stopped mid-hooks left no trace: the next cycle
saw "up to date" and never re-ran them. Now the registry row carries a
"post-ingest hooks …" marker from before the hooks start until they all pass, and
every cycle re-runs the hooks of each table still marked.
"""
import asyncio
import logging
from datetime import datetime, timezone

import pytest

import data_scheduler as s

T_OLD = datetime(2026, 11, 1, tzinfo=timezone.utc)
T_NEW = datetime(2026, 11, 9, tzinfo=timezone.utc)


class _Conn:
    def __init__(self, pending=()):
        self.sql, self.pending = [], list(pending)

    async def execute(self, sql, *a):
        self.sql.append((" ".join(sql.split()), a))

    async def fetch(self, sql, *a):
        self.sql.append((" ".join(sql.split()), a))
        return [{"table_name": t} for t in self.pending]

    async def fetchval(self, sql, *a):
        return 0

    def markers(self):
        """The last_error values written for the table, in order (None = cleared)."""
        out = []
        for sql, a in self.sql:
            if sql.startswith("UPDATE dataset_registry SET last_error = $2"):
                out.append(a[1])
            elif sql.startswith("UPDATE dataset_registry SET last_error = CASE") and "LIKE $2" in sql:
                out.append(None)          # a clear: the marker line goes (review 2026-11-14 L33)
        return out


async def _noop(*a, **k):
    return None


def _ingest(monkeypatch, conn, hooks):
    """One successful process_socrata_dataset run for table hooked_t."""
    async def meta(*a, **k):
        return T_NEW

    async def ingest(*a, **k):
        return {"status": "success", "rows": 3}

    monkeypatch.setitem(s.POST_INGEST_HOOKS, "hooked_t", hooks)
    monkeypatch.setattr(s, "check_socrata_metadata", meta)
    monkeypatch.setattr(s, "full_replace_import", ingest)
    for name in ("log_ingestion", "scan_unmapped_entities", "update_registry"):
        monkeypatch.setattr(s, name, _noop)
    monkeypatch.setattr(s.provenance, "record", _noop, raising=False)
    ds = {"id": 7, "table_name": "hooked_t", "socrata_id": "abcd-1234",
          "ingestion_mode": "replace", "last_ingested_at": T_OLD}
    asyncio.run(s.process_socrata_dataset(conn, ds, None))


def test_a_failed_hook_is_an_error_and_is_recorded_for_a_rerun(monkeypatch, caplog):
    ran = []

    async def good_hook(conn):
        ran.append("good")

    async def bad_hook(conn):
        raise RuntimeError('column "wegov-org-id" does not exist')

    conn = _Conn()
    with caplog.at_level(logging.ERROR, logger=s.logger.name):
        _ingest(monkeypatch, conn, [bad_hook, good_hook])
    assert ran == ["good"], "one failing hook must not stop the others"
    errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert any("bad_hook" in r.getMessage() and "wegov-org-id" in r.getMessage() for r in errors), \
        "a hook failure must be logged at ERROR (a Sentry event), not printed"
    marks = conn.markers()
    assert marks and marks[-1].startswith("post-ingest hooks failed") and "bad_hook" in marks[-1], marks


def test_a_run_stopped_mid_hooks_leaves_the_pending_marker(monkeypatch):
    async def killed(conn):
        raise asyncio.CancelledError()        # the api stopped (deploy, 04:00 restart)

    conn = _Conn()
    with pytest.raises(asyncio.CancelledError):
        _ingest(monkeypatch, conn, [killed])
    marks = conn.markers()
    assert marks and marks[-1].startswith("post-ingest hooks pending"), marks


def test_all_hooks_passing_clears_only_a_hooks_marker(monkeypatch):
    conn = _Conn()
    _ingest(monkeypatch, conn, [_noop])
    assert conn.markers()[-1] is None
    clear = [sql for sql, a in conn.sql if sql.startswith("UPDATE dataset_registry SET last_error = CASE")]
    assert clear and all("LIKE $2" in sql for sql in clear), "a clear must not wipe another error"


def test_the_next_cycle_reruns_owed_hooks_and_clears_the_marker(monkeypatch):
    ran = []

    async def hook(conn):
        ran.append("rerun")

    monkeypatch.setitem(s.POST_INGEST_HOOKS, "hooked_t", [hook])
    conn = _Conn(pending=["hooked_t"])
    assert asyncio.run(s.rerun_pending_hooks(conn)) == ["hooked_t"]
    assert ran == ["rerun"]
    read = next((sql, a) for sql, a in conn.sql if sql.startswith("SELECT"))
    assert "is_active = TRUE" in read[0] and read[1] == ("post-ingest hooks%",)
    assert conn.markers()[-1] is None


def test_the_cycle_calls_the_rerun(monkeypatch):
    """_run_data_check reaches rerun_pending_hooks with no datasets to process."""
    called = []

    async def rerun(conn):
        called.append(conn)
        return []

    class _CycleConn(_Conn):
        async def fetch(self, sql, *a):
            return []

        async def close(self):
            pass

    async def boom(*a, **k):
        raise _Stop()

    class _Stop(Exception):
        pass

    monkeypatch.setattr(s, "rerun_pending_hooks", rerun)
    monkeypatch.setattr(s, "_run_completeness_check", boom)   # stop the cycle right after
    conn = _CycleConn()
    try:
        asyncio.run(s._run_data_check(conn))
    except _Stop:
        pass
    assert called == [conn]


def test_a_failed_index_fails_the_index_hook_but_every_index_is_tried(caplog):
    run = []

    class _IdxConn:
        async def execute(self, sql, *_a):
            if "idx_contracts_epin" in sql:
                raise RuntimeError("boom")
            run.append(sql)

    hook = s.POST_INGEST_HOOKS["contracts"][0]
    with caplog.at_level(logging.ERROR, logger=s.logger.name):
        with pytest.raises(RuntimeError, match="idx_contracts_epin"):
            asyncio.run(hook(_IdxConn()))
    assert any("idx_contracts_epin" in r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR)
    assert sum("CREATE INDEX" in q for q in run) == (
        len(s.TABLE_INDEXES["contracts"]) + len(s.searchindexes.for_table("contracts")) - 1)
    # The startup caller (main.py) still gets a list back and never an exception
    assert asyncio.run(s.recreate_table_indexes(_IdxConn(), "contracts"))
