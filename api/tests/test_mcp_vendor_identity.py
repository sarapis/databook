"""The vendor tools resolve to a SUPPLIER ID, never a bare name (procurement plan P1.2),
and the vendor profile reads its page's own endpoint (P1.1), so the chat and the page
agree by construction. A vendor NAME is not an identifier: 48 names belong to more than
one PASSPort supplier, and `contracts` carries only the name (CLAUDE.md).

Runs the real tools with the database and the api stubbed. Needs the `mcp` package:
skipped without it, run in CI's api job with REQUIRE_MCP=1 (as test_mcp_serve.py).
"""
import asyncio
import importlib.util
import os
import sys

import pytest

if os.environ.get('REQUIRE_MCP') != '1':
    pytest.importorskip('mcp')

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, API)
import mcp_server  # noqa: E402

# Two suppliers share one name; a third is alone under its own.
VENDORS = [('1871820', 'ABSORB SOFTWARE INC'), ('2073456', 'Absorb Software Inc '),
           ('555', 'ACME CLEANING LLC')]


def _real(name):
    # conftest replaces the `modules` package with a MagicMock: load the real one by path.
    spec = importlib.util.spec_from_file_location(f'{name}_for_vendor_tests', os.path.join(API, 'modules', f'{name}.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _key(n):
    return (n or '').strip().lower()


@pytest.fixture
def stub(monkeypatch):
    calls = {'ds_get': [], 'sql': []}

    async def query(sql, *args):
        calls['sql'].append(sql)
        if 'array_agg(DISTINCT "PASSPort Supplier-ID")' in sql:
            keys = set(args[0])
            out = {}
            for i, n in VENDORS:
                if _key(n) in keys:
                    out.setdefault(_key(n), []).append(i)
            return [{'nm': k, 'ids': v} for k, v in out.items()]
        if 'OR lower(trim("Vendor Name")) = lower(trim($1))' in sql:
            t = args[0]
            return [{'id': i, 'name': n} for i, n in VENDORS if i == t or _key(n) == _key(t)]
        if '"Vendor Name" ILIKE $1 ORDER BY "Vendor Name" LIMIT 10' in sql:
            t = args[0].strip('%').lower()
            return [{'id': i, 'name': n} for i, n in VENDORS if t in n.lower()]
        if 'GROUP BY vendor_name' in sql:     # search_contracts: the names the filter matched
            return [{'vendor_name': 'ABSORB SOFTWARE INC', 'n': 3}, {'vendor_name': 'ACME CLEANING LLC', 'n': 2}]
        if 'FROM vendors' in sql and 'ILIKE $1' in sql:   # search_vendors
            t = args[0].strip('%').lower()
            return [{'passport_supplier_id': i, 'name': n, 'certification_type': None, 'ethnicity': None,
                     'business_category': 'Services'} for i, n in VENDORS if t in n.lower()]
        return []

    async def ds_get(path, **params):
        calls['ds_get'].append(path)
        return calls.get('payload')

    monkeypatch.setattr(mcp_server, 'query', query)
    monkeypatch.setattr(mcp_server, '_ds_get', ds_get)
    monkeypatch.setattr(mcp_server, 'vendorids', _real('vendorids'))
    return calls


def _text(result):
    return result if isinstance(result, str) else result.content[0].text


def _run(coro):
    return _text(asyncio.run(coro))


PAYLOAD = {
    'vendor': {'name': 'ACME CLEANING LLC', 'passport_supplier_id': '555', 'business_category': 'Services'},
    'spend': {'available': True, 'awarded': 10_000_000.0, 'paid': 4_000_000.0, 'payments': 12, 'pct_used': 40.0,
              'ceiling': 50_000_000.0, 'ceiling_count': 1, 'in_approval': 3_000_000.0, 'in_approval_count': 1},
    'contracts': [
        {'contract_id': 'CT1-001', 'contract_title': 'Cleaning', 'agency': 'DSNY', 'end_date': '06/30/2027',
         'value': 10_000_000.0, 'amount_kind': 'committed', 'spend_available': True, 'spent_to_date': 4_000_000.0},
        {'contract_id': 'MMA1-002', 'contract_title': 'Citywide cleaning', 'agency': 'DCAS', 'end_date': '06/30/2028',
         'value': 50_000_000.0, 'amount_kind': 'ceiling', 'spend_available': True, 'spent_to_date': 0.0},
        {'contract_id': None, 'epin': '00125P0001', 'contract_title': 'Pending', 'agency': 'HRA',
         'end_date': '', 'value': 3_000_000.0, 'amount_kind': 'in_approval', 'spend_available': True},
    ],
}


def test_a_name_two_suppliers_share_returns_both_and_never_a_profile(stub):
    out = _run(mcp_server.get_vendor_profile('absorb software inc'))
    assert '1871820' in out and '2073456' in out and 'cannot be told apart' in out
    assert stub['ds_get'] == [], 'a shared name must never be resolved to one of its suppliers'


def test_a_partial_name_returns_the_candidates_to_choose_from(stub):
    out = _run(mcp_server.get_vendor_profile('a'))
    assert 'matches 3 registered vendors' in out and stub['ds_get'] == []


def test_the_profile_reads_its_pages_endpoint_and_states_each_kind_apart(stub):
    stub['payload'] = PAYLOAD
    out = _run(mcp_server.get_vendor_profile('ACME CLEANING LLC'))   # a unique name resolves to its id
    assert stub['ds_get'][0] == '/oce/vendor/555' and stub['ds_get'][1:] == ['/oce/licenses/master-orders']
    assert 'Committed: $10.0M across 1 registered contracts' in out
    assert ('Paid (Checkbook, to date), ON ITS REGISTERED CONTRACTS (matched by contract id): '
            '$4.0M in 12 payments, 40.0% of committed') in out
    # B13 (2026-10-12): the payee's whole Checkbook total is a second answer this page lacks
    assert 'get_spending(vendor="555") states it' in out and 'give both, each labelled; never add them' in out
    assert 'registered amounts $50.0M' in out and 'never add it' in out
    assert 'In approval (no contract id yet): 1, carrying $3.0M' in out
    assert '$60.0M' not in out and '$63.0M' not in out and '$13.0M' not in out, 'kinds were added together'
    assert 'https://databook.nyc/procurement/vendor/555' in out
    assert 'https://databook.nyc/procurement/contract/CT1-001' in out
    # A master's orders are filed under other ids: its own row is untracked, never "$0".
    master = next(l for l in out.splitlines() if l.startswith('- MMA1-002'))
    assert 'paid not tracked here' in master and '$0' not in master


def test_a_cold_payments_map_is_never_read_as_zero(stub):
    stub['payload'] = {**PAYLOAD, 'spend': {**PAYLOAD['spend'], 'available': False, 'paid': 0.0}}
    out = _run(mcp_server.get_vendor_profile('555'))
    assert 'never read this as $0' in out and 'Paid (Checkbook, to date)' not in out


def test_a_profile_under_a_shared_name_warns(stub):
    stub['payload'] = {**PAYLOAD, 'vendor': {'name': 'ABSORB SOFTWARE INC', 'passport_supplier_id': '1871820'}}
    out = _run(mcp_server.get_vendor_profile('1871820'))
    assert 'belongs to 2 registered vendors' in out


def test_the_contract_search_names_every_vendor_its_filter_matched(stub):
    out = _run(mcp_server.search_contracts(vendor='a'))
    assert "matched 2 vendor name(s)" in out and 'never add their figures' in out
    assert 'ABSORB SOFTWARE INC: 3 contracts' in out and 'name shared by 2 registered vendors' in out
    assert 'ACME CLEANING LLC: 2 contracts | https://databook.nyc/procurement/vendor/555' in out


def test_search_vendors_links_each_supplier_and_marks_a_shared_name(stub):
    out = _run(mcp_server.search_vendors('absorb'))
    assert out.count('shared by 2 registered vendors') == 2
    assert 'https://databook.nyc/procurement/vendor/1871820' in out
