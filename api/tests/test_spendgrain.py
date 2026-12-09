"""A sub-vendor row in the spending lake is never added to money the City paid.

Checkbook's Spending feed mixes City disbursements (`sub_vendor = 'No'`) with payments
PRIMES report making on to their subcontractors (`sub_vendor = 'Yes'`), and the prime's
own rows already hold that money (modules/spendgrain: sources, and Checkbook's own
spent-to-date matching the prime-only sum to the cent on 388 of 775 contracts, prime +
subs on 0). Summing every row made 607 registered contracts read paid > committed.

Two kinds of guard:
  1. a source scan: every function in api/ whose SQL sums `check_amount` applies the
     rule, through modules/spendgrain or `_spending_where` (which always applies it);
  2. behaviour: the main paths run over a tiny synthetic lake of prime + sub rows, and
     each must report City payments only, with the sub money stated apart.
"""
import ast
import os
import re

import pytest

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))

# ── 1. the source scan ───────────────────────────────────────────────────────

# Files that sum `check_amount` over something that is NOT the City spending lake.
NOT_THE_SPENDING_LAKE = {
    # NYCHA's own lake: its extractor requests no sub_vendor column, and its only
    # document-less rows are Payroll (725,144 rows, no vendor; measured 2026-10-08).
    'routers/nycha.py', 'build_nycha_spending_parquet.py', 'build_nycha_vendor_crosswalk.py',
    'extractors/checkbook_spending_nycha.py',
}
# A sum that reads ONLY the sub-vendor rows: the lens, stated apart from paid.
SUB_VENDOR_LENS = {('routers/oce.py', '_query_subvendors')}

_SQL_SUM = re.compile(r'\bsum\s*\(', re.I)
_APPLIES = re.compile(r'\bspendgrain\.(CITY_PAYMENT|SUB_REPORTED|payment_type)\b|\b_spending_where\(')


def _sql_text(node) -> str:
    """Every string literal (f-string parts too) inside a function, docstrings left out:
    its SQL."""
    docs = set()
    for n in ast.walk(node):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.body \
                and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant):
            docs.add(id(n.body[0].value))
    out = []
    for n in ast.walk(node):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs:
            out.append(n.value)
    return ' '.join(out)


