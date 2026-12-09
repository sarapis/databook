"""Provenance stage 1: the raw City file is hashed as fetched, and the hash is kept.

The chain of custody has to start before normalization, because a hash taken
after it describes Databook's version, not the City's (owner's plan, step 5).
These pin the three links: the digest is over the response BYTES, the
scheduler's Socrata loads carry it out whatever the outcome, and the caller
writes it beside the table it was loaded into.
"""
import asyncio
import hashlib
import importlib.util
import os
import sys

import pytest

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def _real_provenance():
    # conftest mocks the `modules` package: load the real file by path.
    spec = importlib.util.spec_from_file_location('provenance_real', os.path.join(API, 'modules', 'provenance.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# Latin-1 bytes that are not valid UTF-8 would change under a decode/re-encode;
# a CSV with a BOM and CRLF is what Socrata serves.
BODY = '﻿id,name\r\n1,Café\r\n2,Queens\r\n'.encode('utf-8')


class _Resp:
    status = 200

    def __init__(self, body, url):
        self._body, self.url = body, url

    async def read(self):
        return self._body

    def get_encoding(self):
        return 'utf-8'

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class _Session:
    def __init__(self, body):
        self.body, self.calls = body, []

    def get(self, url, params=None, timeout=None):
        self.calls.append(url)
        return _Resp(self.body, url + ('?q' if params else ''))


class _Conn:
    def __init__(self, fail_insert=False):
        self.sql, self.args, self.fail_insert = [], [], fail_insert

    async def execute(self, sql, *args):
        if self.fail_insert and sql.lstrip().startswith('INSERT INTO source_provenance'):
            raise RuntimeError('permission denied')
        self.sql.append(sql)
        self.args.append(args)

    async def fetchval(self, *a, **k):
        return 0

    async def copy_records_to_table(self, *a, **k):
        return None

    def transaction(self):
        conn = self

        class _T:
            async def __aenter__(self):
                return conn

            async def __aexit__(self, *a):
                return False
        return _T()


def test_the_digest_is_over_the_raw_bytes_and_refuses_text():
    p = _real_provenance()
    d = p.digest(BODY, 'https://data.cityofnewyork.us/x')
    assert d['sha256'] == hashlib.sha256(BODY).hexdigest() and d['bytes'] == len(BODY)
    with pytest.raises(TypeError):
        p.digest(BODY.decode('utf-8'), 'u')


def test_a_full_replace_carries_the_hash_of_what_the_city_served():
    import data_scheduler as sched
    res = asyncio.run(sched.full_replace_import(_Conn(), {'socrata_id': 'abcd-1234', 'table_name': 't'}, _Session(BODY)))
    assert res['status'] == 'success' and res['rows'] == 2
    assert res['source']['sha256'] == hashlib.sha256(BODY).hexdigest()
    assert 'abcd-1234/rows.csv' in res['source']['url']


def test_a_failed_load_still_carries_the_fetch():
    import data_scheduler as sched
    res = asyncio.run(sched.full_replace_import(_Conn(), {'socrata_id': 'abcd-1234', 'table_name': 't'},
                                                _Session(b'id,name\r\n')))
    assert res['status'] == 'fail' and res['source']['bytes'] == 9


def test_an_incremental_load_carries_the_delta_it_was_served():
    import data_scheduler as sched
    ds = {'socrata_id': 'abcd-1234', 'table_name': 't', 'natural_key': 'id', 'last_ingested_at': None}

    class _C(_Conn):
        async def fetchval(self, *a, **k):
            return False      # table does not exist yet

        async def fetch(self, *a, **k):
            return []
    res = asyncio.run(sched.incremental_append(_C(), ds, _Session(BODY)))
    assert res['source']['sha256'] == hashlib.sha256(BODY).hexdigest() and res['source']['url'].endswith('?q')


def test_record_writes_the_row_and_a_failed_write_is_an_error_not_a_crash(caplog):
    p = _real_provenance()
    src = p.digest(BODY, 'u')
    conn = _Conn()
    assert asyncio.run(p.record(conn, 'tbl', {'status': 'success', 'rows': 2, 'source': src}))
    assert any('CREATE TABLE IF NOT EXISTS source_provenance' in s for s in conn.sql)
    assert conn.args[-1][:4] == ('tbl', 'u', src['sha256'], len(BODY)) and conn.args[-1][5:7] == ('success', 2)
    assert conn.args[-1][7:] == ('file', None, None)      # a single file (test_provenance_manifest.py)
    assert asyncio.run(p.record(conn, 'tbl', {'status': 'fail'})) is False     # nothing fetched
    with caplog.at_level('ERROR'):
        assert asyncio.run(p.record(_Conn(fail_insert=True), 'tbl', {'status': 'success', 'source': src})) is False
    assert any(r.levelname == 'ERROR' and 'provenance not recorded' in r.getMessage() for r in caplog.records)


def test_both_scheduler_socrata_call_sites_record_what_they_fetched():
    src = open(os.path.join(API, 'data_scheduler.py'), encoding='utf-8').read()
    for call in ('result = await incremental_append(conn, ds, session)\n                    await log_ingestion(',
                 "    await log_ingestion(conn, table_name, ds.get('source_url', ''),"):
        i = src.index(call)
        assert 'await provenance.record(conn, table_name, result)' in src[i:i + 500], call[:40]
    # and neither load decodes before hashing
    assert 'await resp.text()' not in src[src.index('async def _full_replace_import'):src.index('async def _incremental_append')]


# ---- stage 2: the normalizer path (/import-csv) ---------------------------

def test_the_normalizers_params_become_a_fetch_record():
    p = _real_provenance()
    sha = hashlib.sha256(BODY).hexdigest()
    got = p.from_params('https://data.cityofnewyork.us/x/rows.csv', sha.upper(), '369',
                        '2026-10-02T21:00:00.123456+00:00')
    assert got['sha256'] == sha and got['bytes'] == 369 and got['fetched_at'].tzinfo is not None
    assert p.from_params(None, None, None, None) is None          # an older normalizer sends nothing


def test_malformed_params_are_dropped_loudly(caplog):
    p = _real_provenance()
    good = ('u', 'a' * 64, '1', '2026-10-02T21:00:00+00:00')
    bad = [('u', 'xyz', '1', good[3]), ('u', 'g' * 64, '1', good[3]), ('u', good[1], 'many', good[3]),
           ('u', good[1], '-1', good[3]), ('u', good[1], '1', '2026-10-02T21:00:00'), ('', *good[1:])]
    with caplog.at_level('ERROR'):
        for args in bad:
            assert p.from_params(*args) is None, args
    assert sum('unusable provenance' in r.getMessage() for r in caplog.records) == len(bad)
    assert p.from_params(*good) is not None


def test_import_csv_records_the_city_file_on_success_only():
    src = open(os.path.join(API, 'main.py'), encoding='utf-8').read()
    start = src.index('async def import_csv_async(')
    body = src[start:src.index('\n@app.', start)]
    for prm in ('source_url', 'source_sha256', 'source_bytes', 'source_fetched_at'):
        assert f'{prm}: str = None' in body, prm
    rec = body.index('await provenance.record(db, table_name')
    # after the table is swapped in and logged, before the connection closes
    assert body.index('_swap_staging_into_place(') < rec < body.index('await db.close()')
    assert 'provenance.from_params(source_url, source_sha256' in body[rec:rec + 300]


# ---- the health page shows the City file each table holds -----------------------

def _health(monkeypatch, exists=True, latest=(), boom=False):
    import routers.data_pipeline as dp
    calls = []

    async def fake_select(q, params=()):
        calls.append(q)
        if "NOT EXISTS (SELECT 1 FROM dataset_registry" in q:    # the unregistered-tables check
            return {"rows": []}
        if "FROM dataset_registry" in q:
            return {"rows": [{"table_name": "ceqrProjects", "source_type": "socrata", "category": "x"},
                             {"table_name": "nycjobs", "source_type": "socrata", "category": "x"}]}
        if "to_regclass" in q:
            if boom:
                raise RuntimeError("db down")
            return {"rows": [{"ok": exists}]}
        if "FROM source_provenance" in q:
            return {"rows": list(latest)}
        return {"rows": []}
    monkeypatch.setattr(dp, "_select", fake_select)
    out = asyncio.run(dp.data_health())
    return {d["table_name"]: d.get("source_file") for d in out["datasets"]}, calls


def test_the_health_payload_carries_each_tables_latest_city_file(monkeypatch):
    row = {"t": "ceqrprojects", "source_url": "https://data.cityofnewyork.us/x", "sha256": "3a0db1a5" + "0" * 56,
           "bytes": 7879868, "fetched_at": "2026-10-02T21:43:26+00:00"}
    got, _ = _health(monkeypatch, latest=[row])
    assert got["ceqrProjects"]["sha256"].startswith("3a0db1a5")       # matched case-insensitively
    assert got["nycjobs"] is None                                       # not recorded, never "unchanged"


def test_no_provenance_table_or_a_failed_read_still_renders_the_page(monkeypatch, caplog):
    got, calls = _health(monkeypatch, exists=False)
    assert got == {"ceqrProjects": None, "nycjobs": None}
    assert not any("FROM source_provenance" in q for q in calls), "never query a table that does not exist"
    with caplog.at_level("ERROR"):
        got, _ = _health(monkeypatch, boom=True)
    assert got["nycjobs"] is None and any("source provenance unavailable" in r.getMessage() for r in caplog.records)
