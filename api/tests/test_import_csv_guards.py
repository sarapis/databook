"""/import-csv replaces a whole table, so (review 2026-11-14 M3):
- a login token needs the `write` tier, read from the user row (scopes_for), and
- a CSV with a header and no rows is refused: it never swaps in an empty table;
- M3a: a table with no ACTIVE dataset_registry row is refused before any download or DDL;
- M3b: an import below half the live table's rows is refused before the swap, unless
  allow_shrink=true, which is logged with both counts.
The machine key (the normalizer) is unchanged."""
import asyncio
import json
from types import SimpleNamespace

import pytest

import main


def _req(token="t"):
    return SimpleNamespace(headers={"Authorization": f"Bearer {token}"})


@pytest.mark.parametrize("scope,refused", [("read", True), ("", True), (None, True),
                                           ("write", False), ("full", False)])
def test_a_login_needs_the_write_tier(monkeypatch, scope, refused):
    import aiohttp
    monkeypatch.setattr(main, "_api_key_ok", lambda *a, **k: False)

    async def _user(token):
        return {"id": 1, "scope": scope}
    monkeypatch.setattr(main.manager, "get_current_user", _user)
    reached = []
    # A table name the check refuses (400) once auth passes: nothing downloads either way.
    monkeypatch.setattr(aiohttp, "ClientSession", lambda *a, **k: reached.append(1) or pytest.fail("downloaded"))
    r = asyncio.run(main.import_csv_async(url="https://example.org/x.csv", table_name="bad name",
                                          api_key=None, x_api_key=None, request=_req()))
    assert r.status_code == (403 if refused else 400), (scope, r.status_code)
    if refused:
        assert "write scope" in json.loads(r.body)["error"]


class _Resp:
    status = 200

    def __init__(self, body):
        self.content = SimpleNamespace(iter_chunked=self._chunks)
        self._body = body

    async def _chunks(self, n):
        yield self._body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class _Session:
    def __init__(self, body):
        self._body = body

    def get(self, url):
        return _Resp(self._body)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class _Db:
    async def execute(self, sql, *a):
        self.sql.append(sql)

    async def copy_records_to_table(self, *a, **k):
        pass

    def __init__(self, live=None):
        self.sql = []
        self.live = live            # the live table's reltuples; None = no live table

    async def fetchval(self, sql, *a, **k):
        if sql == main.IMPORT_LIVE_ROWS_SQL:
            return self.live
        return 0

    async def close(self):
        pass


def _run(monkeypatch, body, live=None, active=True, **params):
    import aiohttp
    import asyncpg
    db = _Db(live)
    swapped, logged = [], []
    errors = []
    monkeypatch.setattr(main, "_api_key_ok", lambda *a, **k: True)
    monkeypatch.setattr(aiohttp, "ClientSession", lambda *a, **k: _Session(body))

    async def _connect(**k):
        return db
    monkeypatch.setattr(asyncpg, "connect", _connect)
    monkeypatch.setattr(main.dbcreds, "settings", lambda *a, **k: {})

    async def _swap(*a, **k):
        swapped.append(a)
    monkeypatch.setattr(main, "_swap_staging_into_place", _swap)

    async def _log(table, url, status, **k):
        logged.append(status)
        errors.append(k.get("error_message"))
    monkeypatch.setattr(main, "log_ingestion", _log)

    async def _active(table):
        return active
    monkeypatch.setattr(main, "_import_registry_active", _active)

    async def _reg(*a, **k):
        pass
    monkeypatch.setattr(main, "update_registry_status", _reg)
    r = asyncio.run(main.import_csv_async(url="https://example.org/x.csv", table_name="zz_import_guard_test",
                                          api_key=None, x_api_key="k", request=None, **params))
    _run.errors = errors
    return r, swapped, logged, db


def test_a_header_only_csv_is_refused_and_never_swapped_in(monkeypatch):
    r, swapped, logged, db = _run(monkeypatch, b"a,b\n")
    assert swapped == [], "an empty staging table replaced the live one"
    assert logged == ["fail"]
    assert getattr(r, "status_code", 200) >= 400
    assert "no rows" in json.loads(r.body)["error"]
    assert any(s.startswith('DROP TABLE IF EXISTS "') for s in db.sql[-1:]), "the staging table was left behind"


def test_a_csv_with_rows_still_reaches_the_swap(monkeypatch):
    # The harness above reaches the swap at all: the refusal is the guard, not a broken fake.
    async def _noop(*a, **k):
        return None
    monkeypatch.setattr(main, "_ensure_search_indexes", _noop)
    monkeypatch.setattr(main.provenance, "record", _noop)
    r, swapped, logged, db = _run(monkeypatch, b"a,b\n1,2\n3,4\n")
    assert len(swapped) == 1 and swapped[0][3] == 2, swapped
    assert logged == ["success"], (logged, r)


