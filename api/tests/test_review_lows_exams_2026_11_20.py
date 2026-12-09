"""Review 2026-11-20 lows L20, L21, L22: exam windows, open postings, the City's day, lake probes.

Each test RUNS the code it guards (a fake connection, a stubbed clock, node for the browser rule).
"""
import asyncio
import datetime as dt
import importlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import types
from unittest.mock import MagicMock

import pytest

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
ROOT = os.path.dirname(API)
if API not in sys.path:
    sys.path.insert(0, API)


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, *path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


nw = _load('_nw_l20', 'modules', 'noticewindows.py')
es = _load('_es_l20', 'modules', 'examschedule.py')
ec = _load('_ec_l22', 'modules', 'examcontext.py')

NOTICE = ("NOTICE OF EXAMINATION  MANAGEMENT AUDITOR  Exam No. 7047  WHEN TO APPLY: From: October 7, 2026 "
          "APPLICATION FEE: $82.00  To: October 27, 2026 Paying by credit")


# ── L22: the City's day, not the container's (UTC) ────────────────────────────

# 02:00 UTC on 10 March is 22:00 on 9 March in New York.
_LATE_EVENING = dt.datetime(2026, 3, 10, 2, 0, tzinfo=dt.timezone.utc)


def _main(monkeypatch):
    import main
    monkeypatch.setattr(main, '_utcnow', lambda: _LATE_EVENING, raising=False)
    return main


def test_a_window_closing_today_is_open_until_midnight_in_new_york(monkeypatch):
    main = _main(monkeypatch)
    rows = [{'exam_key': '6001', 'application_period_start': '2026-03-01', 'application_period_end_date': '2026-03-09'},
            {'exam_key': '6002', 'application_period_start': '2026-03-10', 'application_period_end_date': '2026-03-30'}]

    async def windows():
        return {'rows': rows, 'as_of': '2026-03-01', 'source': 'test'}
    monkeypatch.setattr(main, 'get_exam_windows', windows)
    out = asyncio.run(main.get_exams_now())
    assert out['today'] == '2026-03-09'
    assert [r['exam_key'] for r in out['open']] == ['6001'], 'closes today in New York: still open'
    assert [r['exam_key'] for r in out['ahead']] == ['6002'], 'opens tomorrow in New York: ahead'


def test_time_to_list_counts_a_window_closing_today_in_new_york_as_open(monkeypatch):
    main = _main(monkeypatch)

    async def select(sql, params):
        return {'rows': [{'exam_key': '6001', 'closed': dt.date(2026, 3, 9), 'days': None, 'built_at': None}]}
    monkeypatch.setattr(main, 'select', select)
    out = asyncio.run(main.get_title_time_to_list('10251'))
    assert out['windows'][0]['open'] is True and out['open_windows'] == 1


# ── L22: a notice must name its exam; a cancelled exam was never offered ──────

def test_a_notice_with_no_readable_exam_number_is_rejected():
    t = {'exam_key': '7047', 'notice_year': 2027, 'list_established': None}
    parsed = nw.parse(NOTICE.replace('Exam No. 7047', ''))
    assert parsed.get('exam_no') is None and 'error' not in parsed
    assert nw.accept(t, parsed) == 'no exam number read'
    assert nw.reason_kind('no exam number read') == 'no exam number'
    assert nw.accept(t, nw.parse(NOTICE)) is None


def test_a_cancelled_exam_is_never_last_offered():
    wins = [{'title_code': '10251', 'application_period_start': '2026-01-01', 'application_period_end_date': '2026-01-20',
             'open_competitive_promotion': 'CANCELED'},
            {'title_code': '10251', 'application_period_start': '2025-01-01', 'application_period_end_date': '2025-01-20',
             'open_competitive_promotion': 'Open Competitive'},
            {'title_code': '10251', 'application_period_start': '2026-06-01', 'application_period_end_date': '2026-06-20',
             'open_competitive_promotion': 'Open Competitive'}]
    out = ec.attach(wins, [{'title_code': '10251', 'last_exam_close': None}])
    assert out[2]['title_context']['last_offered'] == '2025-01-20'


