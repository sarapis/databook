"""The web-estate load: what is public, what is not, and how hosts find their org.

⚠⚠ A per-host security posture (CSP / HSTS / X-Frame-Options, security.txt,
the server software a host discloses) is a target list and is served only
behind a password (2026-09-24). These tests pin that no such field reaches a
public table, and that the loader revokes the security table from the MCP role
and checks the revoke landed.
"""

import importlib.util
import os
import re

import pytest

HERE = os.path.dirname(__file__)


def _load(rel, name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, '..', rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


we = _load('modules/webestate.py', '_webestate_under_test')

EXPORT = {
    "meta": {"scanned": "2026-08-31/09-01"},
    "apps": [
        {"host": "a858-nycnotify.nyc.gov", "agency_code": "858", "agency": None, "host_kind": "city-app",
         "page_kind": "rendered", "has_csp": False, "has_hsts": True, "has_xfo": False,
         "server": "Microsoft-IIS/10.0", "powered_by": "ASP.NET", "has_skiplink": False, "html_lang": "en"},
        {"host": "a082-mocs-dap.nyc.gov", "agency_code": "082", "agency": None, "host_kind": "city-app"},
        {"host": "nypd.example", "agency_code": "---", "agency": "Police Department (NYPD)", "host_kind": "city-site"},
        {"host": "dcas.example", "agency_code": "---", "agency": "Department of Citywide Administrative Servic",
         "host_kind": "city-site"},
        {"host": "si.example", "agency_code": "---", "agency": "Staten Island Borough President's Office (SI",
         "host_kind": "city-site"},
        {"host": "edc.nyc", "agency_code": "---", "agency": None, "host_kind": "city-site"},
    ],
    "components": [
        {"host": "a858-nycnotify.nyc.gov", "component": "Microsoft IIS", "evidence": "header",
         "detail": "Microsoft-IIS/10.0", "version": None},
        {"host": "a858-nycnotify.nyc.gov", "component": "AngularJS", "evidence": "runtime",
         "detail": "window.angular", "version": "1.8.2"},
    ],
}
SECTXT = {"rows": [{"host": "a858-nycnotify.nyc.gov", "has_security_txt": False}]}

ORGS = {
    170010858: ("Office of Technology and Innovation", None, None),
    170011020: ("Mayor's Office of Contract Services", None, None),
    170010056: ("Police Department", None, None),
    170010856: ("Department of Citywide Administrative Services", None, None),
}


def test_no_security_field_reaches_a_public_row():
    hosts, comps, sec = we.split(EXPORT, SECTXT)
    for h in hosts:
        assert not set(h) & set(we.SECURITY_HOST_FIELDS), h
    assert all('version' not in c for c in comps)
    hdr = [c for c in comps if c['evidence'] == 'header']
    assert hdr and all(c['detail'] is None for c in hdr), 'a raw Server header value is public'
    we.assert_public(hosts, comps)


def test_every_security_field_lands_in_the_security_rows():
    _, _, sec = we.split(EXPORT, SECTXT)
    s = {r['host']: r for r in sec}['a858-nycnotify.nyc.gov']
    assert s['server'] == 'Microsoft-IIS/10.0' and s['powered_by'] == 'ASP.NET'
    assert s['has_csp'] is False and s['has_hsts'] is True and s['has_security_txt'] is False
    assert s['header_details'] == ['Microsoft IIS: Microsoft-IIS/10.0']
    assert s['versions'] == ['AngularJS 1.8.2']
    assert len(sec) == len(EXPORT['apps']), 'one security row per host'


def test_the_public_guard_refuses_a_leak():
    hosts, comps, _ = we.split(EXPORT)
    hosts[0]['server'] = 'nginx/1.18'
    with pytest.raises(ValueError):
        we.assert_public(hosts, comps)


def test_public_and_security_field_lists_do_not_overlap_and_match_the_explorer():
    assert not set(we.PUBLIC_HOST_FIELDS) & set(we.SECURITY_HOST_FIELDS)
    # the Explorer strips exactly these (nyc-web-inventory build.py PUBLIC_DROP_APP)
    assert set(we.SECURITY_HOST_FIELDS) == {'has_csp', 'has_hsts', 'has_xfo', 'server', 'powered_by'}


@pytest.mark.parametrize('code,want', [
    ('858', 170010858),      # OTI, NOT the Records org civillist maps it to
    ('069', 170010069),
    ('082', 170011020),      # override: MOCS
    ('820', 170011025),      # override: OATH
    ('---', None), ('', None), (None, None), ('abc', None),
])
def test_agency_code_candidates(code, want):
    assert we.org_id_for_code(code) == want


def test_attribution_by_code_name_prefix_and_the_unresolved():
    hosts, _, _ = we.split(EXPORT)
    how = we.attribute(hosts, ORGS)
    got = {h['host']: (h['org_id'], h['org_via']) for h in hosts}
    assert got['a858-nycnotify.nyc.gov'] == (170010858, 'code')
    assert got['a082-mocs-dap.nyc.gov'] == (170011020, 'code')
    assert got['nypd.example'] == (170010056, 'name')
    assert got['dcas.example'] == (170010856, 'prefix')
    assert got['si.example'][0] is None and got['si.example'][1].startswith('name unresolved')
    assert got['edc.nyc'] == (None, 'no agency name')
    assert how == {'by code': 2, 'by name': 1, 'by prefix': 1,
                   'unresolved: name': 1, 'unresolved: no name': 1}


def test_a_code_whose_org_is_not_live_is_not_attributed():
    hosts, _, _ = we.split({"apps": [{"host": "x", "agency_code": "999", "agency": None}]})
    we.attribute(hosts, ORGS)
    assert hosts[0]['org_id'] is None and 'not a live org' in hosts[0]['org_via']


def test_an_ambiguous_prefix_is_not_guessed():
    orgs = {1: ("Department of Citywide Administrative Services", None, None),
            2: ("Department of Citywide Administrative Servic Annex", None, None)}
    hosts = [{"host": "x", "agency_code": "---", "agency": "Department of Citywide Administrative Servic"}]
    # the exact hit on org 2's first 44 characters is not exact: org 2's name is longer
    we.attribute(hosts, orgs)
    assert hosts[0]['org_id'] is None


def test_the_alias_tier_is_used_last_and_only_for_live_orgs():
    hosts = [{"host": "x", "agency_code": "---", "agency": "NYC Emergency Management (NYCEM)"},
             {"host": "y", "agency_code": "---", "agency": "Taxi and Limousine Commission (TLC)"}]
    alias = {"NYC Emergency Management": 170010017, "Taxi and Limousine Commission": 999}.get
    we.attribute(hosts, {170010017: ("Emergency Management", None, None)}, alias)
    assert hosts[0]['org_id'] == 170010017 and hosts[0]['org_via'] == 'alias'
    assert hosts[1]['org_id'] is None


def test_the_seed_resolves_the_export_spellings_prod_left_unattributed():
    # The six hosts prod held as "name unresolved" on 2026-09-25, as the export
    # spells them — through the REAL seed and the real attribution tiers.
    alias = _load('modules/agencyalias.py', '_agencyalias_for_web_estate')
    live = {170010017: ("Department of Emergency Management", "New York City Emergency Management", "OEM"),
            170010156: ("Taxi & Limousine Commission", "New York City Taxi and Limousine Commission", "TLC"),
            170010014: ("Staten Island Borough President", "Office of the Borough President of Staten Island", "SIBP"),
            170100002: ("Office of Community Mental Health", "Mayor's Office of Community Mental Health", None),
            170100324: ("Mayor's Office of Citywide Events Coordination and Management", None, None)}
    spelled = {"nychazardmitigation.com": "NYC Emergency Management (NYCEM)",
               "nychazardhistory.com": "NYC Emergency Management (NYCEM)",
               "nyc-tlc.s3.amazonaws.com": "Taxi and Limousine Commission (TLC)",
               "www.statenislandusa.com": "Staten Island Borough President's Office (SI",
               "thrivenyc.cityofnewyork.us": "Mayor's Office of ThriveNYC",
               "nyceventpermits.nyc.gov": "Mayor's Office of Citywide Event Coordinatio"}
    hosts = [{"host": h, "agency_code": "---", "agency": a} for h, a in spelled.items()]
    how = we.attribute(hosts, live, alias.org_id_for)
    got = {h['host']: (h['org_id'], h['org_via']) for h in hosts}
    assert got['nychazardmitigation.com'] == (170010017, 'alias')
    assert got['nychazardhistory.com'] == (170010017, 'alias')
    assert got['nyc-tlc.s3.amazonaws.com'] == (170010156, 'alias')
    assert got['www.statenislandusa.com'] == (170010014, 'alias')
    assert got['thrivenyc.cityofnewyork.us'] == (170100002, 'alias')
    # CECM: the duplicate 170011027 was retired into 170100324 (2026-09-25)
    assert got['nyceventpermits.nyc.gov'] == (170100324, 'alias')
    assert how == {'by alias': 6}


# ── the loader itself ────────────────────────────────────────────────────────

SRC = open(os.path.join(HERE, '..', 'load_web_estate.py')).read()


def test_the_loader_revokes_the_security_table_from_mcp_and_checks_it_landed():
    w = SRC[SRC.index('async def _write'):SRC.index('async def main')]
    rev = w.index('REVOKE ALL ON web_estate_host_security FROM PUBLIC')
    swap = w.index('RENAME TO')
    check = w.index("has_table_privilege($1, 'web_estate_host_security', 'SELECT')")
    assert swap < rev < check, 'revoke after the swap (default privileges re-grant), then assert it'
    assert 'raise RuntimeError' in w[check:], 'a failed revoke must roll the transaction back'
    assert 'async with conn.transaction()' in w


def test_the_loader_loads_config_before_reading_it():
    # without autoload, Config has no `db` and the loader dies before connecting
    assert SRC.index('from modules import autoload') < SRC.index('from config import Config')


def test_the_loader_splits_before_it_touches_the_database_and_a_dry_run_writes_nothing():
    m = SRC[SRC.index('async def main'):]
    assert m.index('webestate.assert_public(') < m.index('asyncpg.connect(')
    assert m.index('if not args.apply:') < m.index('await _write(')
    assert '_write(' not in m[:m.index('if not args.apply:')]


def test_the_loader_refuses_an_empty_or_poorly_attributed_load():
    m = SRC[SRC.index('async def main'):]
    assert re.search(r'if n == 0:.*?return 2', m, re.S)
    assert re.search(r'< args\.min_attributed:.*?return 3', m, re.S)
    assert m.index('return 3') < m.index('await _write(')


def test_no_public_route_reads_the_security_table():
    # ⚠ abspath: walking from `api/tests/..` put "/tests" in EVERY root, so the
    # first version of this guard skipped the whole api and passed vacuously.
    api = os.path.abspath(os.path.join(HERE, '..'))
    tests_dir = os.path.abspath(HERE)
    hits, scanned = [], 0
    for root, _, files in os.walk(api):
        if root.startswith(tests_dir) or '__pycache__' in root:
            continue
        for f in files:
            if f.endswith('.py') and f != 'load_web_estate.py':
                p = os.path.join(root, f)
                scanned += 1
                # a READ is SQL naming it after FROM/JOIN; a comment or docstring
                # saying what the table is for is not one
                if re.search(r'\b(FROM|JOIN)\s+"?web_estate_host_security\b',
                             open(p, encoding='utf-8', errors='ignore').read(), re.I):
                    hits.append(os.path.relpath(p, api))
    # ⚠ The gated endpoint is the ONE reader, named here by FILE, never a directory.
    assert scanned > 50 and 'routers/oce.py' in {os.path.relpath(os.path.join(r, f), api)
                                                  for r, _, fs in os.walk(api) for f in fs}, \
        f'non-vacuity: only {scanned} modules scanned'
    assert hits == ['routers/web_estate_security.py'], (
        f'the security table must be read by routers/web_estate_security.py ONLY: {hits}')


def test_the_one_reader_is_gated_uncached_and_off_the_edge_cached_prefix():
    src = open(os.path.join(HERE, '..', 'routers', 'web_estate_security.py')).read()
    prefix = re.search(r'APIRouter\(prefix="([^"]+)"', src).group(1)
    # /oce/* is edge-cached 600s keyed on the URL alone: a cached copy would be
    # served to the next anonymous caller.
    assert not prefix.startswith('/oce'), prefix
    routes = re.findall(r'@router\.(?:get|post|put|patch|delete)\(', src)
    handlers = re.findall(r'\n(?:async )?def \w+\([^)]*request: Request[^)]*\):\n\s+await require_editor\(request\)', src)
    assert routes and len(handlers) == len(routes), (
        f'{len(routes)} route(s), {len(handlers)} open with `await require_editor(request)`')
    assert src.count('headers=NO_STORE') >= 2 and '"private, no-store"' in src
