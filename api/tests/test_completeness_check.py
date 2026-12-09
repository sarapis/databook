"""The pipeline's completeness check must measure something before it says "OK".

Alix's full review (2026-11-10, H3): `_run_data_check` handed the check the cycle's
aiohttp session AFTER its `async with` had closed it. Every Socrata count raised, the
bare `except: continue` skipped it, `issues` stayed empty, and the check printed
"all datasets OK" every day of its life. These tests EXECUTE the check (the previous
coverage was none at all).
"""
import ast
import asyncio
import logging
import os

import aiohttp

import data_scheduler as sched

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))

DATASETS = [
    {'table_name': 'full_table', 'socrata_id': 'aaaa-1111'},
    {'table_name': 'short_table', 'socrata_id': 'bbbb-2222'},
    {'table_name': 'extractor_only', 'socrata_id': None},
]
OURS = {'full_table': 1000, 'short_table': 500}
SOURCE = {'aaaa-1111': 1000, 'bbbb-2222': 1000}


EST = {}      # pg_class.reltuples where it differs from the real count
SIZE = {}     # bytes on disk (default: small, so counted for real)


class _Conn:
    def __init__(self):
        self.counted = []

    async def fetchrow(self, sql, table):
        return {'est': EST.get(table, OURS[table]), 'bytes': SIZE.get(table, 8192), 'kind': 'r'}

    async def fetchval(self, sql):
        table = next(t for t in OURS if f'"{t}"' in sql)
        self.counted.append(table)
        return OURS[table]


class _Resp:
    def __init__(self, url):
        self.status = 200
        self._n = next(v for k, v in SOURCE.items() if k in url)

    async def json(self):
        return [{'cnt': str(self._n)}]

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class _Session:
    opened = 0

    def __init__(self, *a, **k):
        _Session.opened += 1

    def get(self, url, **k):
        return _Resp(url)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


def _setup(monkeypatch):
    async def active(conn):
        return DATASETS
    sent = []

    async def alert(issues):
        sent.append(issues)
    monkeypatch.setattr(sched, 'get_active_datasets', active)
    monkeypatch.setattr(sched, '_send_completeness_alert', alert)
    return sent


def test_with_no_session_handed_in_it_opens_its_own_and_measures(monkeypatch):
    sent = _setup(monkeypatch)
    monkeypatch.setattr(sched.aiohttp, 'ClientSession', _Session)
    _Session.opened = 0
    out = asyncio.run(sched._run_completeness_check(_Conn()))
    assert _Session.opened == 1
    assert out['candidates'] == 2 and out['measured'] == 2
    assert [i['table_name'] for i in sent[0]] == ['short_table']


def test_a_closed_session_is_an_error_never_all_ok(monkeypatch, caplog, capsys):
    """H3 exactly: a session that is already closed. Every count fails, so nothing was
    measured, and that must be an ERROR (a Sentry event), not "all datasets OK"."""
    sent = _setup(monkeypatch)

    async def run():
        s = aiohttp.ClientSession()
        await s.close()
        return await sched._run_completeness_check(_Conn(), s)
    with caplog.at_level(logging.ERROR, logger=sched.logger.name):
        out = asyncio.run(run())
    assert out['measured'] == 0 and out['candidates'] == 2
    assert any('measured 0 of 2' in r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR)
    assert 'OK' not in capsys.readouterr().out
    assert sent == []


def test_an_unanalysed_big_table_is_unknown_not_empty(monkeypatch, caplog):
    sent = _setup(monkeypatch)
    monkeypatch.setitem(EST, 'short_table', -1)    # pg_class.reltuples before the first ANALYZE
    monkeypatch.setitem(SIZE, 'short_table', sched.COMPLETENESS_EXACT_BYTES + 1)
    with caplog.at_level(logging.ERROR, logger=sched.logger.name):
        out = asyncio.run(sched._run_completeness_check(_Conn(), _Session()))
    assert out['measured'] == 1 and sent == []
    assert out['ok'] is True, "1 of 2 is half: enough"


# ── review 2026-11-14 L34 ───────────────────────────────────────────────────

def test_a_small_table_is_counted_for_real_not_estimated(monkeypatch):
    """reltuples said 1000 (an estimate); the table really holds 500, and 500 is what is compared."""
    sent = _setup(monkeypatch)
    monkeypatch.setitem(EST, 'short_table', 1000)
    conn = _Conn()
    out = asyncio.run(sched._run_completeness_check(conn, _Session()))
    assert sorted(conn.counted) == ['full_table', 'short_table']
    assert [i['table_name'] for i in sent[0]] == ['short_table'] and out['ok'] is False


def test_a_big_table_uses_the_estimate_without_a_count(monkeypatch):
    _setup(monkeypatch)
    monkeypatch.setitem(SIZE, 'full_table', sched.COMPLETENESS_EXACT_BYTES + 1)
    conn = _Conn()
    asyncio.run(sched._run_completeness_check(conn, _Session()))
    assert conn.counted == ['short_table']


def test_too_few_measured_is_an_error_never_ok(monkeypatch, caplog, capsys):
    """1 of 3 compared used to print "all 1/3 measured datasets OK"."""
    _setup(monkeypatch)
    monkeypatch.setattr(sched, 'get_active_datasets', _datasets(DATASETS + [
        {'table_name': 'gone_a', 'socrata_id': 'cccc-3333'}, {'table_name': 'gone_b', 'socrata_id': 'dddd-4444'}]))
    monkeypatch.setitem(SOURCE, 'cccc-3333', 0)          # Socrata gave no count: not measured
    monkeypatch.setitem(SOURCE, 'dddd-4444', 0)
    monkeypatch.setitem(OURS, 'gone_a', 10)
    monkeypatch.setitem(OURS, 'gone_b', 10)
    monkeypatch.setitem(EST, 'short_table', -1)
    monkeypatch.setitem(SIZE, 'short_table', sched.COMPLETENESS_EXACT_BYTES + 1)   # unknown
    with caplog.at_level(logging.ERROR, logger=sched.logger.name):
        out = asyncio.run(sched._run_completeness_check(_Conn(), _Session()))
    assert (out['measured'], out['candidates'], out['ok']) == (1, 4, False)
    assert any('measured only 1 of 4' in r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR)
    assert 'OK' not in capsys.readouterr().out


def _datasets(rows):
    async def active(conn):
        return rows
    return active


def test_the_cycle_never_hands_the_check_its_own_session():
    """The cycle's session is closed by the time the check runs (it sits after the
    `async with`), so the call passes the connection alone."""
    tree = ast.parse(open(os.path.join(ROOT, 'data_scheduler.py')).read())
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == '_run_data_check')
    calls = [c for c in ast.walk(fn) if isinstance(c, ast.Call)
             and getattr(c.func, 'id', None) == '_run_completeness_check']
    assert calls and all(len(c.args) == 1 and not c.keywords for c in calls)


def test_an_alert_that_cannot_be_sent_is_an_error_naming_the_tables(monkeypatch, caplog):
    import sys
    import types
    fake = types.ModuleType('boto3')

    def client(*a, **k):
        raise RuntimeError('Unable to locate credentials')
    fake.client = client
    monkeypatch.setitem(sys.modules, 'boto3', fake)
    with caplog.at_level(logging.ERROR, logger=sched.logger.name):
        asyncio.run(sched._send_completeness_alert([{'table_name': 'short_table', 'our_count': 500,
                                                     'source_count': 1000, 'pct': 50.0, 'issue': 'incomplete'}]))
    assert any('short_table' in r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR)
