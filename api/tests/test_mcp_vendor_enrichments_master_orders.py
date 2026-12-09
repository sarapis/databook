"""Vendor enrichments and master-agreement orders in the MCP tools (procurement plan
P2.3 and P2.4). Runs the real tools with the database and the api stubbed, as
test_mcp_vendor_identity.py does, and the real /oce/licenses/master-orders endpoint
over a stubbed payload and order map.

P2.3: get_vendor_profile prints the four sources the vendor page shows beside PASSPort
(SBS certification, MOCS evaluations, LL34, NY DOS), from the page's own payload, each
with where it came from, as of when, and how it was matched. A Doing Business role code
MOCS publishes no definition for prints raw. A missing record is "no match", never a
finding that the firm is uncertified or unregistered.

P2.4: what was paid through the orders placed under a master agreement (Checkbook's
`parent_contract_id`), per master and per vendor, with the Products page's own verdict.
An untracked master says "not tracked here", never $0; paid is never summed with the
registered amount, and the word "ceiling" never reaches a reader.

Needs the `mcp` package: skipped without it, run in CI's api job with REQUIRE_MCP=1.
"""
import asyncio
import importlib.util
import os
import re
import sys
import time

import pytest

if os.environ.get('REQUIRE_MCP') != '1':
    pytest.importorskip('mcp')

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, API)
import mcp_server  # noqa: E402

VENDORS = [('1624931', 'DERIVE TECHNOLOGIES LLC'), ('1871820', 'ABSORB SOFTWARE INC'),
           ('2073456', 'Absorb Software Inc ')]


