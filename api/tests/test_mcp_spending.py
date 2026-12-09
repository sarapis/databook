"""get_spending states what the City PAID (Checkbook) as the Spending pages serve it
(procurement plan P2.1), and get_agency_procurement is the agency profile under its own
name (P2.2).

Pinned here, by running the tools against stubbed endpoints:
- paid is stated apart from committed money and from registered amounts, each labelled,
  never summed; the shares and remainders are printed by the tool;
- the tool reads the pages' endpoints and writes no lake SQL of its own;
- an agency is resolved over CHECKBOOK's strings and merged on org id, its paid figure
  the exact per-string totals, never a substring read; a spelling that a substring
  filter would confuse with another agency is left out of the substring breakdowns;
- a vendor is one supplier id, read under its exact payee name, and a read that caught
  another payee is never quoted as the vendor's ("IBM" caught "BH & S LEIBMAN" on prod);
- a cold or unreadable lake is "not available", never $0;
- a window says which fiscal years it covers, and says when the current year is not in it.

Needs the `mcp` package: skipped without it, run in CI's api job with REQUIRE_MCP=1
(as test_mcp_procurement_pages.py).
"""
import ast
import asyncio
import importlib.util
import os
import re
import sys

import pytest

if os.environ.get('REQUIRE_MCP') != '1':
    pytest.importorskip('mcp')

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, API)
import mcp_server  # noqa: E402