def _lake_sums():
    """(file, function, applies-the-rule) for each innermost function whose SQL sums
    check_amount."""
    found = []
    for root, dirs, files in os.walk(API):
        dirs[:] = [d for d in dirs if d not in ('tests', '__pycache__', 'node_modules')]
        for f in files:
            if not f.endswith('.py') or f == 'conftest.py':
                continue
            path = os.path.join(root, f)
            rel = os.path.relpath(path, API)
            src = open(path, encoding='utf-8').read()
            if 'check_amount' not in src:
                continue
            tree = ast.parse(src)
            funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            for fn in funcs:
                # innermost: a function holding a nested def is judged by its own SQL only
                inner = [n for n in ast.walk(fn) if n is not fn
                         and isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
                sql = _sql_text(fn)
                for n in inner:
                    sql = sql.replace(_sql_text(n), ' ')
                if 'check_amount' in sql and _SQL_SUM.search(sql):
                    seg = ast.get_source_segment(src, fn)
                    for n in inner:
                        seg = seg.replace(ast.get_source_segment(src, n) or '', ' ')
                    found.append((rel, fn.name, bool(_APPLIES.search(seg))))
    return found


def test_the_scan_finds_the_known_lake_sums():
    """A guard that finds nothing passes vacuously: it must see the sites it guards."""
    names = {(f, fn) for f, fn, _ in _lake_sums()}
    for site in [('routers/oce.py', '_get_checkbook_summary'), ('routers/oce.py', '_query_contract_spend_map'),
                 ('routers/oce.py', '_query_contract_detail'), ('routers/oce.py', '_scan_contract_spend'),
                 ('routers/oce.py', '_query_transactions'), ('routers/oce.py', '_query_spending_charts'),
                 ('routers/oce.py', '_query_spending_facets'), ('routers/oce.py', '_query_spending_top'),
                 ('routers/oce.py', '_query_subvendors'), ('routers/oce.py', '_query_mwbe'),
                 ('routers/oce.py', '_q'), ('build_contract_timeline.py', 'build_duckdb'),
                 ('refresh_master_orders.py', 'candidate_orders')]:
        assert site in names, f'the scan no longer sees {site}'


def test_every_lake_sum_of_check_amount_applies_the_city_payment_rule():
    bad = [(f, fn) for f, fn, ok in _lake_sums()
           if not ok and f not in NOT_THE_SPENDING_LAKE and (f, fn) not in SUB_VENDOR_LENS]
    assert not bad, ('these sum check_amount over the spending lake without modules/spendgrain, so a '
                     f'prime-reported sub-vendor payment is counted as a second City payment: {bad}')


def test_the_licence_scan_reads_city_payments_only():
    """Its SUM is over an alias (`amt`), so the generic scan cannot see it: pinned here."""
    src = open(os.path.join(API, 'routers/licenses.py'), encoding='utf-8').read()
    m = re.search(r'(?ms)^def _scan_spend_by_year\(.*?^def ', src)
    assert m and 'spendgrain.CITY_PAYMENT' in m.group(0)


def test_the_rule_is_a_raw_column_predicate():
    """Parquet pruning needs the bare column (CLAUDE.md, the spending lake)."""
    from modules import spendgrain
    assert spendgrain.CITY_PAYMENT == "sub_vendor IS DISTINCT FROM 'Yes'"
    assert spendgrain.SUB_REPORTED == "sub_vendor = 'Yes'"
    assert spendgrain.payment_type(None) == spendgrain.payment_type('') == spendgrain.payment_type('No') \
        == spendgrain.CITY_PAYMENT
    assert spendgrain.payment_type('Yes') == spendgrain.SUB_REPORTED


# ── 2. behaviour over a synthetic lake ───────────────────────────────────────

duckdb = pytest.importorskip('duckdb')

CT = 'CT182620238805276'
ROWS = [
    # contract_id, issue_date, amount, payee, sub_vendor, prime, agency, category, mwbe, woman, fy
    (CT, '2024-08-15', 100.0, 'GOWANUS CANAL CONSTRUCTORS', 'No', 'N/A', 'DEP', 'Capital Contracts', 'Non-M/WBE', 'No', 2025),
    (CT, '2025-09-20', 250.0, 'GOWANUS CANAL CONSTRUCTORS', 'No', 'N/A', 'DEP', 'Capital Contracts', 'Non-M/WBE', 'No', 2026),
    # the prime passing 400 on to its sub, out of the 350 above and later receipts
    (CT, '2025-10-10', 400.0, 'KELLER NORTH AMERICA INC', 'Yes', 'GOWANUS CANAL CONSTRUCTORS', 'DEP', 'Contracts',
     'Black American', 'Yes', 2026),
    ('CT185020221402086', '2025-07-02', 50.0, 'OTHER INC', 'No', 'N/A', 'DOT', 'Contracts', 'Asian American', 'Yes', 2026),
]
CITY, SUB = 400.0, 400.0          # City payments: 100 + 250 + 50; sub-reported: 400


@pytest.fixture
def lake(tmp_path, monkeypatch):
    from routers import oce
    base = tmp_path / 'spending'
    con = duckdb.connect()
    for fy in (2025, 2026):
        d = base / f'fiscal_year={fy}'
        d.mkdir(parents=True)
        vals = ', '.join("('%s','%s',%s,'%s','%s','%s','%s','%s','%s','%s','N/A','x','y','z','No')" % r[:10]
                         for r in ROWS if r[10] == fy)
        con.execute(
            f"COPY (SELECT * FROM (VALUES {vals}) AS t(contract_id, issue_date, check_amount, payee_name, "
            f"sub_vendor, associated_prime_vendor, agency, spending_category, mwbe_category, "
            f"woman_owned_business, expense_category, industry, department, budget_code, emerging_business)) "
            f"TO '{d}/chunk_0001.parquet' (FORMAT PARQUET)")
    con.close()
    monkeypatch.setattr(oce, 'SPENDING_DATA_BASE', str(base))
    monkeypatch.setattr(oce, '_persistent_spending_connection', duckdb.connect)
    monkeypatch.setattr(oce, 'get_spending_connection', duckdb.connect)
    cols = set(oce._TRANSACTION_COLS) | set(oce._MWBE_COLS) | {'fiscal_year'}
    monkeypatch.setitem(oce._spending_schema_cache, 'cols', cols)
    monkeypatch.setitem(oce._spending_schema_cache, 'ts', float('inf'))
    monkeypatch.setenv('SPENDING_DATA_BASE', str(tmp_path))
    return oce


def test_a_contracts_paid_is_the_city_payments(lake):
    m = lake._query_contract_spend_map({CT})
    assert m[CT]['spent_to_date'] == 350.0 and m[CT]['payment_count'] == 2


def test_a_contracts_timeline_leaves_the_sub_row_out_and_its_payees_keep_it_labelled(lake):
    d = lake._query_contract_detail(CT, '2024-08-15', '2025-10-10')
    assert d['timeline']['values'] == [100.0, 250.0] and '2025-10' not in d['timeline']['labels']
    sub = {v['payee']: v for v in d['vendors']}['KELLER NORTH AMERICA INC']
    assert sub['reported_by_prime'] is True and sub['prime_vendor'] == 'GOWANUS CANAL CONSTRUCTORS'


def test_the_queues_utilisation_reads_city_payments(lake):
    assert lake._scan_contract_spend([CT]) == {CT: 350.0}


def test_transactions_total_city_payments_and_list_subs_only_when_asked(lake):
    base = {'fiscal_year': None}
    city = lake._query_transactions(base, 'amount', 'desc', 50, 0)
    assert city['total_amount'] == CITY and city['total'] == 3
    assert 'KELLER NORTH AMERICA INC' not in {r['payee_name'] for r in city['data']}
    assert lake._query_transactions({**base, 'sub_vendor': 'No'}, 'amount', 'desc', 50, 0)['total_amount'] == CITY
    subs = lake._query_transactions({**base, 'sub_vendor': 'Yes'}, 'amount', 'desc', 50, 0)
    assert subs['total_amount'] == SUB and [r['payee_name'] for r in subs['data']] == ['KELLER NORTH AMERICA INC']


def test_facets_top_charts_and_the_summary_count_city_payments(lake):
    f = lake._query_spending_facets({'fiscal_year': None})
    assert {r['value']: r['amount'] for r in f['agency']} == {'DEP': 350.0, 'DOT': 50.0}
    top = lake._query_spending_top(None, 5)
    assert 'KELLER NORTH AMERICA INC' not in {r['value'] for r in top['payees']}
    assert {r['value']: r['amount'] for r in top['contracts']}[CT] == 350.0
    ch = lake._query_spending_charts()
    assert dict(zip(ch['by_year']['labels'], ch['by_year']['values'])) == {'2025': 100.0, '2026': 300.0}
    s = lake._get_checkbook_summary()
    assert s['total'] == CITY and s['transactions'] == 3


def test_mwbe_states_city_and_sub_figures_apart_never_summed(lake):
    m = lake._query_mwbe(None, 15)
    assert m['certified_mwbe']['total_amount'] == 50.0, 'a sub row counted as a City payment to an M/WBE'
    assert m['woman_owned']['total_amount'] == 50.0
    assert m['sub_vendor_reported']['certified_mwbe']['total_amount'] == 400.0
    assert m['sub_vendor_reported']['woman_owned']['total_amount'] == 400.0
    assert 'not added to paid' in m['sub_vendor_reported']['label']


def test_the_sub_vendor_lens_reads_only_the_sub_rows(lake):
    s = lake._query_subvendors(None, 8)
    assert s['total_amount'] == SUB and s['payment_count'] == 1 and 'not added to paid' in s['label']


def test_the_licence_spend_reads_city_payments(lake):
    from routers import licenses
    year_rows, paid_ids, _, per_id, _, _, _ = licenses._scan_spend_by_year([CT], [], 2025)
    assert per_id[CT] == 350.0
    assert sum(r['paid'] for r in year_rows) == 350.0


def test_the_precomputed_contract_spend_reads_city_payments(lake):
    pytest.importorskip('asyncpg')
    import build_contract_timeline as b
    spend, timeline, payees = b.build_duckdb([CT])
    (row,) = spend
    assert row[1] == 350.0 and row[2] == 2, 'contract_spend summed the sub row'
    assert sorted(m for k, m, t in timeline) == ['2024-08', '2025-09'], 'contract_timeline holds the sub month'
    assert {p[2]: p[3] for p in payees}['KELLER NORTH AMERICA INC'] == 'Yes', 'the payee rollup lost the sub'


def test_an_orders_payee_is_who_the_city_paid_never_a_sub_vendor(lake):
    """The master agreement page's "Who was paid" (2026-10-17): the payee map comes from the
    same City-payment rows, so KELLER's $400 sub-vendor row, larger than any City payment on
    the contract, can never be named as who was paid."""
    from routers import licenses
    out = licenses._scan_spend_by_year([CT], [CT], 2025)
    payee = out[6]
    assert set(payee) == {CT} and payee[CT] != 'KELLER NORTH AMERICA INC' and payee[CT], payee
    orders = [{"order_id": CT, "payee": payee[CT], "paid": out[3][CT]},
              {"order_id": "DO2", "payee": payee[CT], "paid": 5.0}, {"order_id": "DO3", "payee": "X", "paid": 0.0}]
    assert licenses._orders_by_payee(orders) == [{"payee": payee[CT], "orders": 2, "paid": 355.0}], \
        'an unpaid order is left out, never shown as a $0 payee'
