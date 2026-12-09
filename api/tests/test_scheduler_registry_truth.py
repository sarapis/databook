"""The registry must say what is true after an incremental load (Alix's review 2026-11-10).

M2  an incremental delta is fetched in pages until a short page; one GET of 50,000
    rows used to be stamped fresh while the rest of the delta was skipped.
M4  a failed Socrata metadata poll never writes last_source_updated_at = NULL (the
    staleness monitor requires it NOT NULL); last_error says the poll failed.
M7  estimated_rows after an incremental load is the TABLE's row count, not the delta's.
"""
import asyncio
import importlib.util
import os
from datetime import datetime, timezone

import data_scheduler as s

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
T_OLD = datetime(2026, 11, 1, tzinfo=timezone.utc)
T_NEW = datetime(2026, 11, 9, tzinfo=timezone.utc)


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, *rel.split("/")))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class _NoArchive:
    @staticmethod
    def configured():
        return False


def _real_provenance(monkeypatch):
    monkeypatch.setattr(s, "provenance", _load("prov_rt", "modules/provenance.py"))
    monkeypatch.setattr(s, "pagelog", _load("pagelog_rt", "modules/pagelog.py"), raising=False)
    monkeypatch.setattr(s, "rawarchive", _NoArchive)


# --- a fake Socrata: serves the delta by $offset/$limit -------------------------

class _Resp:
    def __init__(self, body, url, status=200):
        self.status, self._body, self.url = status, body, url

    async def read(self):
        return self._body

    def get_encoding(self):
        return "utf-8"

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class _Socrata:
    def __init__(self, n_rows):
        self.n, self.requests = n_rows, []

    def get(self, url, params=None, timeout=None):
        params = dict(params or {})
        self.requests.append(params)
        off = int(params.get("$offset", 0))
        lim = int(params.get("$limit", 1000))      # Socrata's own default page
        ids = range(off, min(off + lim, self.n))
        body = ("id,name\n" + "".join(f"{i},row {i}\n" for i in ids)).encode()
        return _Resp(body, f"{url}?$offset={off}&$limit={lim}")


class _LoadConn:
    """Enough of asyncpg for _incremental_append on a table that does not exist yet."""
    def __init__(self):
        self.copied, self.sql = [], []

    async def fetchval(self, sql, *a):
        return False                                # table does not exist

    async def execute(self, sql, *a):
        self.sql.append(sql)

    async def copy_records_to_table(self, table, records, columns):
        self.copied.extend(records)


async def _noop(*a, **k):
    return None


def _append(conn, session):
    ds = {"socrata_id": "abcd-1234", "table_name": "delta_t", "natural_key": "id",
          "last_ingested_at": T_OLD}
    return asyncio.run(s.incremental_append(conn, ds, session))


def test_a_delta_larger_than_one_page_is_loaded_whole(monkeypatch):
    _real_provenance(monkeypatch)
    monkeypatch.setattr(s, "post_parse_dates", _noop)
    sock, conn = _Socrata(50_003), _LoadConn()
    result = _append(conn, sock)
    assert result["status"] == "success"
    assert result["rows"] == 50_003 and len(conn.copied) == 50_003, "the rows past the first 50,000 were skipped"
    assert [r.get("$offset") for r in sock.requests] == ["0", "50000"]
    assert all(r["$order"].startswith(":updated_at ASC") for r in sock.requests)
    # Two pages: ONE provenance record of kind 'pages' with a manifest
    assert result["source"]["kind"] == "pages" and result["source"]["pages"] == 2


def test_a_one_page_delta_is_still_one_file(monkeypatch):
    _real_provenance(monkeypatch)
    monkeypatch.setattr(s, "post_parse_dates", _noop)
    sock, conn = _Socrata(7), _LoadConn()
    result = _append(conn, sock)
    assert result["rows"] == 7 and len(sock.requests) == 1
    assert result["source"].get("kind", "file") == "file" and len(result["source"]["sha256"]) == 64


def test_a_delta_past_the_page_cap_fails_and_loads_nothing(monkeypatch):
    _real_provenance(monkeypatch)
    monkeypatch.setattr(s, "post_parse_dates", _noop)
    monkeypatch.setattr(s, "INCREMENTAL_PAGE_SIZE", 2, raising=False)
    monkeypatch.setattr(s, "INCREMENTAL_MAX_PAGES", 3, raising=False)
    sock, conn = _Socrata(100), _LoadConn()
    result = _append(conn, sock)
    assert result["status"] == "fail" and "full refresh" in result["error"]
    assert conn.copied == [] and len(sock.requests) == 3