# ── L22: a lake probe's "not ingested" is a 404/403 status, not any "403" in the text ─

# httpfs's own words, captured against a local server answering 404, 403 and 500 to a
# read_parquet() of http://127.0.0.1:<port>/<path> (2026-11-20). Prod pins duckdb 1.5.6.
_DUCKDB_1_5_6 = {
    'missing_404': "HTTP Error: HTTP GET error on 'http://127.0.0.1:60018/missing/x.parquet' (HTTP 404 Not Found)"
                   "\n\nLINE 1: SELECT 1 FROM read_parquet('http://127.0.0.1:60018/missing/x.parquet'...\n"
                   "                      ^",
    'missing_403': "HTTP Error: HTTP GET error on 'http://127.0.0.1:60018/forbid/x.parquet' (HTTP 403 Forbidden)"
                   "\n\nLINE 1: SELECT 1 FROM read_parquet('http://127.0.0.1:60018/forbid/x.parquet')...\n"
                   "                      ^",
    'failed_500': "HTTP Error: Request returned HTTP 500 for HTTP HEAD to 'http://127.0.0.1:60018/err/4030.parquet'"
                  "\n\nLINE 1: SELECT 1 FROM read_parquet('http://127.0.0.1:60018/err/4030.parquet')...\n"
                  "                      ^",
}
_DUCKDB_1_2_2 = {
    'missing_404': 'HTTP Error: Unable to connect to URL "http://127.0.0.1:59490/missing/x.parquet": 404 (Not Found).',
    'missing_403': "HTTP Error: HTTP GET error on 'http://127.0.0.1:59490/forbid/x.parquet' (HTTP 403)",
    'failed_500': "HTTP Error: Request returned HTTP 500 for HTTP HEAD to 'http://127.0.0.1:59490/err/4030.parquet'",
}
_TIMEOUT = 'IO Error: Connection timed out after 4040 ms'


@pytest.mark.parametrize('modname,domain', [('budget_revenue', 'budget'), ('nycha', 'nycha_budget')])
def test_only_a_missing_status_reads_as_not_ingested(monkeypatch, modname, domain):
    mod = importlib.import_module(f'routers.{modname}')
    monkeypatch.setattr(mod, '_BASE', 'https://lake.example')
    monkeypatch.setattr(mod, 'exc_str', str)
    for version, said in (('1.5.6', _DUCKDB_1_5_6), ('1.2.2', _DUCKDB_1_2_2)):
        assert mod._absent(domain, RuntimeError(said['missing_404'])), version
        assert mod._absent(domain, RuntimeError(said['missing_403'])), version
        assert not mod._absent(domain, RuntimeError(said['failed_500'])), f'{version}: a 500 on a URL holding "403"'
    assert not mod._absent(domain, RuntimeError(_TIMEOUT))


# ── L22: a failed NYCHA vendor group marks the search incomplete ──────────────

def test_an_unreadable_nycha_lake_fails_the_vendor_search_and_an_absent_one_is_empty(monkeypatch):
    nycha = importlib.import_module('routers.nycha')
    monkeypatch.setattr(nycha, '_available', lambda d: False)
    monkeypatch.setattr(nycha, '_avail_why', {'nycha_contracts': 'absent'})
    assert nycha.search_vendors('adams') == []
    monkeypatch.setattr(nycha, '_avail_why', {'nycha_contracts': 'unreadable'})
    with pytest.raises(RuntimeError):
        nycha.search_vendors('adams')


def test_a_failed_nycha_vendor_group_is_counted_as_a_failed_query(monkeypatch):
    search = importlib.import_module('routers.search')
    nycha = importlib.import_module('routers.nycha')

    def boom(term, limit):
        raise RuntimeError('nycha_contracts parquet unreadable')
    monkeypatch.setattr(nycha, 'search_vendors', boom)
    monkeypatch.setattr(search, 'exc_str', str)

    async def run():
        failed = []
        search._FAILED.set(failed)
        return await search._nycha_vendors('%adams%', 'adams', 'adams', 8), failed
    rows, failed = asyncio.run(run())
    assert rows == [] and failed, 'the group failed: the answer must go out incomplete'


