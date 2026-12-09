"""Transactions search under load (2026-10-18).

Measured over 72h of prod logs: 21,546 transactions requests, 121 5xx, 108 of them
nginx's 120s timeout. The vendor widget on vendor and contract profiles was 62,000s
of the api's time (8,290 calls): a five-year `payee_name ILIKE '%name%'` scan for 10
rows. Fixes, each pinned here: a time limit on every transactions/facets query, the
widget asking by exact name (falling back to the substring match), a bigger cache,
and a page that no longer waits 300s for its filter lists.
"""
import importlib.util
import io
import os
import re
import time

import pytest

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))


def _read(*p):
    return io.open(os.path.join(ROOT, *p), encoding='utf-8').read()


def _code(src):
    return '\n'.join(l for l in src.split('\n') if not l.lstrip().startswith('#'))


OCE = _code(_read('api', 'routers', 'oce.py'))


def _duckpool():
    spec = importlib.util.spec_from_file_location('duckpool_real', os.path.join(ROOT, 'api', 'modules', 'duckpool.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_a_timed_cursor_stops_a_long_query_and_leaves_the_connection_usable():
    duckdb = pytest.importorskip('duckdb')
    con = duckdb.connect()
    cur = _duckpool().timed_cursor(con.cursor(), 0.3)
    t0 = time.time()
    with pytest.raises(duckdb.InterruptException):
        cur.execute('SELECT count(*) FROM range(100000000000)').fetchall()
    assert time.time() - t0 < 5, 'the interrupt did not land near its limit'
    cur.close()
    assert con.cursor().execute('SELECT 42').fetchone() == (42,)


def test_a_closed_timed_cursor_never_fires():
    # ⚠ Timer.cancel() only sets an event: the timer's thread exits a moment LATER,
    # so `is_alive()` read right after close() raced it (failed CI on main
    # 2026-10-19 14:10, run 39266595388). What close() guarantees is that the
    # interrupt never runs; that is asserted directly, past the deadline.
    duckdb = pytest.importorskip('duckdb')
    con = duckdb.connect()
    cur = _duckpool().timed_cursor(con.cursor(), 0.2)
    assert cur.execute('SELECT 1').fetchone() == (1,)
    cur.close()
    # cancel() sets `finished` at once; the thread itself exits a moment later, so
    # is_alive() straight after close() raced on a busy CI runner (PR #882, #873).
    assert cur._timer.finished.is_set(), 'close() must cancel the interrupt timer'
    cur._timer.join(5)
    assert not cur._timer.is_alive()

    # What close() guarantees: the interrupt never runs, checked past the deadline.
    class Recording:
        interrupted = 0

        def interrupt(self):
            Recording.interrupted += 1

        def close(self):
            pass

    rec = _duckpool().timed_cursor(Recording(), 0.05)
    rec.close()
    time.sleep(0.2)                       # four times the deadline
    assert Recording.interrupted == 0


def _fn(name):
    body = OCE[OCE.index(f'def {name}('):]
    return body[:body.index('\ndef ', 1)]


def test_every_transactions_and_facets_query_is_time_limited_and_answers_503():
    for fn in ('_query_transactions', '_query_spending_facets'):
        assert 'timed_cursor(_persistent_spending_connection().cursor(), TRANSACTIONS_QUERY_SECONDS)' in _fn(fn), fn
    for handler in ('list_transactions', 'get_transactions_facets'):
        h = _fn(handler)
        assert 'except duckdb.InterruptException:' in h and 'status_code=503' in h, handler
        assert h.index('except duckdb.InterruptException:') < h.index('except Exception'), handler


def test_the_time_budget_sits_under_the_pages_wait_and_nginxs():
    secs = float(re.search(r'"TRANSACTIONS_QUERY_SECONDS", "([0-9.]+)"', OCE).group(1))
    ctl = _read('app', 'app', 'Http', 'Controllers', 'ProcurementController.php')
    page = ctl[ctl.index('public function transactionsSearch'):]
    page = page[:page.index('return view(')]
    tx_wait = int(re.search(r'reqOCE\("/oce/transactions\?\{\$query\}", (\d+)\)', page).group(1))
    facet_wait = int(re.search(r'reqOCE\("/oce/transactions/facets\?" \. http_build_query\(\$active\), (\d+)\)', page).group(1))
    assert secs < tx_wait, 'the api must stop before the page stops waiting'
    assert tx_wait + facet_wait < 120, 'the page waited 300s for facets; nginx gives up at 120s'


def test_the_vendor_widget_asks_by_exact_name_and_falls_back_to_the_substring_match():
    where = _fn('_spending_where')
    assert 'clauses.append("payee_name = ?"); params.append(filters["vendor_exact"])' in where
    h = _fn('list_transactions')
    assert 'vendor_exact: Optional[str] = None' in h and '"vendor_exact": vendor_exact' in h
    fb = h[h.index('if filters.get("vendor_exact") and vendor_fallback and not result.get("total"):'):]
    assert '"vendor": filters["vendor_exact"], "vendor_exact": None' in fb[:800], 'no fallback to the substring match'
    assert '_payees_like' in fb[:800], 'the fallback reads the distinct payee names first (#1142)'
    # #1234: a caller that already proved the name exact turns the fallback off, and the
    # answer without it is cached apart from the answer with it.
    assert 'vendor_fallback: bool = True' in h
    assert 'if not vendor_fallback:' in h and 'cache_key += "|exact-only"' in h
    assert h.index('cache_key += "|exact-only"') < h.index('cached = _transactions_cache.get(cache_key)')
    widget = _read('app', 'resources', 'views', 'procurement', 'partials', 'transactions_table.blade.php')
    assert "filterParam === 'vendor' ? 'vendor_exact' : filterParam" in widget


def test_a_failed_widget_call_reads_as_an_error_never_as_zero():
    for f in ('transactions_table.blade.php', 'agency_body.blade.php'):
        src = _read('app', 'resources', 'views', 'procurement', 'partials', f)
        call = src[src.index('/oce/transactions?'):]
        call = call[:call.index('.then(data')]
        assert "if (!r.ok) throw new Error('HTTP ' + r.status)" in call, f


def test_the_cache_holds_two_thousand_entries():
    assert re.search(r'^_TRANSACTIONS_CACHE_MAX = 2000$', OCE, re.M)
