"""Every NYC Jobs posting Databook has seen (build_job_snapshot, docs/TITLE-EXPLORER-PLAN.md
§8 item 6). Dry run on prod 2026-10-22: 1,341 postings, the oldest posted 2026-03-17,
nothing written.
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


SRC = _read("api/build_job_snapshot.py")


def test_the_table_is_only_added_to_never_rebuilt():
    assert "CREATE TABLE IF NOT EXISTS job_posting_seen" in SRC
    for bad in ("DROP TABLE", "TRUNCATE", "DELETE FROM job_posting_seen", "RENAME TO"):
        assert bad not in SRC, f"the snapshot would forget postings: {bad}"
    assert "ON CONFLICT (job_id) DO UPDATE SET" in SRC
    up = SRC[SRC.index("ON CONFLICT (job_id) DO UPDATE SET"):]
    assert "first_seen" not in up[:up.index("RETURNING")], "a re-seen posting must keep its first_seen"


def test_a_posting_is_a_job_id_and_its_code_is_padded():
    assert "GROUP BY job_id" in SRC and "lpad(trim(\"Title Code No\"), 5, '0')" in SRC


def test_one_transaction_a_dry_run_rolls_back_ddl_included_and_an_empty_load_fails():
    fn = SRC[SRC.index("async def build("):SRC.index("async def snapshot_job_postings_hook")]
    assert "async with conn.transaction():" in fn
    assert fn.index("DDL.split") > fn.index("async with conn.transaction():"), "DDL outside the dry run"
    assert "if not apply:" in fn and "holds no postings" in fn


def test_it_runs_after_every_nycjobs_load():
    sched = _read("api/data_scheduler.py")
    assert 'POST_INGEST_HOOKS.setdefault("nycjobs", []).append(snapshot_job_postings_hook)' in sched


# ── J1 (docs/FOLLOWING-EXPANSION-PLAN.md §3a): the postings history keeps running ──────────────

import asyncio
import datetime as dt
import importlib.util

API = os.path.join(ROOT, "api")
_spec = importlib.util.spec_from_file_location("_bjs", os.path.join(API, "build_job_snapshot.py"))
bjs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bjs)


class _Conn:
    """Enough of asyncpg for build(): a registry date, rows from the upsert, a transaction."""
    def __init__(self, loaded, rows):
        self.loaded, self.rows, self.ran = loaded, rows, []

    async def fetchval(self, q, *a):
        if "to_regclass" in q:
            return True
        if "dataset_registry" in q:
            return self.loaded
        return 0

    async def fetch(self, q, *a):
        return self.rows if "RETURNING" in q else []

    async def fetchrow(self, q, *a):
        return {"listed": 0, "with_borough": 0, "reviewed": 0}

    async def execute(self, q, *a):
        self.ran.append(q)

    def transaction(self):
        conn = self

        class T:
            async def __aenter__(self):
                return conn

            async def __aexit__(self, *exc):
                return False
        return T()


TODAY = dt.date(2026, 12, 2)


def test_a_stopped_source_fails_instead_of_claiming_postings_are_still_listed():
    fresh = dt.datetime(2026, 11, 24, 21, 38, tzinfo=dt.timezone.utc)
    ok = asyncio.run(bjs.build(_Conn(fresh, [{"inserted": True}]), apply=True, today=TODAY))
    assert ok["status"] == "ok" and ok["source_age_days"] == 8
    stale = asyncio.run(bjs.build(_Conn(fresh, [{"inserted": True}]), apply=True, today=TODAY + dt.timedelta(days=2)))
    assert stale["status"] == "fail" and "10 days ago" in stale["error"], "a weekly source 10 days old has stopped"
    never = asyncio.run(bjs.build(_Conn(None, [{"inserted": True}]), apply=True, today=TODAY))
    assert never["status"] == "fail"


def test_it_keeps_what_a_new_posting_line_needs():
    for col in ("business_title", "salary_from", "salary_to", "salary_frequency", "full_time", "job_category"):
        assert f"ADD COLUMN IF NOT EXISTS {col}" in SRC, col
        assert f"{col} = coalesce(EXCLUDED.{col}, job_posting_seen.{col})" in SRC, f"{col}: a later blank keeps the value"
    assert "MAX_SOURCE_AGE_DAYS = 9" in SRC


def test_the_normalizers_load_marks_the_hooks_owed_and_the_scheduler_runs_them():
    # The defect (2026-10-22 to 12-01): nycjobs arrives through /import-csv, which ran hooks for crol
    # only, so this snapshot never ran from a load.
    sched = _read("api/data_scheduler.py")
    assert 'IMPORT_CSV_HOOK_TABLES = ("nycjobs", "nycgreenbook")' in sched
    main = _read("api/main.py")
    assert "await _record_import_success(table_name, total)" in main
    fn = main[main.index("async def _mark_hooks_owed"):main.index("async def _ensure_search_indexes")]
    assert "IMPORT_CSV_HOOK_TABLES" in fn and "_set_hooks_marker" in fn and "HOOKS_PENDING" in fn
    assert "run_post_ingest_hooks" not in fn, "never run inline: the normalizer waits on this response"
    rerun = sched[sched.index("async def rerun_pending_hooks"):]
    assert "last_error LIKE $1" in rerun and "run_hooks_recorded" in rerun, "the next cycle runs what is owed"


def test_the_marker_survives_the_success_update_that_follows_the_import(monkeypatch):
    # Review 12-02: update_registry_status('success') sets last_error = NULL; the marker written before
    # it was erased in the same request, so rerun_pending_hooks never found nycjobs. A fake registry row,
    # the two real calls, in the order /import-csv makes them.
    import main
    import data_scheduler
    row = {"last_error": None}

    async def status(table, st, row_count=None, error_message=None):
        row["last_error"] = None if st == "success" else error_message

    async def marker(conn, table, text):
        row["last_error"] = text

    monkeypatch.setattr(main, "update_registry_status", status)
    monkeypatch.setattr(data_scheduler, "_set_hooks_marker", marker)
    monkeypatch.setattr(data_scheduler, "POST_INGEST_HOOKS", {"nycjobs": [object()]})
    monkeypatch.setattr(data_scheduler, "IMPORT_CSV_HOOK_TABLES", ("nycjobs",))
    asyncio.run(main._record_import_success("nycjobs", 2665))
    assert (row["last_error"] or "").startswith(data_scheduler.HOOKS_PENDING), "owed after the success"
    row["last_error"] = None
    asyncio.run(main._record_import_success("payrolldata", 1))
    assert row["last_error"] is None, "a table not listed is never marked"