# ── L20: step 1 keeps a notice it already holds when this run's fetch fails ───

class _Conn:
    def __init__(self, fetch=None, fetchval=True):
        self._fetch, self._fetchval = fetch or (lambda sql, *a: []), fetchval
        self.executed = []

    async def fetchval(self, sql, *a):
        return self._fetchval

    async def fetch(self, sql, *a):
        return self._fetch(sql, *a)

    async def execute(self, sql, *a):
        self.executed.append((sql, a))
        return 'UPDATE 0'

    async def executemany(self, sql, rows):
        self.executed.append((sql, list(rows)))

    def transaction(self):
        conn = self

        class _T:
            async def __aenter__(self):
                return conn

            async def __aexit__(self, *exc):
                return False
        return _T()


def test_a_failed_fetch_never_marks_a_held_notice_missing(monkeypatch):
    job = _load('_bnw_l20', 'build_notice_windows.py')
    targets = [{'exam_key': '5027', 'notice_year': 2025, 'noe_url': 'https://noe/20255027000.pdf',
                'title_code': '10260', 'kind': 'Open Competitive', 'list_established': dt.date(2025, 11, 5)},
               {'exam_key': '5536', 'notice_year': 2025, 'noe_url': 'https://noe/20255536000.pdf',
                'title_code': '91542', 'kind': 'Promotion', 'list_established': dt.date(2025, 6, 1)}]
    job.noticewindows = types.SimpleNamespace(targets=lambda lists, wins, noe=None: targets, DDL='', UA='t')
    job.examschedule = types.SimpleNamespace(windows=lambda rows: [], SQL_OPEN_DATA='', NOE='')
    job.examnotices = types.SimpleNamespace(is_pdf=lambda b: True)

    class _Log:
        def __init__(self, *a, **k):
            pass

        async def add_async(self, url, body, label=None):
            return {'response_sha256': 'f' * 64}

        async def record(self, *a, **k):
            pass
    job.pagelog = types.SimpleNamespace(PageLog=_Log)
    monkeypatch.setattr(job, 'PAUSE_S', 0)

    class _Resp:
        def __init__(self, code, content=b''):
            self.status_code, self.content = code, content

    class _Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, url, **k):
            if 'resource' in url:
                return _Resp(200, json.dumps([{'exam_no': '5027'}]).encode())
            if '5027' in url:
                return _Resp(200, b'%PDF-1.4')
            return _Resp(503)                       # 5536: DCAS is down this run
    monkeypatch.setitem(sys.modules, 'httpx', types.SimpleNamespace(AsyncClient=_Client))
    held = [{'exam_key': '5536', 'notice_year': 2025}]   # fetched on an earlier run
    conn = _Conn(fetch=lambda sql, *a: held if 'exam_window_notice' in sql else [])
    out = asyncio.run(job.build(conn, apply=True))
    assert out['status'] == 'ok', out
    assert out['stats']['kept'] == 1 and out['stats']['missing'] == 0
    status = {a[0]: a[3] for sql, a in conn.executed if 'INSERT INTO exam_window_notice' in sql}
    assert status == {'5027': 'ok', '5536': 'ok'}


# ── L20: step 2 keeps the window of a notice it has no text for ───────────────

