"""The spending search's substring filters read each column's distinct values, not every payment row.

`q` (payee, agency, spending or expense category), `vendor` (payee) and `agency` were `ILIKE '%x%'` over
every payment row of the window: over the default five years (15.9M rows) `q=Kaplan` took 4.6-5.0s on prod
alone, one client's ~40 concurrent `q=` searches all hit the 25s cap (503) on 2026-12-01, and `vendor=`
searches took 11-20s. `_resolve_text_filters` runs the same ILIKE over the distinct values of each column and
reads the rows by exact value. These tests run the page, the facets and the export over a synthetic lake with
awkward values (case, ILIKE wildcards, sub-vendor rows, a term that only an agency or a category holds, a
term no value holds) and compare every answer with the row scan it replaced.
"""
import asyncio
import os
import sys

import pytest

duckdb = pytest.importorskip('duckdb')

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
if API not in sys.path:
    sys.path.insert(0, API)

from tests.test_transactions_payee_fallback import PAYEES, oce, _lake  # noqa: E402,F401  (the fixture)

TERMS = ['ACME', 'acme inc', 'BETA_CORP', '50% OFF', 'IBM', 'NOBODY AT ALL', 'DEP', 'contract', 'N/A', 'E', '']


def _rows(r):
    return (r['total'], round(r['total_amount'], 6), [(x['payee_name'], x['check_amount']) for x in r['data']])


def _page(m, **kw):
    m._transactions_cache.clear()
    kw.setdefault('limit', 7)
    return _rows(asyncio.run(m.list_transactions(**kw)))


def _cases():
    out = []
    for t in TERMS:
        out += [dict(q=t), dict(q=t, sort='date', order='asc'), dict(q=t, fiscal_year=2025),
                dict(vendor=t), dict(vendor=t, sub_vendor='Yes'), dict(agency=t), dict(q=t, vendor='ACME', agency='de')]
    return out


def _everything(m):
    cases = _cases()
    pages = [_page(m, **kw) for kw in cases]
    facets = [m._query_spending_facets({k: v for k, v in kw.items() if k not in ('sort', 'order')}) for kw in cases]
    exports = [m._query_transactions_export(dict(kw), kw.get('sort', 'amount'), kw.get('order', 'desc')) for kw in cases]
    return pages, facets, exports


def test_every_answer_equals_the_row_scan_it_replaced(oce, monkeypatch):
    m, _ = oce
    got = _everything(m)
    monkeypatch.setattr(m, '_values_like', lambda *a: None)          # the old path: ILIKE over every row
    want = _everything(m)
    assert got == want
    totals = [p[0] for p in got[0]]
    assert any(totals) and not all(totals), 'the cases must include hits and misses'


def test_the_rows_are_read_by_exact_value(oce, monkeypatch):
    m, _ = oce
    seen = []
    real = m._spending_where
    monkeypatch.setattr(m, '_spending_where', lambda f: seen.append(f) or real(f))
    _page(m, q='acme', vendor='IBM', agency='de')
    f = seen[-1]
    assert not f.get('q') and not f.get('vendor') and not f.get('agency'), 'no ILIKE over the rows'
    assert dict(f['q_in'])['payee_name'] == ('ACME INC', 'Acme Widgets LLC', 'NEW ACME INC')
    assert f['vendor_in'] == ('IBM CORP',) and f['agency_in'] == ('DEP',)
    where, _ = real(f)
    assert 'ILIKE' not in where


def test_a_term_no_value_holds_matches_nothing_rather_than_everything(oce):
    m, _ = oce
    for kw in (dict(q='NOBODY AT ALL'), dict(vendor='NOBODY AT ALL'), dict(agency='NOBODY AT ALL')):
        assert _page(m, **kw)[0] == 0, kw
    assert m._in_clause('agency', []) == 'FALSE'


def test_a_list_that_cannot_be_built_keeps_the_ilike(oce, monkeypatch):
    m, _ = oce
    monkeypatch.setattr(m, '_PAYEE_IN_MAX', 2)
    f = m._resolve_text_filters(m.get_spending_files(None), {'q': 'E', 'vendor': 'E', 'agency': 'DEP'})
    assert f['q'] == 'E' and 'q_in' not in f, 'more payees than the cap: q keeps its ILIKE'
    assert f['vendor'] == 'E' and 'vendor_in' not in f
    assert f['agency_in'] == ('DEP',) and not f['agency']


def test_an_org_scope_is_never_replaced_by_the_agency_text(oce):
    m, _ = oce
    f = m._resolve_text_filters(m.get_spending_files(None), {'agency': 'D', 'agency_in': ('X',)})
    assert f['agency_in'] == ('X',) and f['agency'] == 'D'


def test_only_the_four_text_columns_can_be_matched():
    from routers import oce as m
    with pytest.raises(ValueError):
        m._values_like("['x']", 'check_amount; DROP', 'a')
