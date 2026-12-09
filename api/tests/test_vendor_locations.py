"""Where the Digital Services vendors are headquartered (owner, 2026-09-30).

States count the HQ of the company the City pays; countries count its ultimate
parent. A location is a hand edit, else grounded research with citations, else the
address the vendor registered in PASSPort. Measured on prod 2026-09-30: the
endpoint's committed ($7.181B) and ceiling ($3.200B) equal the Vendors page's own.
"""
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))


def _read(*p):
    return io.open(os.path.join(ROOT, *p), encoding='utf-8').read()


def _code(src):
    return '\n'.join(l for l in src.split('\n') if not l.lstrip().startswith('#'))


OCE = _code(_read('api', 'routers', 'oce.py'))
JOB = _code(_read('api', 'research_vendor_hq.py'))
VIEW = re.sub(r'\{\{--.*?--\}\}', '', _read('app', 'resources', 'views', 'procurement', 'digital-reform-vendors.blade.php'), flags=re.S)
# The resolution helper (shared with /admin/vendor-hq) plus the public endpoint.
EP = OCE[OCE.index('async def _vendor_location_rows('):]
EP = EP[:EP.index('\n@router', EP.index('async def get_digital_vendor_locations('))]
VHQ = _code(_read('api', 'modules', 'vendorhq.py'))


def test_a_ceiling_is_never_added_to_committed_money():
    assert "coalesce({contractkind.sql_is_master('c.contract_id')}, false)" in EP, \
        'the master predicate must be NULL-safe or a row drops from both sides'
    assert 'FILTER (WHERE {dig} AND NOT {master})' in EP and 'FILTER (WHERE {dig} AND {master})' in EP
    assert '"committed"' in EP and '"ceiling"' in EP


def test_a_hand_edit_wins_then_cited_research_then_passport():
    # The behaviour is pinned in test_vendor_hq_review.py (resolve() itself); this
    # pins that the endpoint goes through it and reads only grounded research.
    res = VHQ[VHQ.index('def resolve('):VHQ.index('def passport_location(')]
    order = [res.index('if rv and rv.get("decision") in DECIDING:'), res.index('elif key in curated:'),
             res.index('elif key in researched:'), res.index('elif name_norm in passport:')]
    assert order == sorted(order)
    assert 'vendorhq.resolve(key, norm(r["vendor_name"]), reviews, curated, researched, passport)' in EP
    assert 'FROM vendor_hq WHERE grounded' in EP, 'an answer without citations must never render'
    assert 'vendorids.unique_map' in EP, 'vendors key by supplier id, never a name join'


def test_states_by_the_company_countries_by_the_parent():
    assert '(states, state if country == "United States" else None)' in EP
    assert '(countries, v["parent_country"] or "Not known")' in EP


def test_the_research_gates_on_citations_and_its_dry_run_writes_nothing():
    main = JOB[JOB.index('async def main('):]
    gate = main.index('if args.apply:')
    for w in ('PostgresModelAsync.execute', 'CREATE TABLE', 'INSERT INTO'):
        assert w not in main[:gate], f'the dry run would run `{w}`'
    assert 'if not chunks:\n        return None, []' in JOB, 'no grounding, no answer'
    assert 'gemini-3.5-flash' in JOB, 'the lite model answers from recall; research must ground'
    assert 'sys.exit(2)' in JOB and 'sys.exit(3)' in JOB, 'a run that researched nothing must fail'
    assert 'raise SystemExit("zero vendors' in JOB


def test_the_page_section_reads_its_map_data_from_the_top_block():
    top = VIEW[VIEW.index("@section('content')"):VIEW.index('<div class="inner_container">')]
    assert '$vendorLocMap = [];' in top, "@section('scripts') reads it: set it in the top block"
    assert 'var byState = @json($vendorLocMap ?? []);' in VIEW
    assert 'chartjs-chart-geo@4' in VIEW and 'us-atlas@3/states-10m.json' in VIEW
    assert 'id="vendorStateTable"' in VIEW and 'id="vendorCountryTable"' in VIEW
    assert not re.search(r'[A-Za-z]@(if|endif)\b', VIEW), 'a directive glued to a word is not compiled'


def test_every_hand_edit_is_a_key_the_endpoint_can_match_and_a_state_it_can_count():
    """A curated row the endpoint cannot use is silently dropped: a key that is not a
    supplier id (or name:<A-Z0-9>) never matches, and a US state outside
    _VENDOR_HQ_STATES is nulled, so the vendor leaves the states map."""
    import csv
    states = set(re.findall(r'"([A-Z][A-Za-z ]+)"', VHQ[VHQ.index('US_STATES = {'):VHQ.index('MAP_STATES')]))
    assert '_VENDOR_HQ_STATES = vendorhq.MAP_STATES' in OCE, 'the map and the review queue must share one state list'
    assert 'New York' in states and 'District of Columbia' in states
    src = _read('api', 'seed', 'vendor_hq_curated.csv').split('\n')
    rows = list(csv.DictReader(l for l in src if l and not l.startswith('#')))
    assert rows, 'the hand edits must parse'
    keys = [r['key'] for r in rows]
    assert len(keys) == len(set(keys)), 'one hand edit per vendor'
    for r in rows:
        assert None not in r and len(r) == 7, f'{r["key"]}: wrong column count (an unquoted comma?)'
        assert re.fullmatch(r'\d+|name:[A-Z0-9]+', r['key']), r['key']
        assert r['company_country'] and r['parent_country'], r['key']
        if r['company_country'] == 'United States':
            assert r['company_state'] in states, f'{r["key"]}: {r["company_state"]!r} is not a state the map counts'