def _real(name):
    # conftest replaces the `modules` package with a MagicMock: load the real one by path.
    spec = importlib.util.spec_from_file_location(f'{name}_for_spend_tests', os.path.join(API, 'modules', f'{name}.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _text(result):
    return result if isinstance(result, str) else result.content[0].text


def _arts(result):
    return {} if isinstance(result, str) else {a['id']: a for a in result.structuredContent['artifacts']}


def _run(coro):
    return asyncio.run(coro)


# ── Checkbook's agency strings (they are not PASSPort's) ───────────────────────

DCWP = ['Department of Consumer & Worker Protection', 'DEPT OF CONSUMER & WORKER PROTECTION']
OTI = 'Department of Information Technology and Telecommunications'
FIN, FIN_PAY = 'Department of Finance', 'Department of Finance Payroll Unit'
SNP = 'Office of Prosecution - Special Narcotics'
ORGS = {DCWP[0]: 170010010, DCWP[1]: 170010010, OTI: 170010858, FIN: 170010020}
ORG_NAMES = {170010010: 'Department of Consumer and Worker Protection', 170010858: 'Office of Technology and Innovation',
             170010020: 'Department of Finance'}


class FakeAlias:
    key = staticmethod(lambda n: ' '.join((n or '').split()).upper())

    @staticmethod
    def agency_strings_for_term(term, logger=None):
        # the seed maps PASSPort's strings, never Checkbook's
        return {'DCWP': ['DEPARTMENT OF CONSUMER AND WORKER PROTECTION'], 'OTI': [OTI.upper()]}.get((term or '').upper(), [])

    @staticmethod
    async def org_ids_for_term(pg, term, logger=None):
        # the org register's acronyms: DCWP reaches Checkbook's strings only through its org
        return {'DCWP': ['170010010']}.get((term or '').upper(), [])

    @staticmethod
    async def resolve_many(pg, names, logger=None):
        return {n.strip(): ORGS[n.strip()] for n in names if n and n.strip() in ORGS}

    @staticmethod
    async def org_names(pg, ids, logger=None):
        return {i: ORG_NAMES[i] for i in ids if i in ORG_NAMES}

    @staticmethod
    async def group_by_org(pg, rows, name_key, sum_keys, logger=None, **kw):
        groups = {}
        for i, r in enumerate(rows):
            oid = ORGS.get(r[name_key])
            g = groups.setdefault(('org', oid) if oid else ('row', i), [])
            g.append(r)
        out = []
        for (kind, oid), members in groups.items():
            row = dict(max(members, key=lambda r: r[sum_keys[0]]))
            for k in sum_keys:
                row[k] = sum(r[k] for r in members)
            row['org_id'] = oid if kind == 'org' else None
            row['spellings'] = [r[name_key] for r in members]
            if len(members) > 1:
                row[name_key] = ORG_NAMES[oid]
            out.append(row)
        return out


AGENCY_FACET = [  # FY2022-FY2026, exact GROUP BY agency (the explorer's facet)
    {'value': 'Department of Education', 'count': 7_872_379, 'amount': 182_361_900_000.0},
    {'value': DCWP[0], 'count': 13_252, 'amount': 269_300_000.0},
    {'value': DCWP[1], 'count': 4_310, 'amount': 69_500_000.0},
    {'value': OTI, 'count': 82_407, 'amount': 5_155_400_000.0},
    {'value': FIN, 'count': 72_892, 'amount': 11_885_900_000.0},
    {'value': FIN_PAY, 'count': 100, 'amount': 1_000_000.0},
    {'value': SNP, 'count': 3242, 'amount': 130_800_000.0},
]
CITY_TOTAL = 671_891_000_000.0
CHARTS = {'by_year': {'labels': ['2022', '2023', '2024', '2025', '2026'],
                      'values': [123.76e9, 125.49e9, 137.79e9, 138.99e9, 145.86e9]}}


def _agency_facets_for(params):
    """The explorer's facets: by year when asked, filtered by a SUBSTRING when asked."""
    fy, ag = params.get('fiscal_year'), params.get('agency')
    if ag:
        hit = [r for r in AGENCY_FACET if ag.lower() in r['value'].lower()]
        amt = sum(r['amount'] for r in hit)
        return {'agency': AGENCY_FACET,
                'spending_category': [{'value': 'Contracts', 'count': 9000, 'amount': amt * 0.6},
                                      {'value': 'Payroll', 'count': 8000, 'amount': amt * 0.4}],
                'expense_category': [{'value': 'PROFESSIONAL SERVICES', 'count': 10, 'amount': amt * 0.5},
                                     {'value': 'SALARIES', 'count': 10, 'amount': amt * 0.4},
                                     {'value': 'SUPPLIES', 'count': 10, 'amount': amt * 0.1}]}
    if fy:
        return {'agency': [{**r, 'amount': r['amount'] / 5, 'count': r['count'] // 5} for r in AGENCY_FACET],
                'spending_category': []}
    return {'agency': AGENCY_FACET,
            'spending_category': [{'value': 'Contracts', 'count': 1, 'amount': 300e9},
                                  {'value': 'Payroll', 'count': 1, 'amount': 200e9},
                                  {'value': 'Others', 'count': 1, 'amount': 171.891e9}]}


VENDOR = {
    'vendor': {'name': 'DELL MARKETING LP', 'passport_supplier_id': '1697377'},
    'spend': {'available': True, 'awarded': 29_106_692.0, 'paid': 23_647_630.0, 'payments': 174, 'pct_used': 81.2,
              'ceiling': 931_066_464.0, 'ceiling_count': 2, 'in_approval': 272_245.0, 'in_approval_count': 4},
    'contracts': [
        {'contract_id': 'CT1-858-1', 'contract_title': 'Laptops', 'agency': 'OTI', 'value': 20e6,
         'spent_to_date': 18e6, 'pct_used': 90.0, 'amount_kind': 'committed', 'spend_available': True},
        {'contract_id': 'CT1-040-2', 'contract_title': 'Servers', 'agency': 'DOE', 'value': 9_106_692.0,
         'spent_to_date': 5_647_630.0, 'pct_used': 62.0, 'amount_kind': 'committed', 'spend_available': True},
        {'contract_id': 'MMA1-857-3', 'contract_title': 'Reseller', 'agency': 'DCAS', 'value': 931_066_464.0,
         'spent_to_date': 0.0, 'amount_kind': 'ceiling', 'spend_available': True}],
}


def _payment(payee, amount, **kw):
    return {'payee_name': payee, 'agency': OTI, 'check_amount': str(amount), 'issue_date': '2024-12-02',
            'spending_category': 'Contracts', 'contract_id': 'DO185820259905669', 'expense_category': 'EQUIPMENT',
            'sub_vendor': 'No', 'vendor_id': '9999', 'passport_contract_id': None, **kw}


def _transactions_for(params, other_payee=None, sub_paid=0.0, exact_rows=True):
    """The api's /oce/transactions. `vendor_exact` matches the payee name exactly and,
    finding nothing, falls back to the substring match (`vendor_match`) unless
    `vendor_fallback=false`; `exact_rows=False` is a payee Checkbook spells otherwise."""
    if params.get('vendor_exact'):
        ve, rest = params['vendor_exact'], {k: v for k, v in params.items()
                                            if k not in ('vendor_exact', 'vendor_fallback')}
        if exact_rows and ve == 'DELL MARKETING LP':
            return {**_transactions_for({**rest, 'vendor': ve}, None, sub_paid), 'vendor_match': 'exact'}
        if params.get('vendor_fallback') == 'false':
            return {'data': [], 'total': 0, 'total_amount': 0.0, 'vendor_match': 'exact'}
        return {**_transactions_for({**rest, 'vendor': ve}, other_payee, sub_paid), 'vendor_match': 'contains'}
    v, fy, sort = params.get('vendor'), params.get('fiscal_year'), params.get('sort')
    if params.get('sub_vendor') == 'Yes':   # what primes report paying it as their sub
        return {'data': [], 'total': 7 if sub_paid else 0, 'total_amount': sub_paid}
    if v == 'DELL MARKETING LP':
        names = sorted(['DELL MARKETING LP'] + ([other_payee] if other_payee else []))
        if sort == 'vendor':
            first = names[0] if params.get('order') == 'asc' else names[-1]
            return {'data': [_payment(first, 1.0)], 'total': 3353, 'total_amount': 797_645_015.0}
        if fy:
            return {'data': [], 'total': 600, 'total_amount': 150e6 + fy}
        return {'data': [_payment('DELL MARKETING LP', 16_287_205.58),
                         _payment('DELL MARKETING LP', 9_000_000.0, passport_contract_id='CT1-858-1')],
                'total': 3353, 'total_amount': 797_645_015.0}
    if params.get('agency'):
        return {'data': [_payment('SHI INTERNATIONAL CORP', 15_204_965.46)], 'total': 82_407,
                'total_amount': 5_155_400_000.0}
    return {'data': [], 'total': 26_300_000, 'total_amount': CITY_TOTAL}


@pytest.fixture
def stub(monkeypatch):
    calls = {'ds_get': [], 'payloads': {
        '/oce/transactions/charts': CHARTS,
        '/oce/transactions/facets': _agency_facets_for,
        '/oce/transactions': _transactions_for,
        '/oce/spending/subvendors': lambda p: {'total_amount': 12e6, 'payment_count': 40, 'top_subvendors': [
            {'payee': 'SUB ONE', 'prime': 'PRIME CO', 'amount': 8e6, 'payments': 30},
            {'payee': 'SUB TWO', 'prime': 'PRIME CO', 'amount': 4e6, 'payments': 10}], 'top_primes': []},
        '/oce/spending/top': {'payees': [
            {'value': 'GE INSTR & SCH LEADERSHIP - PS', 'count': 5749, 'amount': 7.75e9},
            {'value': 'DELL MARKETING LP', 'count': 100, 'amount': 0.8e9},
            {'value': 'SHARED NAME INC', 'count': 9, 'amount': 0.1e9}],
            'contracts': [{'value': 'PON1069MMIS0002025', 'count': 334, 'amount': 5.9e9, 'passport_contract_id': None},
                          {'value': 'CT182620238805276', 'count': 575, 'amount': 0.44e9,
                           'passport_contract_id': 'CT1-826-20238805276'}],
            'expense_categories': [], 'agencies': []},
        '/oce/vendor/1697377': VENDOR,
    }}

    async def query(sql, *args):
        if 'array_agg(DISTINCT "PASSPort Supplier-ID")' in sql:      # _vendor_name_ids
            known = {'dell marketing lp': ['1697377'], 'shi international corp': ['1638513'],
                     'shared name inc': ['1', '2'], 'sub one': ['501']}
            return [{'nm': k, 'ids': v} for k, v in known.items() if k in args[0]]
        if 'FROM vendors' in sql and 'PASSPort Supplier-ID" = $1' in sql:   # _resolve_vendor
            t = args[0].strip().lower()
            if t in ('1697377', 'dell marketing lp'):
                return [{'id': '1697377', 'name': 'DELL MARKETING LP'}]
            if t == 'shared name inc':
                return [{'id': '1', 'name': 'SHARED NAME INC'}, {'id': '2', 'name': 'SHARED NAME INC'}]
            return []
        return []

    async def ds_get(path, **params):
        params = {k: v for k, v in params.items() if v not in (None, '')}
        calls['ds_get'].append((path, params))
        p = calls['payloads'].get(path)
        return p(params) if callable(p) else p

    monkeypatch.setattr(mcp_server, 'query', query)
    monkeypatch.setattr(mcp_server, '_ds_get', ds_get)
    monkeypatch.setattr(mcp_server, 'vendorids', _real('vendorids'))
    monkeypatch.setattr(mcp_server, 'contractkind', _real('contractkind'))
    monkeypatch.setattr(mcp_server, 'agencyalias', FakeAlias)
    monkeypatch.setattr(mcp_server, '_current_fy', lambda today=None: 2027)
    return calls


# ── the rules ─────────────────────────────────────────────────────────────────

SPENDING_FUNCS = ('get_spending', '_spending_city', '_spending_agency', '_spending_vendor', '_spending_contract',
                  '_spend_window', '_payment_rows')


def test_spending_reads_the_pages_endpoints_and_writes_no_lake_sql():
    src = open(os.path.join(API, 'mcp_server.py'), encoding='utf-8').read()
    tree = ast.parse(src)
    funcs = {n.name: ast.get_source_segment(src, n) for n in tree.body
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    for name in SPENDING_FUNCS:
        code = funcs[name]
        assert not re.search(r'read_parquet|duckdb|\bSELECT\b', code), f'{name} writes its own SQL'
    paths = set(re.findall(r'_ds_get\(\s*f?"(/oce[^"?{]*)', '\n'.join(funcs[n] for n in SPENDING_FUNCS)))
    assert paths == {'/oce/transactions', '/oce/transactions/facets', '/oce/transactions/charts',
                     '/oce/spending/top', '/oce/spending/subvendors', '/oce/vendor/', '/oce/contract/'}


def test_the_spending_endpoints_cite_the_lake():
    srcs = _real('answersources')._derive(open(os.path.join(API, 'mcp_server.py'), encoding='utf-8').read())
    assert {'lake:spending', 'vendors', 'contracts', 'wegov_orgs'} <= set(srcs['get_spending'])
    assert not [s for s in srcs['get_spending'] if s.startswith('endpoint:')], 'an endpoint with no sources'
    assert srcs['get_agency_procurement'] == srcs['get_contract_stats']


def test_citywide_paid_is_split_by_category_with_shares_and_the_remainder(stub):
    res = _run(mcp_server.get_spending())
    out = _text(res)
    assert '- Paid: $671,891.0M in 26,300,000 payments.' in out
    assert '- Payroll: $200,000.0M (29.8%), 1 payment' in out
    assert 'only Contracts and Capital Contracts are payments on contracts' in out
    # 300 + 200 + 171.891 = the whole: no unrecorded rest to print
    assert 'No category recorded' not in out
    assert '**By fiscal year:** FY2022: $123,760.0M; FY2023' in out


def test_citywide_agencies_merge_checkbooks_spellings_before_ranking(stub):
    out = _text(_run(mcp_server.get_spending(limit=4)))
    # DCWP's two strings are one agency: $269.3M + $69.5M, one row, under the org's name
    assert '- Department of Consumer and Worker Protection: $338.8M (0.1%), 17,562 payments | https://databook.nyc/o/170010010-' in out
    assert 'DEPT OF CONSUMER' not in out
    # the rows shown and the rest, printed
    res = _run(mcp_server.get_spending(limit=3))
    out = _text(res)
    assert '- The 3 agencies above: $199,403.2M (29.7%); the rest: $472,487.8M (70.3%).' in out
    t = _arts(res)['city_spending_agencies']
    assert t['total_rows'] == 6 and [r['value'] for r in t['rows']][3] == 'Department of Consumer and Worker Protection'
    # an unresolved agency links the explorer filtered to it; a resolved one its org page, by the org's name
    assert t['rows'][0]['url'] == 'https://databook.nyc/procurement/transactions/search?agency=Department+of+Education&fiscal_year=2026'
    assert t['rows'][2]['url'].startswith('https://databook.nyc/o/170010858-office-of-technology-and-innovation/')


def test_citywide_payees_and_contracts_link_only_what_they_are(stub):
    res = _run(mcp_server.get_spending())
    out = _text(res)
    assert '- DELL MARKETING LP: $800.0M (0.1%), 100 payments | https://databook.nyc/procurement/vendor/1697377' in out
    assert '- SHARED NAME INC: $100.0M' in out and 'name shared by 2 registered vendors' in out
    assert 'GE INSTR & SCH LEADERSHIP - PS: $7,750.0M (1.2%), 5,749 payments | (no registered PASSPort vendor' in out
    # ⚠ No PASSPort match is all the endpoint knows: never "not a registered contract" (a CT1
    # id registered outside Databook's PASSPort data has no match either; MCP audit 2026-12-02).
    assert ("- PON1069MMIS0002025: $5,900.0M (0.9%), 334 payments | Checkbook's id; no contract in "
            "Databook's PASSPort data carries it") in out
    assert 'not a registered' not in out
    assert '- CT1-826-20238805276: $440.0M (0.1%), 575 payments | https://databook.nyc/procurement/contract/CT1-826-20238805276' in out


def test_an_agency_is_checkbooks_spellings_merged_and_paid_is_their_exact_sum(stub):
    res = _run(mcp_server.get_spending(agency='DCWP'))
    out = _text(res)
    assert out.startswith('**Department of Consumer and Worker Protection: Checkbook payments, FY2022 to FY2026')
    assert f'Checkbook files this agency as: {DCWP[0]}; {DCWP[1]} (all counted here, once).' in out
    assert '- Paid: $338.8M in 17,562 payments; 0.1% of the $671,891.0M the City paid in the same years.' in out
    assert 'get_agency_procurement states them. Never read paid as committed.' in out
    # the per-year figures are the same exact per-string facet totals, summed over both strings
    assert '**By fiscal year:** FY2022: $67.8M; FY2023: $67.8M' in out
    # breakdowns read each spelling; categories merge across them, with shares of paid
    ag_reads = sorted(p['agency'] for path, p in stub['ds_get'] if path == '/oce/transactions/facets' and 'agency' in p)
    assert ag_reads == sorted(DCWP)
    assert '- Contracts: $203.3M (60.0%)' in out and '- Payroll: $135.5M (40.0%)' in out
    assert re.search(r'- The 2 categories above: \$304\.9M \(90\.0%\); the rest: \$33\.9M \(10\.0%\)\.', _text(
        _run(mcp_server.get_spending(agency='DCWP', limit=2))))


def test_an_agency_states_its_sub_vendors_inside_paid_never_on_top(stub):
    out = _text(_run(mcp_server.get_spending(agency='OTI')))
    # A sub-vendor payment is the PRIME's money reported on (api modules/spendgrain): part
    # of the primes' payments in paid, never a second payment on top of them.
    assert ("**Sub-vendors:** prime vendors report paying $12.0M on to sub-vendors in 40 payments. That money is "
            "part of the primes' payments counted in paid above (0.2% of paid): it is not added to paid.") in out
    assert '- SUB ONE: $8.0M (66.7% of sub-vendor payments), reported by PRIME CO | https://databook.nyc/procurement/vendor/501' in out
    assert '$5,167.4M' not in out, 'sub-vendor payments were added to paid'


def test_a_term_matching_several_agencies_asks_which_and_reads_nothing_more(stub):
    out = _text(_run(mcp_server.get_spending(agency='department of')))
    assert "'department of' matches" in out and 'Ask which is meant' in out
    assert {p for p, _ in stub['ds_get']} <= {'/oce/transactions/charts', '/oce/transactions/facets', '/oce/transactions'}
    assert not [p for path, p in stub['ds_get'] if 'agency' in p]


def test_a_spelling_inside_another_agencys_name_is_left_out_of_the_substring_breakdowns(stub):
    out = _text(_run(mcp_server.get_spending(agency=FIN)))
    # its paid figure is the exact per-string total, never the substring read ($11,886.9M)
    assert '- Paid: $11,885.9M in 72,892 payments' in out
    assert f"leave out payments filed as {FIN}: the pages' agency filter matches by substring and would also read {FIN_PAY}" in out
    assert not [p for path, p in stub['ds_get'] if p.get('agency')], 'a substring read that also reads another agency'


def test_a_vendor_states_committed_paid_and_limits_apart_with_the_share_and_remainder(stub):
    res = _run(mcp_server.get_spending(vendor='1697377'))
    out = _text(res)
    assert '- Committed: $29.1M on its registered contracts' in out
    assert ('- Paid on those contracts (Checkbook, all years, matched by contract id): $23.6M in 174 payments, '
            '81.2% of committed; $5.5M committed is not yet paid.') in out
    assert '- Master agreements: 2, registered amounts $931.1M.' in out and 'never money paid' in out
    assert ("- All Checkbook payments to the payee named exactly 'DELL MARKETING LP': $797.6M in 3,353 payments, "
            "FY2022 to FY2026") in out
    assert 'measures something other than paid-on-contracts' in out
    # never summed, never netted
    for wrong in ('$52.8M', '$960.2M', '$954.7M', '$820.9M', '$774.0M', '$826.8M'):
        assert wrong not in out, f'kinds were combined: {wrong}'
    assert not re.search(r'\bceilings?\b', out, re.I)
    # its contracts by paid: committed only (the master is a limit), shares and the rest
    assert '- CT1-858-1: Laptops | OTI | paid $18.0M (76.1%) of $20.0M committed (90.0% paid)' in out
    assert 'MMA1-857-3' not in out
    t = _arts(res)
    assert [r['contract_id'] for r in t['vendor_spending_contracts']['rows']] == ['CT1-858-1', 'CT1-040-2']
    pay = t['vendor_spending_payments']['rows']
    assert pay[0]['payee_url'].endswith('/procurement/vendor/1697377')
    assert pay[1]['contract_url'].endswith('/procurement/contract/CT1-858-1') and pay[0]['contract_url'] == ''
    lines = mcp_server._payment_lines([{'issue_date': '2022-12-27', 'amount': 8.6e6, 'payee': 'LIRO',
                                        'payee_url': '', 'agency': 'Parks', 'category': 'Capital Contracts',
                                        'expense': 'DEMOLITION', 'contract': 'CT185020221411613',
                                        'contract_url': '', 'sub': ''}])
    assert "CT185020221411613 (Checkbook's id; no contract in Databook's PASSPort data carries it)" in lines[0]
    assert 'not a registered' not in lines[0]


def test_a_vendors_sub_vendor_receipts_are_stated_apart_never_as_city_payments(stub):
    """A company paid by a prime as its sub-vendor was not paid by the City for that work
    (api modules/spendgrain): the tool states it separately and never adds it."""
    out = _text(_run(mcp_server.get_spending(vendor='1697377')))
    assert 'as their sub-vendor' not in out, 'stated a sub-vendor figure the endpoint did not serve'
    stub['payloads']['/oce/transactions'] = lambda p: _transactions_for(p, sub_paid=2_500_000.0)
    out = _text(_run(mcp_server.get_spending(vendor='1697377')))
    assert ("- Separately, prime vendors report paying 'DELL MARKETING LP' $2.5M as their sub-vendor (7 payments, "
            "FY2022 to FY2026") in out
    assert "it is not a City payment to this company and is not in the figures above." in out
    assert "All Checkbook payments to the payee named exactly 'DELL MARKETING LP': $797.6M" in out
    assert ('/oce/transactions', {'vendor_exact': 'DELL MARKETING LP', 'sub_vendor': 'Yes', 'limit': 1,
                                  'vendor_fallback': 'false'}) in stub['ds_get']


def test_a_vendors_payments_by_year_are_read_under_its_exact_name(stub):
    res = _run(mcp_server.get_spending(vendor='DELL MARKETING LP'))
    out = _text(res)
    assert '**By fiscal year** (payments to the payee name): FY2022: $150.0M; FY2023: $150.0M' in out
    years = sorted(p['fiscal_year'] for path, p in stub['ds_get']
                   if path == '/oce/transactions' and p.get('vendor_exact') and p.get('fiscal_year'))
    assert years == [2022, 2023, 2024, 2025, 2026]
    assert {p['vendor_exact'] for path, p in stub['ds_get'] if p.get('vendor_exact')} == {'DELL MARKETING LP'}


def test_a_vendor_found_by_its_exact_name_is_never_scanned_by_substring(stub):
    """#1234: each `vendor=` read is a `payee_name ILIKE '%name%'` scan of the lake
    (1.3-5s at origin, against ~0.15s for the exact name). The tool ran nine of them
    per vendor: 14s cold at origin, 105s queued behind the api's warm-up. A vendor
    whose exact name finds its payments is read by that name alone, and a fiscal year
    with nothing paid stays exact instead of rescanning by substring."""
    out = _text(_run(mcp_server.get_spending(vendor='1697377')))
    assert "- All Checkbook payments to the payee named exactly 'DELL MARKETING LP': $797.6M in 3,353 payments" in out
    tx = [p for path, p in stub['ds_get'] if path == '/oce/transactions']
    assert not [p for p in tx if p.get('vendor')], 'a substring scan ran for a vendor found by its exact name'
    assert all(p.get('vendor_fallback') == 'false' for p in tx if p.get('fiscal_year') or p.get('sub_vendor'))
    assert len(tx) == 2 + 5, 'one window read, one sub-vendor read, one read per fiscal year'


def test_a_payee_checkbook_spells_otherwise_is_read_by_substring_as_before(stub):
    """No exact match: the api falls back to the substring (`vendor_match: contains`),
    and the tool proves the name as it always did, reading every figure the same way."""
    stub['payloads']['/oce/transactions'] = lambda p: _transactions_for(p, exact_rows=False, sub_paid=2_500_000.0)
    out = _text(_run(mcp_server.get_spending(vendor='1697377')))
    assert "- All Checkbook payments to the payee named exactly 'DELL MARKETING LP': $797.6M" in out
    assert "prime vendors report paying 'DELL MARKETING LP' $2.5M as their sub-vendor" in out
    years = sorted(p['fiscal_year'] for path, p in stub['ds_get'] if p.get('vendor') and p.get('fiscal_year'))
    assert years == [2022, 2023, 2024, 2025, 2026], 'the years were read exactly after a substring window'
    assert {p.get('order') for path, p in stub['ds_get'] if p.get('sort') == 'vendor'} == {'asc', 'desc'}


def test_a_name_read_that_caught_another_payee_is_never_quoted_as_the_vendors(stub):
    stub['payloads']['/oce/transactions'] = lambda p: _transactions_for(p, other_payee='DELL MARKETING LP SUBSIDIARY',
                                                                        exact_rows=False)
    res = _run(mcp_server.get_spending(vendor='1697377'))
    out = _text(res)
    assert "payees whose names CONTAIN 'DELL MARKETING LP'" in out
    assert 'the read also caught DELL MARKETING LP SUBSIDIARY. Do not quote it as this vendor\'s.' in out
    assert 'named exactly' not in out and '**By fiscal year**' not in out
    assert 'vendor_spending_payments' not in _arts(res)


def test_a_shared_vendor_name_returns_its_suppliers_and_reads_nothing(stub):
    out = _text(_run(mcp_server.get_spending(vendor='SHARED NAME INC')))
    assert "The name 'SHARED NAME INC' belongs to 2 registered vendors" in out
    assert '- SHARED NAME INC (supplier id 1): https://databook.nyc/procurement/vendor/1' in out
    assert stub['ds_get'] == []


def test_a_cold_or_unreadable_lake_is_never_read_as_zero(stub):
    stub['payloads']['/oce/transactions'] = None
    stub['payloads']['/oce/transactions/facets'] = None
    city = _text(_run(mcp_server.get_spending()))
    agency = _text(_run(mcp_server.get_spending(agency='OTI')))
    vendor = _text(_run(mcp_server.get_spending(vendor='1697377')))
    for out in (city, agency):
        assert 'not available right now' in out and 'never read this as $0' in out and '$0' not in out.replace('as $0', '')
    assert "All Checkbook payments to the payee 'DELL MARKETING LP': not available right now; never read this as $0." in vendor
    stub['payloads']['/oce/vendor/1697377'] = {**VENDOR, 'spend': {**VENDOR['spend'], 'available': False}}
    cold = _text(_run(mcp_server.get_spending(vendor='1697377')))
    assert 'Paid on its contracts (Checkbook): not available right now' in cold and 'Its contracts by paid' not in cold


def test_a_window_names_its_years_and_the_current_year_left_out(stub):
    out = _text(_run(mcp_server.get_spending()))
    assert ('FY2022 to FY2026 (Checkbook\'s fiscal years, the Spending pages\' default window); FY2027, the current '
            'year, is not in it: ask with fiscal_year=2027') in out
    one = _text(_run(mcp_server.get_spending(fiscal_year=2027)))
    assert 'FY2027 (July 1, 2026 to June 30, 2027, the current year: payments to date)' in one
    assert ('/oce/transactions', {'fiscal_year': 2027, 'limit': 1}) in stub['ds_get']
    assert 'outside them' in _text(_run(mcp_server.get_spending(fiscal_year=2028)))
    assert 'outside them' in _text(_run(mcp_server.get_spending(fiscal_year=2009)))


CONTRACT = {
    'contract': {'contract_id': 'CT1-826-20238805276', 'ctr_id': '4844730', 'contract_title': 'Gowanus canal',
                 'agency': 'DEPARTMENT OF ENVIRONMENTAL PROTECTION', 'vendor_name': 'GOWANUS CANAL CONSTRUCTORS',
                 'award_amount': 356_207_424.0, 'current_amount': 356_207_424.0, 'value_source': None,
                 # Paid is CITY payments only (prod, 2026-10-08: $438.1M with the subs' rows added).
                 'spend_available': True, 'spent_to_date': 299_900_424.29, 'payment_count': 83,
                 'first_payment': '2023-04-28', 'last_payment': '2026-08-14'},
    'spend_timeline': {'labels': ['2023-04', '2023-06', '2023-07', '2024-06', '2026-07', '2026-08'],
                       'values': [9050.0, 100e6, 50e6, 100e6, 30e6, 19_891_374.29]},
    'spend_vendors': [
        {'payee': 'GOWANUS CANAL CONSTRUCTORS', 'sub_vendor': 'No', 'prime_vendor': 'N/A', 'spent': 299_900_424.29, 'payments': 83},
        {'payee': 'SUB ONE', 'sub_vendor': 'Yes', 'prime_vendor': 'GOWANUS CANAL CONSTRUCTORS', 'spent': 138_196_043.32, 'payments': 492}],
}
SUB_PAYEE = CONTRACT['spend_vendors'][1]


def test_a_contracts_paid_by_fiscal_year_and_who_was_paid(stub):
    stub['payloads']['/oce/contract/CT1-826-20238805276'] = CONTRACT
    res = _run(mcp_server.get_spending(contract_id='CT1-826-20238805276', fiscal_year=2024))
    out = _text(res)
    # committed and paid apart, the rest printed (the P1 contract lines, reused)
    assert '- Committed: $356.2M' in out and '- Paid to date (Checkbook): $299.9M in 83 payments' in out
    assert 'paid exceeds committed' not in out
    # July starts a fiscal year: 2023-04/06 are FY2023, 2023-07 and 2024-06 are FY2024, 2026-07/08 FY2027
    assert '**Paid by fiscal year** (by each payment\'s issue date): FY2023: $100.0M; FY2024: $150.0M; FY2027: $49.9M' in out
    assert '**Paid in FY2024 (July 1, 2023 to June 30, 2024):** $150.0M (50.0% of paid to date)' in out
    # The City paid the prime; the sub is the prime's money passed on, a part of paid, never added.
    assert '- GOWANUS CANAL CONSTRUCTORS: $299.9M (100.0%)' in out
    assert ('- SUB ONE (sub-vendor, reported paid by GOWANUS CANAL CONSTRUCTORS out of its payments): $138.2M '
            '(46.1% of paid to date) | https://databook.nyc/procurement/vendor/501') in out
    assert '- In all, the prime reports passing $138.2M (46.1% of paid to date) on to sub-vendors.' in out
    assert 'paid to the prime directly' not in out and '$438.1M' not in out
    assert [r['fy'] for r in _arts(res)['contract_spending_years']['rows']] == ['FY2023', 'FY2024', 'FY2027']


def test_a_contracts_split_is_not_stated_from_a_partial_payee_list(stub):
    # The page serves the top 25 payees: a full list may have cut sub-vendors off.
    subs = [{**SUB_PAYEE, 'payee': f'SUB {i}', 'spent': 1e6} for i in range(24)]
    part = {**CONTRACT, 'spend_vendors': CONTRACT['spend_vendors'][:1] + subs}
    stub['payloads']['/oce/contract/CT1-826-20238805276'] = part
    out = _text(_run(mcp_server.get_spending(contract_id='CT1-826-20238805276')))
    assert 'In all' not in out
    # what IS listed is stated as a floor, never as the whole
    assert ('- At least, the prime reports passing $24.0M (8.0% of paid to date) on to sub-vendors '
            '(the page lists only the largest payees).') in out


def test_a_masters_paid_is_not_tracked_never_zero(stub):
    stub['payloads']['/oce/contract/MMA1-857-3'] = {'contract': {
        'contract_id': 'MMA1-857-3', 'contract_title': 'Reseller', 'current_amount': 931e6, 'award_amount': 931e6,
        'spend_available': True, 'spent_to_date': 0.0, 'payment_count': 0}, 'spend_timeline': {}, 'spend_vendors': []}
    out = _text(_run(mcp_server.get_spending(contract_id='MMA1-857-3')))
    assert '- Registered amount: $931.0M.' in out and 'Paid: not tracked here' in out and 'Paid to date' not in out


def test_one_subject_at_a_time(stub):
    out = _text(_run(mcp_server.get_spending(agency='OTI', vendor='1697377')))
    assert out.startswith('Pass ONE of agency, vendor or contract_id') and stub['ds_get'] == []


def test_get_agency_procurement_is_the_agency_profile_under_its_own_name(stub, monkeypatch):
    seen = []

    async def profile(agency):
        seen.append(agency)
        return 'the profile'
    monkeypatch.setattr(mcp_server, '_agency_procurement', profile)
    assert _run(mcp_server.get_agency_procurement('DCAS')) == 'the profile'
    assert _run(mcp_server.get_contract_stats(agency='DCAS')) == 'the profile'
    assert seen == ['DCAS', 'DCAS']


def test_a_short_term_is_never_a_substring_match(stub):
    """'OTI' is inside "Special NarcOTIcs": a 3-letter term reaches an agency only as an
    acronym (the seed's aka, the register's), never as a substring (prod, 2026-10-08)."""
    out = _text(_run(mcp_server.get_spending(agency='OTI')))
    assert out.startswith('**Office of Technology and Innovation: Checkbook payments')
    assert 'Narcotics' not in out