def test_the_rebuild_keeps_the_window_of_a_notice_with_no_text(monkeypatch):
    job = _load('_rpt_l20', 'read_pdf_text.py')
    job.noticewindows = nw
    job.pdftext = types.SimpleNamespace(DDL='')
    notices = [{'exam_key': '7047', 'notice_year': 2027, 'noe_url': 'https://noe/20277047000.pdf', 'sha256': 'a' * 64,
                'fetched_at': dt.datetime(2026, 11, 15), 'title_code': '40510', 'kind': 'Open Competitive',
                'list_established': None},
               {'exam_key': '7050', 'notice_year': 2027, 'noe_url': 'https://noe/20277050000.pdf', 'sha256': 'b' * 64,
                'fetched_at': dt.datetime(2026, 11, 15), 'title_code': '10251', 'kind': 'Open Competitive',
                'list_established': None}]
    monkeypatch.setattr(job, '_reader', lambda: ('/bin/pdf-ocr', 'c' * 40))

    async def already(conn, commit):
        return {'a' * 64: {'kind': 'derived', 'text': NOTICE}}       # 7050's read fails this run

    async def read_all(*a, **k):
        return None
    monkeypatch.setattr(job, '_already_read', already)
    monkeypatch.setattr(job, '_read_all', read_all)
    conn = _Conn(fetch=lambda sql, *a: notices)
    out = asyncio.run(job.exam_windows(conn, apply=True))
    assert out['status'] == 'ok' and out['stats']['windows'] == 1 and out['stats']['unread'] == 1
    [(sql, args)] = [(s, a) for s, a in conn.executed if 'DELETE FROM examschedule_dcas' in s]
    assert 'NOT IN' in sql and args == (['7050'], [2027]), 'the unread notice keeps its window'


# ── L21: one rule for an unparseable Post Until, and a zero guard ─────────────

def test_the_title_rollup_builds_for_new_yorks_day(monkeypatch):
    """L22: the rollup's `today` (open postings, exam windows) was the container's UTC date."""
    b = _load('_btr_day', 'build_title_rollups.py')
    cd = _load('_cityday_l22', 'modules', 'cityday.py')

    class _Clock(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return _LATE_EVENING.astimezone(tz)
    monkeypatch.setattr(cd, '_dt', types.SimpleNamespace(datetime=_Clock, timezone=dt.timezone, date=dt.date))
    b.cityday = cd
    seen = []

    async def gather(conn, today):
        seen.append(today)
        raise RuntimeError('stop after the day is chosen')
    monkeypatch.setattr(b, '_gather', gather)
    with pytest.raises(RuntimeError):
        asyncio.run(b.build(_Conn()))
    assert seen == [dt.date(2026, 3, 9)]


def test_the_citys_day_is_new_yorks():
    cd = _load('_cityday_l22b', 'modules', 'cityday.py')
    assert cd.today(_LATE_EVENING) == dt.date(2026, 3, 9)
    assert cd.today(dt.datetime(2026, 7, 1, 3, 59, tzinfo=dt.timezone.utc)) == dt.date(2026, 6, 30)   # EDT
    assert cd.today(dt.datetime(2026, 7, 1, 4, 0, tzinfo=dt.timezone.utc)) == dt.date(2026, 7, 1)


def test_listings_with_no_open_posting_refuse_the_title_rollup():
    b = _load('_btr_l21', 'build_title_rollups.py')
    assert b.open_postings_refusal(2600, 0).startswith('no open posting among 2600')
    assert b.open_postings_refusal(2600, 1300) is None
    assert b.open_postings_refusal(0, 0) is None


@pytest.mark.skipif(not shutil.which('node'), reason='node not installed')
def test_the_browser_treats_an_unparseable_post_until_as_the_sql_does():
    src = open(os.path.join(ROOT, 'app', 'public', 'js', 'db-job-postings.js'), encoding='utf-8').read()
    listings = [{'jobId': '1', 'postingType': 'External', 'postingDate': '10/06/2026', 'postUntil': '2026-12-05'},
                {'jobId': '2', 'postingType': 'External', 'postingDate': '10/06/2026', 'postUntil': ''},
                {'jobId': '3', 'postingType': 'External', 'postingDate': '10/06/2026', 'postUntil': '05-DEC-2099'}]
    script = (src + '\nvar r = globalThis.DBJobPostings.fold(' + json.dumps(listings) + ');\n'
              'console.log(JSON.stringify({ids: r.open.map(function(p){return p.jobId;}), closed: r.closed}));')
    out = json.loads(subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True).stdout)
    # modules/jobpostings: no Post Until is open; one that does not parse is not (UNTIL_SQL is NULL).
    assert out == {'ids': ['2', '3'], 'closed': 1}
