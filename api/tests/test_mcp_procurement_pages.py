"""The contract and agency tools read their PAGES' endpoints (procurement plan P1.1), so
the chat and the page agree by construction: committed, paid and registered amounts each
stated apart and labelled, never summed; where a figure came from (`value_source`); a
contract's amendment history; an agency under every spelling PASSPort files it as; a link
on every row; and the shares and remainders printed by the tool, never computed by the model.

Runs the real tools with the database and the api stubbed (the agency endpoint they
read: test_agency_procurement_endpoint.py).
Needs the `mcp` package: skipped without it, run in CI's api job with REQUIRE_MCP=1 (as test_mcp_vendor_identity.py).
"""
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
    spec = importlib.util.spec_from_file_location(f'{name}_for_proc_tests', os.path.join(API, 'modules', f'{name}.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _text(result):
    return result if isinstance(result, str) else result.content[0].text


def _arts(result):
    return [] if isinstance(result, str) else result.structuredContent['artifacts']


def _run(coro):
    return asyncio.run(coro)


# ── the contract ──────────────────────────────────────────────────────────────

CONTRACT = {
    'contract': {'contract_id': 'CT1-002-20221406243', 'ctr_id': '4557990', 'epin': '00122P0001001',
                 'contract_title': 'Shelter services', 'agency': 'DEPARTMENT OF HOMELESS SERVICES',
                 'vendor_name': 'ACME SHELTER INC', 'status': 'Registered',
                 'award_amount': 342_162_560.0, 'current_amount': 402_680_224.0, 'value_source': None,
                 'pending_amount': None, 'start_date': '07/01/2021', 'end_date': '06/30/2026',
                 'spend_available': True, 'spent_to_date': 300_000_000.0, 'payment_count': 410,
                 'first_payment': '2021-08-01', 'last_payment': '2026-05-30', 'pct_used': 87.7,
                 'term_amended': {'end_date': '06/30/2026', 'original_end_date': '06/30/2024',
                                  'direction': 'extended', 'registration_date': '05/01/2024'}},
    'solicitation': {'EPIN': '00122P0001', 'Procurement Name': 'Shelter RFP'},
    'evaluations': [{'date': '2025-09-01', 'rating': 'Good'}],
    'program': None,
    'amendments': [
        {'ctr_id': '4557990', 'is_contract_row': True, 'registration_date': '07/01/2021', 'status': 'Registered',
         'award_amount': 342_162_560.0, 'current_amount': 402_680_224.0, 'pending_amount': None, 'row_end_date': '06/30/2024'},
        {'ctr_id': '4751802', 'is_contract_row': False, 'registration_date': '03/01/2023', 'status': 'Registered',
         'award_amount': 0.0, 'current_amount': 13_151_060.0, 'pending_amount': None, 'row_end_date': None},
        {'ctr_id': '4959978', 'is_contract_row': False, 'registration_date': '05/01/2024', 'status': 'Registered',
         'award_amount': 0.0, 'current_amount': 45_443_628.0, 'pending_amount': None, 'row_end_date': '06/30/2026'},
        {'ctr_id': '5118226', 'is_contract_row': False, 'registration_date': None, 'status': 'In Progress',
         'award_amount': None, 'current_amount': None, 'pending_amount': 1_922_963.0, 'row_end_date': None},
    ],
}


@pytest.fixture
def stub(monkeypatch):
    calls = {'ds_get': [], 'payloads': {}}

    async def query(sql, *args):
        if 'array_agg(DISTINCT "PASSPort Supplier-ID")' in sql:      # _vendor_name_ids
            return [{'nm': 'acme shelter inc', 'ids': ['777']}] if 'acme shelter inc' in args[0] else []
        if 'SELECT DISTINCT agency FROM contracts' in sql:
            return [{'agency': a} for a in AGENCY_STRINGS]
        if 'SELECT DISTINCT agency AS a FROM contracts' in sql:              # _passport_agency_condition
            return [{'a': a} for a in AGENCY_STRINGS]
        return []

    async def ds_get(path, **params):
        calls['ds_get'].append((path, params))
        return calls['payloads'].get(path)

    async def query_one(sql, *args):
        return None

    monkeypatch.setattr(mcp_server, 'query', query)
    monkeypatch.setattr(mcp_server, 'query_one', query_one)
    monkeypatch.setattr(mcp_server, '_ds_get', ds_get)
    monkeypatch.setattr(mcp_server, 'vendorids', _real('vendorids'))
    monkeypatch.setattr(mcp_server, 'contractkind', _real('contractkind'))
    monkeypatch.setattr(mcp_server, 'agencyalias', FakeAlias)
    return calls


def _contract(stub, payload):
    stub['payloads']['/oce/contract/CT1-002-20221406243'] = payload
    return _run(mcp_server.get_contract_details('CT1-002-20221406243'))


def test_the_contract_reads_its_pages_endpoint_and_states_committed_and_paid_apart(stub):
    res = _contract(stub, CONTRACT)
    out = _text(res)
    assert [p for p, _ in stub['ds_get']] == ['/oce/contract/CT1-002-20221406243']
    assert '- Committed: $402.7M (the registered value: the original award as amended)' in out
    assert '- Original award: $342.2M, +17.7% vs the award' in out
    assert '- Paid to date (Checkbook): $300.0M in 410 payments, August 1, 2021 to May 30, 2026' in out
    # The tool prints the share and the remainder: the model never computes them.
    assert '- Paid is 74.5% of committed; $102.7M committed is not yet paid.' in out
    assert '$702.7M' not in out and '$744.8M' not in out, 'committed and paid (or award) were added'
    assert 'Page: https://databook.nyc/procurement/contract/CT1-002-20221406243' in out
    assert 'ACME SHELTER INC (https://databook.nyc/procurement/vendor/777)' in out
    assert 'Shelter RFP (https://databook.nyc/procurement/solicitation/00122P0001)' in out


def test_the_contract_prints_where_its_figure_came_from(stub):
    assert 'Figure from: PASSPort' in _text(_contract(stub, CONTRACT))
    cb = {**CONTRACT, 'contract': {**CONTRACT['contract'], 'value_source': 'checkbook'}}
    assert 'Figure from: Checkbook' in _text(_contract(stub, cb)) and 'value_source=checkbook' in _text(_contract(stub, cb))
    nip = {**CONTRACT, 'contract': {**CONTRACT['contract'], 'value_source': 'not_in_passport',
                                     'award_amount': None, 'current_amount': None}}
    out = _text(_contract(stub, nip))
    assert 'value_source=not_in_passport' in out and 'Committed: not recorded' in out
    assert 'Committed: $0' not in out and 'not yet paid' not in out


def test_the_amendment_history_states_each_rows_change_and_never_sums_them(stub):
    res = _contract(stub, CONTRACT)
    out = _text(res)
    assert '**Amendment history:** 3 amendment(s) on record' in out
    assert '- CTR 4557990 (the contract), registered July 1, 2021, Registered: award $342.2M, running total $402.7M' in out
    assert '- CTR 4751802, registered March 1, 2023, Registered: changes the value by +$13.2M' in out
    assert 'states end June 30, 2026' in out
    assert '- CTR 5118226, In Progress: awaiting registration, carries $1.9M (not counted)' in out
    assert 'Extended by an amendment registered May 1, 2024; originally ended June 30, 2024.' in out
    # the running total already includes the registered amendments: $402.7M + $58.6M would double them
    assert '$461.3M' not in out and '$463.2M' not in out
    table = _arts(res)[0]
    assert table['id'] == 'contract_amendments' and len(table['rows']) == 4
    assert all(r['contract_url'].endswith('/procurement/contract/CT1-002-20221406243') for r in table['rows'])


def test_a_masters_figure_is_an_authorized_limit_and_its_paid_is_untracked_never_zero(stub):
    m = {**CONTRACT, 'amendments': [],
         'contract': {**CONTRACT['contract'], 'contract_id': 'MMA1-017-20228805604', 'award_amount': 5e7,
                      'current_amount': 5e7, 'spent_to_date': 0.0, 'payment_count': 0}}
    stub['payloads']['/oce/contract/MMA1-017-20228805604'] = m
    out = _text(_run(mcp_server.get_contract_details('MMA1-017-20228805604')))
    assert '- Registered amount: $50.0M.' in out and 'not money committed, and not money paid' in out
    assert 'Paid: not tracked here' in out and 'Committed:' not in out
    assert 'Paid to date' not in out and not re.search(r'\bceilings?\b', out, re.I)


def test_a_cold_payments_map_is_never_read_as_zero_paid(stub):
    cold = {**CONTRACT, 'contract': {**CONTRACT['contract'], 'spend_available': False, 'spent_to_date': None}}
    out = _text(_contract(stub, cold))
    assert 'Paid (Checkbook): not available right now' in out and 'never read this as $0' in out
    assert 'Paid to date' not in out and 'not yet paid' not in out


def test_an_unknown_contract_says_so(stub):
    out = _text(_run(mcp_server.get_contract_details('CT1-NOPE')))
    assert "No contract 'CT1-NOPE'" in out


# ── the agency ────────────────────────────────────────────────────────────────

# PASSPort's strings: DCAS is two; OTI is filed under its old name; two "HEALTH" agencies.
AGENCY_STRINGS = ['DCASDIVISION OF MUNICIPAL SUPPLY SERVICE', 'DEPARTMENT OF CITYWIDE ADMINISTRATIVE SERVICES',
                  'DEPARTMENT OF INFORMATION TECHNOLOGY AND TELECOMMUNICATIONS',
                  'DEPARTMENT OF HEALTH AND MENTAL HYGIENE', 'HEALTH AND HOSPITALS CORPORATION']
ORGS = {'DCASDIVISION OF MUNICIPAL SUPPLY SERVICE': 170010856,
        'DEPARTMENT OF CITYWIDE ADMINISTRATIVE SERVICES': 170010856,
        'DEPARTMENT OF INFORMATION TECHNOLOGY AND TELECOMMUNICATIONS': 170010858,
        'DEPARTMENT OF HEALTH AND MENTAL HYGIENE': 170010001}
ORG_NAMES = {170010856: 'Department of Citywide Administrative Services',
             170010858: 'Office of Technology and Innovation',
             170010001: 'Department of Health and Mental Hygiene'}


class FakeAlias:
    key = staticmethod(lambda n: ' '.join((n or '').split()).upper())

    @staticmethod
    def agency_strings_for_term(term, logger=None):
        t = (term or '').upper()
        return {'DCAS': AGENCY_STRINGS[:2], 'OTI': [AGENCY_STRINGS[2]],
                'OFFICE OF TECHNOLOGY AND INNOVATION': [AGENCY_STRINGS[2]]}.get(t, [])

    @staticmethod
    async def org_ids_for_term(pg, term, logger=None):
        return []

    @staticmethod
    async def resolve_many(pg, names, logger=None):
        return {n.strip(): ORGS[n.strip()] for n in names if n.strip() in ORGS}

    @staticmethod
    async def org_names(pg, ids, logger=None):
        return {i: ORG_NAMES[i] for i in ids if i in ORG_NAMES}

    @staticmethod
    async def group_by_org(pg, rows, name_key, sum_keys, logger=None, **kw):
        return [dict(r) for r in rows]


AGENCY = {
    'agency': {'name': 'DCASDIVISION OF MUNICIPAL SUPPLY SERVICE', 'org_id': 170010856,
               'org_name': 'Department of Citywide Administrative Services',
               'spellings': AGENCY_STRINGS[:2]},
    'stats': {'contracts': 1960, 'total_value': 1_324_344_970.0, 'committed': 1_324_344_970.0, 'committed_count': 1094,
              'ceiling': 5_960_572_131.0, 'ceiling_count': 866, 'in_approval': 2_026_121_880.0,
              'in_approval_count': 57, 'solicitations': 1316, 'vendors': 896},
    'vendors': [{'name': f'VENDOR {i}', 'contract_count': 2, 'total_value': 100_000_000.0 - i * 1_000_000,
                 'ceiling': 0.0, 'ceiling_count': 0, 'vendor_id': str(1000 + i) if i else None} for i in range(12)]
               + [{'name': 'SHI INTERNATIONAL CORP', 'contract_count': 3, 'total_value': 0.0,
                   'ceiling': 900_000_000.0, 'ceiling_count': 3, 'vendor_id': '42'}],
    'contracts': [{'contract_id': 'CT1-856-1', 'ctr_id': '1', 'contract_title': 'Electrical work', 'vendor': 'VENDOR 0',
                   'end_date': '06/30/2027', 'value': 224_112_592.0, 'amount_kind': 'committed'},
                  {'contract_id': 'MMA1-856-2', 'ctr_id': '2', 'contract_title': 'IT reseller', 'vendor': 'SHI',
                   'end_date': '06/30/2028', 'value': 900_000_000.0, 'amount_kind': 'ceiling'},
                  {'contract_id': None, 'ctr_id': '3', 'contract_title': 'Pending', 'vendor': 'X',
                   'end_date': '', 'value': 2e9, 'amount_kind': 'in_approval'}],
    'yearly_spending': [{'year': 2025, 'total_value': 258_407_428.0, 'contract_count': 219}],
}


def test_the_agency_reads_its_pages_endpoint_under_every_spelling(stub):
    stub['payloads']['/oce/agency/procurement'] = AGENCY
    res = _run(mcp_server.get_contract_stats(agency='DCAS'))
    out = _text(res)
    assert stub['ds_get'] == [('/oce/agency/procurement', {'name': 'DCASDIVISION OF MUNICIPAL SUPPLY SERVICE'})]
    assert 'PASSPort files this agency as: DCASDIVISION OF MUNICIPAL SUPPLY SERVICE; DEPARTMENT OF CITYWIDE' in out
    assert 'Profile: https://databook.nyc/o/170010856-department-of-citywide-administrative-services/procurement-highlights' in out


def test_the_agency_states_committed_limits_and_in_approval_apart_and_never_adds_them(stub):
    stub['payloads']['/oce/agency/procurement'] = AGENCY
    out = _text(_run(mcp_server.get_contract_stats(agency='DCAS')))
    assert '- Committed: $1,324.3M across 1,094 registered contracts' in out
    assert '- Master agreements: 866, registered amounts $5,960.6M.' in out and 'never add it' in out
    assert '- In approval (no contract id yet): 57, carrying $2,026.1M. Not committed' in out
    assert 'never read committed as paid' in out
    for added in ('$7,284.9M', '$3,350.5M', '$9,311.0M', '$7,986.7M'):
        assert added not in out, f'kinds were added: {added}'
    # the largest-contracts list is committed money only
    largest = out[out.index('**Largest committed contracts:**'):]
    assert 'CT1-856-1' in largest and 'MMA1-856-2' not in largest and 'Pending' not in largest
    assert not re.search(r'\bceilings?\b', out, re.I)


def test_the_agency_prints_each_vendors_share_and_the_remainder(stub):
    stub['payloads']['/oce/agency/procurement'] = AGENCY
    res = _run(mcp_server.get_contract_stats(agency='DCAS'))
    out = _text(res)
    assert '- VENDOR 1: $99.0M committed (7.5%), 2 contracts | https://databook.nyc/procurement/vendor/1001' in out
    assert 'VENDOR 0: $100.0M committed (7.6%), 2 contracts | (no unique supplier id' in out
    # top 10 = 100+99+...+91 = $955.0M; the other 3 vendors hold the rest of $1,324.3M
    assert '- The top 10 hold $955.0M (72.1%); the other 3 vendors hold $369.3M (27.9%).' in out
    vt, ct = _arts(res)
    assert vt['id'] == 'agency_vendors' and vt['total_rows'] == 13
    shi = next(r for r in vt['rows'] if r['name'] == 'SHI INTERNATIONAL CORP')
    assert shi['vendor_url'].endswith('/procurement/vendor/42') and shi['limit'] == 900_000_000.0
    assert shi['committed'] == 0.0, 'a vendor\'s limits stay out of its committed column'
    assert ct['id'] == 'agency_contracts' and [r['contract_id'] for r in ct['rows']] == ['CT1-856-1']
    assert ct['rows'][0]['contract_url'] == 'https://databook.nyc/procurement/contract/CT1-856-1'


def test_the_registered_count_says_it_includes_the_masters_and_counts_read_right(stub):
    """Prod, 2026-10-08: OTI read "$2,979.8M across 955 registered contracts" then
    "Registered contracts: 1,111" (the 156 masters included) and "1 contracts"."""
    stub['payloads']['/oce/agency/procurement'] = AGENCY
    out = _text(_run(mcp_server.get_contract_stats(agency='DCAS')))
    assert '- Registered, in all: 1,960 contracts (1,094 committing money + 866 master agreements) |' in out
    assert 'Registered contracts:' not in out
    one = {**AGENCY, 'vendors': [{**AGENCY['vendors'][1], 'contract_count': 1},
                                 {**AGENCY['vendors'][-1], 'ceiling_count': 1}]}
    stub['payloads']['/oce/agency/procurement'] = one
    out = _text(_run(mcp_server.get_contract_stats(agency='DCAS')))
    assert '(7.5%), 1 contract |' in out and '1 contracts' not in out
    assert 'registered amount on 1 master agreement, not added' in out and 'agreement(s)' not in out
    # counts that do not add up are stated, never reconciled by invention
    odd = {**AGENCY, 'stats': {**AGENCY['stats'], 'contracts': 2000}}
    stub['payloads']['/oce/agency/procurement'] = odd
    out = _text(_run(mcp_server.get_contract_stats(agency='DCAS')))
    assert '- Registered, in all: 2,000 contracts | Vendors' in out


def test_a_term_matching_several_agencies_asks_which(stub):
    out = _text(_run(mcp_server.get_contract_stats(agency='health')))
    assert "'health' matches 2 agencies" in out and stub['ds_get'] == []
    assert ('Department of Health and Mental Hygiene (published as: DEPARTMENT OF HEALTH AND MENTAL HYGIENE): '
            'https://databook.nyc/o/170010001-department-of-health-and-mental-hygiene/procurement-highlights') in out
    assert 'HEALTH AND HOSPITALS CORPORATION: https://databook.nyc/procurement/agency/HEALTH%20AND' in out


def test_an_agencys_current_name_reaches_the_string_its_contracts_are_filed_under(stub):
    stub['payloads']['/oce/agency/procurement'] = {**AGENCY, 'agency': {
        'name': AGENCY_STRINGS[2], 'org_id': 170010858, 'org_name': 'Office of Technology and Innovation',
        'spellings': [AGENCY_STRINGS[2]]}}
    out = _text(_run(mcp_server.get_contract_stats(agency='Office of Technology and Innovation')))
    assert stub['ds_get'] == [('/oce/agency/procurement', {'name': AGENCY_STRINGS[2]})]
    assert out.startswith('**Office of Technology and Innovation: procurement**')


def test_a_fiscal_year_or_the_whole_city_stays_on_the_contract_grain_sql(stub):
    _run(mcp_server.get_contract_stats(agency='DCAS', fiscal_year=2025))
    _run(mcp_server.get_contract_stats())
    assert stub['ds_get'] == []


def test_an_acronym_the_seed_does_not_list_reaches_its_agency_with_a_fiscal_year_too(stub, monkeypatch):
    # The seed lists only strings that did not resolve, so "DSNY" (filed under its own
    # name) read 0 contracts for a year while the agency's name read 132 (2026-10-11).
    async def org_ids_for_term(pg, term, logger=None):
        return ['170010001'] if term.upper() == 'DOHMH' else []
    seen = []

    async def query_one(sql, *args):
        seen.append(args)
        return None
    monkeypatch.setattr(FakeAlias, 'org_ids_for_term', staticmethod(org_ids_for_term))
    monkeypatch.setattr(mcp_server, 'query_one', query_one)
    _run(mcp_server.get_contract_stats(agency='DOHMH', fiscal_year=2026))
    assert seen and ['DEPARTMENT OF HEALTH AND MENTAL HYGIENE'] in seen[0]
    # ONE agency's spellings, never a substring OR-ed in: with a year, "Health" summed
    # DOHMH, H+H and others under one title (review 2026-11-14 M12).
    assert '%DOHMH%' not in seen[0]


def test_a_term_naming_no_org_keeps_the_plain_ilike(stub):
    cond, prm, nxt = _run(mcp_server._passport_agency_condition('Sanitation', 1, column='c.agency'))
    assert (cond, prm, nxt) == ('c.agency ILIKE $1', ['%Sanitation%'], 2)


def test_a_short_term_matches_a_word_never_a_substring(stub):
    # "%DEP%" is inside every "DEPARTMENT": 56,851 of 62,932 contract rows (2026-10-11).
    cond, prm, _ = _run(mcp_server._passport_agency_condition('DEP', 1, column='c.agency'))
    assert cond == 'c.agency ~* $1' and prm == [r'\mDEP\M']
    import re
    pat = re.compile(r'\bDEP\b', re.I)
    assert not pat.search('DEPARTMENT OF ENVIRONMENTAL PROTECTION')
