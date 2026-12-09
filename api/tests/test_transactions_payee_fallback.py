"""The vendor widget's substring fallback reads the distinct payee names, not every payment row (#1142).

An exact payee name that finds no payment falls back to `payee_name ILIKE '%name%'`. Over every row of the
lake that took 2.5-3.5s on prod (2026-11-22) and, for the four names timed, found nothing either. The same
ILIKE over the distinct names (59,271) takes ~0.05s; the rows are then read by exact name. These tests run
/oce/transactions over a synthetic lake with awkward names (case, ILIKE wildcards in the name, sub-vendor
rows, several fiscal years) and compare every answer with the row scan it replaced.
"""
import asyncio
import os
import sys
import types

import pytest

duckdb = pytest.importorskip('duckdb')

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
if API not in sys.path:
    sys.path.insert(0, API)

PAYEES = ['ACME INC', 'Acme Widgets LLC', 'NEW ACME INC', 'BETA_CORP', 'BETAXCORP', '50% OFF LLC', '500 OFF LLC',
          'IBM CORP', 'INTERNATIONAL BUSINESS MACHINES', 'ZETA']
NAMES = ['ACME', 'acme inc', 'BETA_CORP', '50% OFF', 'IBM', 'NOBODY AT ALL', 'ZETA', 'E', 'C']


def _lake(base, payees, years=(2025, 2026)):
    con = duckdb.connect()
    for fy in years:
        d = base / f'fiscal_year={fy}'
        d.mkdir(parents=True, exist_ok=True)
        rows = []
        for i, p in enumerate(payees):
            for sub in ('No', 'Yes'):
                rows.append(f"('CT{i}', '{fy - 1}-0{1 + i % 9}-1{i % 9}', {10 * (i + 1) + fy % 7}, "
                            f"'{p.replace(chr(39), chr(39) * 2)}', '{sub}', 'N/A', 'DEP', 'Contracts', 'Non-M/WBE', "
                            f"'No', 'N/A', 'x', 'y', 'z', 'No')")
        con.execute(
            f"COPY (SELECT * FROM (VALUES {', '.join(rows)}) AS t(contract_id, issue_date, check_amount, payee_name, "
            f"sub_vendor, associated_prime_vendor, agency, spending_category, mwbe_category, woman_owned_business, "
            f"expense_category, industry, department, budget_code, emerging_business)) "
            f"TO '{d}/chunk_0001.parquet' (FORMAT PARQUET)")
    con.close()


@pytest.fixture
def oce(tmp_path, monkeypatch):
    from routers import oce as m
    base = tmp_path / 'spending'
    _lake(base, PAYEES)
    monkeypatch.setattr(m, 'SPENDING_DATA_BASE', str(base))
    monkeypatch.setattr(m, '_persistent_spending_connection', duckdb.connect)
    monkeypatch.setattr(m, 'get_spending_connection', duckdb.connect)
    monkeypatch.setattr(m, 'default_spending_years', lambda: [2026, 2025])
    monkeypatch.setattr(m, '_local_spending_years', lambda: [2026, 2025])
    cols = set(m._TRANSACTION_COLS) | set(m._MWBE_COLS) | {'fiscal_year'}
    monkeypatch.setitem(m._spending_schema_cache, 'cols', cols)
    monkeypatch.setitem(m._spending_schema_cache, 'ts', float('inf'))

    async def run(fn, *a):
        return fn(*a)
    monkeypatch.setattr(m, 'to_duckdb_thread', run)
    monkeypatch.setattr(m, 'timed_cursor', lambda cur, secs: cur)

    async def no_rows(*a, **k):
        return []
    monkeypatch.setattr(m, 'PostgresModelAsync', types.SimpleNamespace(select_safe=no_rows))
    monkeypatch.setattr(m, '_PAYEE_NAMES', {})
    m._transactions_cache.clear()
    return m, base


def _ask(m, **kw):
    m._transactions_cache.clear()
    kw.setdefault('limit', 10)
    kw.setdefault('sort', 'date')
    kw.setdefault('order', 'desc')
    return asyncio.run(m.list_transactions(**kw))


def _answer(r):
    return (r['total'], r['total_amount'], r.get('vendor_match'), [(x['payee_name'], x['check_amount']) for x in r['data']])


def test_every_fallback_answer_equals_the_row_scan_it_replaced(oce, monkeypatch):
    m, _ = oce
    cases = [dict(vendor_exact=n) for n in NAMES]
    cases += [dict(vendor_exact=n, fiscal_year=2025) for n in NAMES]
    cases += [dict(vendor_exact=n, sub_vendor='Yes', sort='amount') for n in NAMES]
    got = [_answer(_ask(m, **kw)) for kw in cases]
    monkeypatch.setattr(m, '_payees_like', lambda files, name: None)   # the old path: ILIKE over every row
    want = [_answer(_ask(m, **kw)) for kw in cases]
    assert got == want
    assert any(g[0] for g in got) and any(not g[0] for g in got), 'the cases must include hits and misses'


def test_a_name_no_payee_contains_runs_no_second_row_query(oce, monkeypatch):
    m, _ = oce
    calls = []
    real = m._query_transactions
    monkeypatch.setattr(m, '_query_transactions', lambda *a: calls.append(a[0]) or real(*a))
    r = _ask(m, vendor_exact='NOBODY AT ALL')
    assert r['total'] == 0 and r['vendor_match'] == 'contains'
    assert len(calls) == 1, 'the substring scan over every row is what #1142 removed'
    calls.clear()
    r = _ask(m, vendor_exact='ACME')
    assert r['total'] > 0 and r['vendor_match'] == 'contains'
    assert len(calls) == 2 and calls[1].get('vendor_in') and not calls[1].get('vendor'), 'read by exact names'


def test_too_many_matches_scan_the_rows_as_before(oce, monkeypatch):
    m, _ = oce
    monkeypatch.setattr(m, '_PAYEE_IN_MAX', 2)
    assert m._payees_like(m.get_spending_files(None), 'E') is None
    assert m._payees_like(m.get_spending_files(None), 'IBM') == ['IBM CORP']


def test_the_names_are_rebuilt_when_the_lake_changes(oce):
    m, base = oce
    files = m.get_spending_files(None)
    assert m._payees_like(files, 'OMEGA') == []
    import time
    time.sleep(0.01)
    _lake(base, PAYEES + ['OMEGA HOLDINGS'], years=(2026,))      # the daily refresh rewrites a year
    assert m._payees_like(files, 'OMEGA') == ['OMEGA HOLDINGS']


def test_the_name_list_never_reaches_duckdb_as_a_list_parameter():
    src = open(os.path.join(API, 'routers', 'oce.py'), encoding='utf-8').read()
    fn = src.split('def _values_like(')[1].split('\ndef ')[0]
    assert 'string_split(?, chr(10))' in fn