# ── M3a: an active registry row, or no import ─────────────────────────────────

@pytest.mark.parametrize("active,status", [(False, 409), (None, 503)])
def test_a_table_with_no_active_registry_row_is_refused_before_any_download_or_ddl(monkeypatch, active, status):
    import aiohttp
    import asyncpg
    logged = []
    monkeypatch.setattr(main, "_api_key_ok", lambda *a, **k: True)
    monkeypatch.setattr(aiohttp, "ClientSession", lambda *a, **k: pytest.fail("downloaded"))

    async def _connect(**k):
        pytest.fail("connected to run DDL")
    monkeypatch.setattr(asyncpg, "connect", _connect)

    async def _active(table):
        assert table == "zz_import_guard_test"
        return active
    monkeypatch.setattr(main, "_import_registry_active", _active)

    async def _log(table, url, st, **k):
        logged.append((st, k.get("error_message")))
    monkeypatch.setattr(main, "log_ingestion", _log)
    r = asyncio.run(main.import_csv_async(url="https://example.org/x.csv", table_name="ZZ_Import_Guard_Test",
                                          api_key=None, x_api_key="k", request=None))
    assert r.status_code == status
    err = json.loads(r.body)["error"]
    assert "zz_import_guard_test" in err and err.endswith(".")
    assert logged == [("fail", err)], "the refusal is in ingestion_log as a fail"


def test_the_registry_check_reads_only_active_rows(monkeypatch):
    seen = []

    async def _select_safe(sql, dd=[]):
        seen.append((sql, list(dd)))
        return [{"active": None}]          # no row at all: bool_or over nothing
    monkeypatch.setattr(main.PostgresModelAsync, "select_safe", _select_safe)
    assert asyncio.run(main._import_registry_active("t")) is False
    assert "is_active" in seen[0][0] and seen[0][1] == ["t"]

    async def _inactive(sql, dd=[]):
        return [{"active": False}]
    monkeypatch.setattr(main.PostgresModelAsync, "select_safe", _inactive)
    assert asyncio.run(main._import_registry_active("t")) is False

    async def _live(sql, dd=[]):
        return [{"active": True}]
    monkeypatch.setattr(main.PostgresModelAsync, "select_safe", _live)
    assert asyncio.run(main._import_registry_active("t")) is True

    async def _down(sql, dd=[]):
        raise OSError("db down")
    monkeypatch.setattr(main.PostgresModelAsync, "select_safe", _down)
    assert asyncio.run(main._import_registry_active("t")) is None


# ── M3b: the shrink guard ─────────────────────────────────────────────────────

def _noop_after_swap(monkeypatch):
    async def _noop(*a, **k):
        return None
    monkeypatch.setattr(main, "_ensure_search_indexes", _noop)
    monkeypatch.setattr(main.provenance, "record", _noop)


def test_an_import_below_half_the_live_rows_is_refused_and_the_live_table_kept(monkeypatch):
    # 2 new rows over a live table of 5: below 50%.
    r, swapped, logged, db = _run(monkeypatch, b"a,b\n1,2\n3,4\n", live=5)
    assert swapped == [], "the shrunken staging table replaced the live one"
    assert r.status_code == 409 and logged == ["fail"]
    err = json.loads(r.body)["error"]
    assert "2 rows" in err and "5" in err and "allow_shrink=true" in err
    assert db.sql[-1].startswith('DROP TABLE IF EXISTS "_staging_'), "the staging table was left behind"
    assert not any("zz_import_guard_test\"" in q and q.startswith("DROP TABLE IF EXISTS \"zz") for q in db.sql)


@pytest.mark.parametrize("live", [None, 0, 4])
def test_no_live_table_an_empty_one_or_half_or_more_is_not_refused(monkeypatch, live):
    _noop_after_swap(monkeypatch)
    r, swapped, logged, db = _run(monkeypatch, b"a,b\n1,2\n3,4\n", live=live)
    assert len(swapped) == 1 and logged == ["success"], (live, r)
    assert _run.errors == [None]


def test_allow_shrink_overrides_and_is_logged_with_both_counts(monkeypatch, caplog):
    _noop_after_swap(monkeypatch)
    with caplog.at_level("WARNING"):
        r, swapped, logged, db = _run(monkeypatch, b"a,b\n1,2\n3,4\n", live=5, allow_shrink=True)
    assert len(swapped) == 1 and logged == ["success"]
    note = _run.errors[0]
    assert note and "allow_shrink" in note and "2 rows" in note and "had 5" in note
    assert any("allow_shrink" in m for m in caplog.messages)
    assert r["allow_shrink"] == note


def test_a_never_analyzed_live_table_is_counted_exactly(monkeypatch):
    class Db:
        async def fetchval(self, sql, *a):
            return -1 if sql == main.IMPORT_LIVE_ROWS_SQL else 7
    assert asyncio.run(main._live_row_count(Db(), "t")) == 7