def _real(name):
    spec = importlib.util.spec_from_file_location(f'{name}_for_enrich_tests', os.path.join(API, 'modules', f'{name}.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _key(n):
    return (n or '').strip().lower()


@pytest.fixture
def stub(monkeypatch):
    calls = {'ds_get': [], 'vendor': None, 'mo': {}, 'masters': {'rows': []}}

    async def query(sql, *args):
        if 'array_agg(DISTINCT "PASSPort Supplier-ID")' in sql:
            keys, out = set(args[0]), {}
            for i, n in VENDORS:
                if _key(n) in keys:
                    out.setdefault(_key(n), []).append(i)
            return [{'nm': k, 'ids': v} for k, v in out.items()]
        if 'OR lower(trim("Vendor Name")) = lower(trim($1))' in sql:
            t = args[0]
            return [{'id': i, 'name': n} for i, n in VENDORS if i == t or _key(n) == _key(t)]
        return []

    async def ds_get(path, **params):
        calls['ds_get'].append((path, params))
        if path.startswith('/oce/vendor/'):
            return calls['vendor']
        if path == '/provenance/sources':
            return {'available': True, 'sources': {'sbscertifiedbiz': {'fetched_at': '2026-10-03 13:09:44+00:00'}}}
        if path == '/oce/licenses/master-orders':
            return calls['mo'].get(params.get('master') or params.get('vendor_id'))
        if path == '/oce/digital-reform/masters':
            return calls['masters']
        return None

    monkeypatch.setattr(mcp_server, 'query', query)
    monkeypatch.setattr(mcp_server, '_ds_get', ds_get)
    monkeypatch.setattr(mcp_server, 'vendorids', _real('vendorids'))
    return calls


def _run(coro):
    r = asyncio.run(coro)
    return r if isinstance(r, str) else r.content[0].text


def _tables(coro):
    r = asyncio.run(coro)
    return {} if isinstance(r, str) else {a['id']: a for a in r.structuredContent['artifacts']}


# Shapes as prod's /oce/vendor/1624931 served them on 2026-10-08 (trimmed).
ENRICHED = {
    'vendor': {'name': 'DERIVE TECHNOLOGIES LLC', 'passport_supplier_id': '1624931', 'certification_type': 'MBE - Asian'},
    'spend': {'available': True, 'awarded': 20_000_000.0, 'paid': 5_000_000.0, 'payments': 40, 'pct_used': 25.0,
              'ceiling': 0.0, 'ceiling_count': 0, 'in_approval': 0.0, 'in_approval_count': 0},
    'contracts': [{'contract_id': 'CT1-015-20240001381', 'contract_title': 'Managed print', 'agency': 'COMPTROLLER',
                   'end_date': '06/24/2027', 'value': 20_000_000.0, 'amount_kind': 'committed',
                   'spend_available': True, 'spent_to_date': 5_000_000.0}],
    'sbs': {'certification': 'MBE', 'certification_renewal': '5/31/2027', 'naics_title': 'Computer Facilities Management Services',
            'naics_code': '541513', 'established': '02/01/2001', 'description': 'A technology infrastructure consultancy.'},
    'passport': {'as_of': '2026-02-03', 'evaluations': {
        'total': 19, 'ratings': [{'rating': 'Excellent', 'count': 3}, {'rating': 'Good', 'count': 12},
                                 {'rating': 'Satisfactory', 'count': 4}],
        'adverse': 0, 'agencies': 4, 'latest': '2024-10-30', 'showing': 19,
        'recent': [{'agency': 'OFFICE OF THE COMPTROLLER', 'contract_id': 'CT1-015-20240001381', 'purpose': 'Printers',
                    'date': '2024-10-30', 'period_start': '2023-06-26', 'period_end': '2024-06-24', 'rating': 'Satisfactory'}]}},
    'doing_business': {'organization_name': 'DERIVE TECHNOLOGIES  LLC', 'match': 'exact', 'as_of': '2026-10-07',
                       'entity': {'ownership_structure': 'Limited Liability Company', 'doing_business_since': '2008-02-02'},
                       'people': [{'name': 'KIRIT DESAI', 'role': 'Chief Executive Officer', 'role_code': 'CEO',
                                   'group': 'Principal officer', 'since': '2008-02-12', 'until': ''},
                                  {'name': 'DARIUS STAFFORD', 'role': '', 'role_code': 'MCT',
                                   'group': 'Senior manager', 'since': '2018-02-13', 'until': ''}],
                       'organizations': [{'name': 'GOLDMAN SACHS', 'role': '', 'role_code': 'EWN', 'group': 'Owner',
                                          'since': '', 'until': ''}],
                       'total': 3, 'showing': 3, 'lobbyists': 1},
    'dos': {'dos_id': '2761328', 'entity_name': 'DERIVE TECHNOLOGIES LLC', 'entity_type': 'Foreign Limited Liability Company',
            'jurisdiction': 'Delaware', 'county': 'New York', 'registered': '2002-05-01', 'age_years': 24,
            'as_of': '2026-10-01', 'lookup_url': 'https://apps.dos.ny.gov/publicInquiry/'},
}


def test_each_enrichment_says_where_it_came_from_and_as_of_when(stub):
    stub['vendor'] = ENRICHED
    out = _run(mcp_server.get_vendor_profile('1624931'))
    assert stub['ds_get'][0][0] == '/oce/vendor/1624931', 'the page payload is read by supplier id'
    assert ("NYC certification (Small Business Services' certified-business list): certified MBE, renews May 31, 2027, "
            "industry Computer Facilities Management Services (NAICS 541513), established February 1, 2001. "
            "Copy of the NYC Open Data file, fetched October 3, 2026; matched on the vendor's name") in out
    assert ("Performance evaluations (MOCS, published in PASSPort's evaluation export as of February 3, 2026): "
            "19 evaluations by 4 agencies, latest October 30, 2024: Excellent 3 (15.8%), Good 12 (63.2%), "
            "Satisfactory 4 (21.1%). Adverse (Poor or Unsatisfactory): 0.") in out
    assert 'https://databook.nyc/procurement/contract/CT1-015-20240001381' in out
    assert ("Doing Business (Local Law 34; MOCS Doing Business Database, as of October 7, 2026): filed as "
            "DERIVE TECHNOLOGIES  LLC (exact name match to this supplier id)") in out and '1 registered lobbyist' in out
    assert ("Legal entity (NY Department of State registry): DERIVE TECHNOLOGIES LLC, Foreign Limited Liability Company, "
            "jurisdiction Delaware, registered May 1, 2002 (24 years ago), county New York, DOS ID 2761328. "
            "Matched on October 1, 2026") in out and 'ACTIVE entities in the five NYC counties' in out
    ev = _tables(mcp_server.get_vendor_profile('1624931'))['vendor_evaluations']
    assert ev['rows'][0]['contract_url'].endswith('/CT1-015-20240001381') and ev['total_rows'] == 19
    assert '2026-02-03' in ev['note']


def test_a_doing_business_role_without_a_public_definition_prints_its_raw_code(stub):
    stub['vendor'] = ENRICHED
    out = _run(mcp_server.get_vendor_profile('1624931'))
    assert '- KIRIT DESAI: Chief Executive Officer since February 12, 2008' in out
    assert '- DARIUS STAFFORD: Senior manager (code MCT: no public definition) since February 13, 2018' in out
    # An EWN row is an ORGANIZATION that owns 10% or more, never listed as a person.
    assert '- GOLDMAN SACHS' not in out and 'companies, not people): GOLDMAN SACHS (Owner (code EWN' in out


def test_an_absent_enrichment_is_no_match_never_a_negative_finding(stub):
    stub['vendor'] = {**ENRICHED, 'sbs': None, 'dos': None, 'doing_business': None, 'passport': None}
    out = _run(mcp_server.get_vendor_profile('1624931'))
    assert 'no certified-business record matched' in out and 'not proof it is uncertified' in out
    assert 'not evidence that it is unregistered' in out
    assert 'Doing Business (Local Law 34): no filing linked to this supplier id' in out
    assert 'Performance evaluations (MOCS via PASSPort, as of date not recorded): none matched' in out
    assert all(p != '/provenance/sources' for p, _ in stub['ds_get']), 'no SBS record, no SBS date to fetch'


def test_a_name_matched_enrichment_warns_when_the_name_is_shared(stub):
    stub['vendor'] = {**ENRICHED, 'vendor': {'name': 'ABSORB SOFTWARE INC', 'passport_supplier_id': '1871820'}}
    out = _run(mcp_server.get_vendor_profile('1871820'))
    # SBS and the PASSPort sub-tables join on the NAME, which two suppliers hold.
    assert out.count('Matched by name, which 2 registered vendors share') == 2


# ── P2.4 ───────────────────────────────────────────────────────────────────────
ELA = {'contract_id': 'MA1-858-20211200826', 'normalized_contract_id': 'MA185820211200826',
       'title': 'Citywide Microsoft ELA', 'vendor_name': 'DERIVE TECHNOLOGIES LLC', 'vendor_id': '1624931',
       'agency': 'OFFICE OF TECHNOLOGY AND INNOVATION', 'start_date': '07/01/2021', 'end_date': '06/30/2026',
       'authorized_limit': 357_300_000.0, 'limit_source': 'checkbook', 'source': 'passport', 'slug': 'microsoft',
       'status': 'measured', 'paid_orders': 368_000_000.0, 'paid_own': 0.0, 'cb_spent': 371_900_000.0,
       'orders_total': 3,
       'orders': [{'order_id': 'DO185820262006811', 'agency': 'Police Department', 'paid': 327_500_000.0},
                  {'order_id': 'DO185820262000001', 'agency': 'Department of Education', 'paid': 30_500_000.0},
                  {'order_id': 'DO185820262000002', 'agency': 'Police Department', 'paid': 10_000_000.0}],
       'by_agency': [{'agency': 'Police Department', 'orders': 2, 'paid': 337_500_000.0},
                     {'agency': 'Department of Education', 'orders': 1, 'paid': 30_500_000.0}]}


def _no_disclaimers(text):
    """The text without the tools' own "never $0" / "(not $0)" warnings: what is left
    must not state $0 as a figure."""
    return re.sub(r'(never|not) \$0', '', text)


def _mo(*masters, loaded=True):
    paid = sum(m['paid_orders'] for m in masters) if loaded else None
    return {'available': True, 'paid_loaded': loaded, 'map_available': True, 'tracked': bool(masters),
            'masters': list(masters), 'summary': {'paid_via_masters': paid,
                                                  'master_orders': sum(m['orders_total'] for m in masters)}}


def test_a_traced_master_states_paid_through_orders_apart_from_its_authorized_limit(stub):
    stub['mo']['MA1-858-20211200826'] = _mo(ELA)
    out = _run(mcp_server.get_master_agreements(master='MA1-858-20211200826'))
    assert "- Registered amount: $357.3M (Checkbook's figure: PASSPort lists $0)." in out
    assert ("- Paid through its orders: $368.0M paid through 3 traced orders (99.0% of Checkbook's own "
            "spent-to-date $371.9M).") in out
    assert '- Police Department: $337.5M on 2 orders (91.7% of paid through orders)' in out
    assert '(all 3 orders, by the ordering agency' in out
    assert 'Share of the registered amount paid through orders: 103.0% (more was paid than the registered amount' in out
    assert '$725.3M' not in out, 'the registered amount was added to paid'
    assert not re.search(r'\bceilings?\b', out, re.I)
    t = _tables(mcp_server.get_master_agreements(master='MA1-858-20211200826'))['master_orders']
    assert t['total_rows'] == 3 and all(r['master_url'].endswith('/MA1-858-20211200826') for r in t['rows'])


def test_a_partly_traced_master_states_the_gap_and_never_claims_the_whole(stub):
    stub['mo']['MMA1-857-2019'] = _mo({**ELA, 'contract_id': 'MMA1-857-2019', 'normalized_contract_id': 'MMA18572019',
                                       'status': 'partial', 'paid_orders': 400_000.0, 'cb_spent': 15_900_000.0,
                                       'orders_total': 1, 'orders': ELA['orders'][:1]})
    out = _run(mcp_server.get_master_agreements(master='MMA1-857-2019'))
    assert ("$400,000 paid through 1 traced order, 2.5% of Checkbook's own spent-to-date $15.9M: $15.5M not yet "
            "traced, so this is less than was paid") in out
    assert '(a floor: some orders are not traced yet)' in out


def test_an_untracked_master_is_not_tracked_here_never_zero(stub):
    stub['mo']['MA1-040-1'] = _mo()
    stub['masters'] = {'rows': [{'contract_id': 'MA1-040-1', 'title': 'Laptops', 'vendor_name': 'DELL',
                                 'agency': 'DOE', 'end_date': '06/30/2027', 'ceiling': 90_000_000.0}]}
    out = _run(mcp_server.get_master_agreements(master='MA1-040-1'))
    assert 'Orders under this agreement: not tracked here' in out and 'registered amount $90.0M' in out
    assert '$0' not in _no_disclaimers(out)
    # payments still loading is "loading", not $0, for a traced master too
    stub['mo']['MA1-858-20211200826'] = _mo({**ELA, 'limit_source': 'passport'}, loaded=False)
    out = _run(mcp_server.get_master_agreements(master='MA1-858-20211200826'))
    assert 'payments still loading (not $0)' in out and '$0' not in _no_disclaimers(out)


def test_the_vendor_profile_states_paid_through_orders_beside_its_masters(stub):
    other = {'contract_id': 'MA1-858-OTHER', 'contract_title': 'Hardware', 'agency': 'DCAS', 'end_date': '06/30/2028',
             'value': 50_000_000.0, 'amount_kind': 'ceiling', 'spend_available': True, 'spent_to_date': 0.0}
    ela = {'contract_id': 'MA1-858-20211200826', 'contract_title': 'Citywide Microsoft ELA', 'agency': 'OTI',
           'end_date': '06/30/2026', 'value': 357_300_000.0, 'amount_kind': 'ceiling', 'spend_available': True}
    stub['vendor'] = {**ENRICHED, 'contracts': ENRICHED['contracts'] + [ela, other],
                      'spend': {**ENRICHED['spend'], 'ceiling': 407_300_000.0, 'ceiling_count': 2}}
    stub['mo']['1624931'] = _mo(ELA)
    out = _run(mcp_server.get_vendor_profile('1624931'))
    assert ('1 master agreement traced (technology licences, the set the Products page traces): $368.0M paid '
            'through 3 orders.') in out and 'not in the paid figure above' in out
    assert "MA1-858-20211200826: registered amount $357.3M | $368.0M paid through 3 traced orders" in out
    assert 'Its other 1 master agreement: orders not tracked here' in out
    assert 'paid through its orders, below' in out and 'paid not tracked here' in out   # the other master's row
    assert '$373.0M' not in out, 'paid through orders was added to the paid figure'
    assert not re.search(r'\bceilings?\b', out, re.I)
    t = _tables(mcp_server.get_vendor_profile('1624931'))
    vm = t['vendor_master_orders']['rows'][0]
    assert vm['paid_orders'] == 368_000_000.0 and vm['contract_url'].endswith('/MA1-858-20211200826')
    rows = {r['contract_id']: r for r in t['vendor_contracts']['rows']}
    assert rows['MA1-858-OTHER']['paid__text'] == 'not tracked here' and rows['MA1-858-OTHER']['paid'] is None


def test_get_master_agreements_by_vendor_traces_by_supplier_id_never_a_shared_name(stub):
    stub['masters'] = {'count': 2, 'rows': [
        {'contract_id': 'MA1-858-20211200826', 'title': 'ELA', 'vendor_name': 'DERIVE TECHNOLOGIES LLC',
         'agency': 'OTI', 'end_date': '06/30/2026', 'ceiling': 357_300_000.0, 'spent': None, 'active': True},
        {'contract_id': 'MA1-1', 'title': 'LMS', 'vendor_name': 'ABSORB SOFTWARE INC',
         'agency': 'DCAS', 'end_date': '06/30/2026', 'ceiling': 1_000_000.0, 'spent': None, 'active': True}]}
    stub['mo']['1624931'] = _mo(ELA)
    out = _run(mcp_server.get_master_agreements(vendor='DERIVE'))
    assert 'through its orders: $368.0M paid through 3 traced orders' in out
    out = _run(mcp_server.get_master_agreements(vendor='ABSORB'))
    assert 'through its orders: not tracked here' in out
    assert not [p for p, kw in stub['ds_get'] if p == '/oce/licenses/master-orders' and kw.get('vendor_id') in
                ('1871820', '2073456')], 'a name two suppliers share must never be traced as one of them'


# ── the endpoint: the Products page's own verdict, per master and per vendor ───
def _lic():
    for pth in (API, os.path.join(API, 'modules')):
        if pth not in sys.path:
            sys.path.insert(0, pth)
    spec = importlib.util.spec_from_file_location('_lic_master_orders', os.path.join(API, 'routers/licenses.py'))
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except Exception:
        return None
    ck_spec = importlib.util.spec_from_file_location('_ck_master_orders', os.path.join(API, 'modules/contractkind.py'))
    ck = importlib.util.module_from_spec(ck_spec)
    ck_spec.loader.exec_module(ck)
    mod.contractkind = ck
    return mod


def test_the_master_orders_endpoint_serves_the_products_pages_own_verdict(monkeypatch):
    mod = _lic()
    if mod is None:
        pytest.skip('router deps unavailable')

    def row(cid, nid, limit, vid, source='passport'):
        return {'contract_id': cid, 'normalized_contract_id': nid, 'is_master': cid.startswith(('MA', 'MMA')),
                'authorized_limit': limit, 'value': 0.0 if cid.startswith('M') else limit, 'vendor_id': vid,
                'vendor_name': 'V', 'agency': 'OTI', 'source': source, 'contract_title': 't'}
    rows = [row('MA1-858-20211200826', 'MA185820211200826', 357.3e6, '42'),
            row('MMA1-857-2019', 'MMA18572019', 17.5e6, '42'),
            row('MA1-040-9', 'MA10409', 9e6, '7'),
            row('CT1-1', 'CT11', 5e6, '42')]

    async def load():
        return {'available': True, 'rows': rows}

    async def spend(_rows):
        return {}
    async def as_of(_pg, _ids=None):
        return {'checkbook_from': '2026-10-18', 'checkbook_to': '2026-10-18',
                'orders_lake': '2026-10-15', 'orders_computed': '2026-10-18'}
    monkeypatch.setattr(mod, '_load', load)
    monkeypatch.setattr(mod, '_spend_by_year', spend)
    merges = []

    async def group_by_org(pg, rows, name_key, sum_keys, logger=None, label_key=None, set_keys=()):
        # Stands in for agencyalias (which needs Postgres): records the call, merges nothing.
        merges.append((name_key, tuple(sum_keys)))
        return [dict(r) for r in rows]
    monkeypatch.setattr(mod.agencyalias, 'group_by_org', group_by_org)
    monkeypatch.setattr(mod.masterfigures, 'as_of', as_of)
    saved = dict(mod._MASTER_ORDERS)
    mod._MASTER_ORDERS.update({'available': True, 'cb_only': set(),
        'children': {'MA185820211200826': ['DO1', 'DO2'], 'MMA18572019': ['DO3']},
        'order_agency': {'DO1': 'Police Department', 'DO2': 'Department of Education', 'DO3': 'DCAS'},
        'cb': {'MA185820211200826': {'found': True, 'spent': 371.9e6}, 'MMA18572019': {'found': True, 'spent': 15.9e6}}})
    mod._SPEND_CACHE.update({'ts': time.time(), 'data': {'available': True},
                             'paid_by_id': {'DO1': 327.5e6, 'DO2': 40.5e6, 'DO3': 0.4e6, 'CT11': 2e6}})
    try:
        one = asyncio.run(mod.master_orders(master='ma1-858-2021 1200826'))   # any spelling of the id
        m = one['masters'][0]
        assert len(one['masters']) == 1 and m['status'] == 'measured' and m['paid_orders'] == 368.0e6
        assert [o['order_id'] for o in m['orders']] == ['DO1', 'DO2'] and m['orders'][0]['agency'] == 'Police Department'
        assert m['cb_spent'] == 371.9e6 and m['authorized_limit'] == 357.3e6
        assert one['as_of']['orders_lake'] == '2026-10-15', 'the page prints how old the figures are (audit M9)'
        assert m['by_agency'][0] == {'agency': 'Police Department', 'orders': 1, 'paid': 327.5e6}
        assert merges and merges[0] == ('agency', ('orders', 'paid')), \
            'who ordered under a master is not merged by organisation (audit M10)'
        short = asyncio.run(mod.master_orders(master='MA185820211200826', limit=1))['masters'][0]
        assert len(short['orders']) == 1 and sum(a['orders'] for a in short['by_agency']) == 2, \
            'the agency rollup counts every order, not only the ones listed'
        vend = asyncio.run(mod.master_orders(vendor_id='42'))
        assert [x['status'] for x in vend['masters']] == ['measured', 'partial'], 'masters only, ordinary contracts out'
        assert vend['summary']['paid_via_masters'] == 368.0e6 + 0.4e6 and vend['summary']['masters_partial'] == 1
        none = asyncio.run(mod.master_orders(master='MA1-999'))
        assert none['tracked'] is False and none['masters'] == []
        untraced = asyncio.run(mod.master_orders(vendor_id='7'))['masters'][0]
        assert untraced['status'] == 'untraced', 'no Checkbook record: untracked, which the tools say in words'
        mod._SPEND_CACHE.update({'ts': 0.0, 'data': None, 'paid_by_id': None})
        cold = asyncio.run(mod.master_orders(master='MA185820211200826'))
        assert cold['paid_loaded'] is False and cold['masters'][0]['orders'][0]['paid'] is None, 'loading is not $0'
    finally:
        mod._MASTER_ORDERS.clear(); mod._MASTER_ORDERS.update(saved)
        mod._SPEND_CACHE.update({'ts': 0.0, 'data': None, 'paid_by_id': None})


def test_the_dos_record_carries_the_date_it_was_matched(monkeypatch):
    """The vendor payload's DOS block says as of when (build_dos_crosswalk.py's derived_at):
    the registry copy is a batch job, not a daily load."""
    if _lic() is None:
        pytest.skip('router deps unavailable')
    import datetime as dt
    oce = sys.modules['routers.oce']
    seen = []

    async def select_safe(sql, params=None):
        seen.append(sql)
        return [{'dos_id': '2761328', 'entity_name': 'DERIVE TECHNOLOGIES LLC', 'entity_type': 'FOREIGN LIMITED LIABILITY COMPANY',
                 'initial_filing_date': dt.date(2002, 5, 1),
                 'derived_at': dt.datetime(2026, 10, 1, 12, 0, tzinfo=dt.timezone.utc)}]
    monkeypatch.setattr(oce.PostgresModelAsync, 'select_safe', select_safe)
    rec = asyncio.run(oce._dos_profile('1624931'))
    assert 'derived_at' in seen[0] and rec['as_of'] == '2026-10-01'


def test_a_checkbook_masters_own_total_is_never_offered_beside_its_orders_as_a_second_payment(stub):
    """A Checkbook-only master's `spent` on the Agreements payload is Checkbook's spent-to-date
    for the AGREEMENT, which covers the orders placed under it. Labelled "paid under this id"
    next to "through its orders", the two read as separate money (measured on prod's DOE
    Microsoft agreement MA104020249477545: $30.7M and $30.6M side by side)."""
    doe = {**ELA, 'contract_id': 'MA104020249477545', 'normalized_contract_id': 'MA104020249477545',
           'source': 'checkbook', 'paid_orders': 30_600_000.0, 'cb_spent': 30_700_000.0, 'orders_total': 16}
    stub['masters'] = {'count': 1, 'rows': [
        {'contract_id': 'MA104020249477545', 'title': 'Microsoft', 'vendor_name': 'DERIVE TECHNOLOGIES LLC',
         'agency': 'DOE', 'end_date': '06/30/2028', 'ceiling': 103_800_000.0, 'spent': 30_700_000.0,
         'active': True, 'source': 'checkbook'}]}
    stub['mo']['1624931'] = _mo(doe)
    out = _run(mcp_server.get_master_agreements(vendor='DERIVE'))
    assert ("Checkbook's own spent-to-date for the agreement: $30.7M (the same purchases as its orders: "
            "never add the two)") in out and 'paid under this id: $30.7M' not in out
    row = _tables(mcp_server.get_master_agreements(vendor='DERIVE'))['master_agreements_vendor']['rows'][0]
    assert row['spent__text'] == "$30.7M (Checkbook's total for the agreement)"