def test_an_error_on_a_later_page_fails_the_load(monkeypatch):
    _real_provenance(monkeypatch)
    monkeypatch.setattr(s, "post_parse_dates", _noop)
    monkeypatch.setattr(s, "INCREMENTAL_PAGE_SIZE", 2, raising=False)

    class _Flaky(_Socrata):
        def get(self, url, params=None, timeout=None):
            r = super().get(url, params, timeout)
            if params.get("$offset") == "2":
                r.status = 503
            return r

    conn = _LoadConn()
    result = _append(conn, _Flaky(10))
    assert result["status"] == "fail" and "503" in result["error"] and conn.copied == []


# --- M4 / M7: what process_socrata_dataset writes to the registry --------------

class _RegConn:
    def __init__(self, count=1234):
        self.count, self.sql = count, []

    async def execute(self, sql, *a):
        self.sql.append((sql, a))

    async def fetchval(self, sql, *a):
        self.sql.append((sql, a))
        if "SELECT last_error" in sql:     # record_metadata_poll reads the row's current marker
            return None
        return self.count


def _process(monkeypatch, conn, polled, mode="append", load=None):
    writes = []

    async def update_registry(c, ds_id, **kw):
        writes.append(kw)

    async def meta(*a, **k):
        return polled

    async def ingest(*a, **k):
        return load or {"status": "success", "rows": 0}

    monkeypatch.setattr(s, "update_registry", update_registry)
    monkeypatch.setattr(s, "check_socrata_metadata", meta)
    monkeypatch.setattr(s, "incremental_append", ingest)
    monkeypatch.setattr(s, "full_replace_import", ingest)
    for name in ("log_ingestion", "run_post_ingest_hooks", "scan_unmapped_entities"):
        monkeypatch.setattr(s, name, _noop)
    monkeypatch.setattr(s.provenance, "record", _noop, raising=False)
    ds = {"id": 7, "table_name": "delta_t", "socrata_id": "abcd-1234",
          "ingestion_mode": mode, "last_ingested_at": T_OLD}
    asyncio.run(s.process_socrata_dataset(conn, ds, None))
    return writes


def test_a_failed_metadata_poll_keeps_the_source_date_and_says_so(monkeypatch):
    conn = _RegConn()
    writes = _process(monkeypatch, conn, polled=None)
    nulled = [w for w in writes if "last_source_updated_at" in w and w["last_source_updated_at"] is None]
    assert not nulled, "a failed poll wrote last_source_updated_at = NULL"
    assert not any("last_source_updated_at" in sql for sql, _ in conn.sql)
    said = [a for sql, a in conn.sql if "last_error" in sql and any("metadata poll failed" in str(x) for x in a)]
    assert said, "the failed poll left no last_error"
    # ...and never overwrites a different error already recorded: executed in
    # test_dataset_poll_failed_alert.py (review 2026-11-20 M17)
    assert s.poll_failed_error("post-ingest hooks pending", "abcd-1234", T_OLD) is None


def test_a_good_poll_writes_the_date_and_clears_only_a_poll_error(monkeypatch):
    conn = _RegConn()
    _process(monkeypatch, conn, polled=T_OLD)          # up to date: no ingest
    sql, args = conn.sql[0]
    assert "last_source_updated_at = $3" in sql and T_OLD in args
    assert "LIKE $4" in sql and "metadata poll failed%" in args


def test_an_incremental_load_records_the_tables_size_not_the_deltas(monkeypatch):
    conn = _RegConn(count=1234)
    writes = _process(monkeypatch, conn, polled=T_NEW, load={"status": "success", "rows": 0})
    stamped = [w for w in writes if "last_ingested_at" in w]
    assert stamped and stamped[0].get("estimated_rows") == 1234, stamped
    assert any(sql == 'SELECT count(*) FROM "delta_t"' for sql, _ in conn.sql)


def test_a_full_replace_keeps_its_own_row_count(monkeypatch):
    conn = _RegConn(count=1)
    writes = _process(monkeypatch, conn, polled=T_NEW, mode="replace",
                      load={"status": "success", "rows": 99})
    assert [w for w in writes if "last_ingested_at" in w][0]["estimated_rows"] == 99


def test_an_uncountable_table_leaves_estimated_rows_alone(monkeypatch):
    class _Boom(_RegConn):
        async def fetchval(self, sql, *a):
            raise RuntimeError("relation does not exist")

    writes = _process(monkeypatch, _Boom(), polled=T_NEW)
    stamped = [w for w in writes if "last_ingested_at" in w][0]
    assert "estimated_rows" not in stamped


def test_identifiers_are_quoted():
    assert s._qident('we"ird') == '"we""ird"'
