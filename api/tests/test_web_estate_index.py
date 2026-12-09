"""The web estate index and one page per host (owner, 2026-11-03).

`/sites/digital-services/web-estate` lists every City site the scan covers, and
`/sites/digital-services/web-estate/{host}` is every host's one address: a host with
an org 301s to its page under that org, the rest render there. Both are PUBLIC, so
neither may carry what the gated security table holds.
"""

import os
import re

HERE = os.path.dirname(__file__)
ROOT = os.path.realpath(os.path.join(HERE, '..', '..'))


def _read(rel):
    return open(os.path.join(ROOT, rel), encoding='utf-8').read()


def _function(src, header, nxt='\n@router.'):
    i = src.index(header)
    j = src.find(nxt, i + 1)
    return src[i:j if j > 0 else len(src)]


OCE = _read('api/routers/oce.py')
FN = _function(OCE, 'async def get_digital_reform_web_estate(')
INDEX = _read('app/resources/views/procurement/digital-reform-web-estate.blade.php')
HOST_VIEW = _read('app/resources/views/org_digital_host.blade.php')
ORGS = _read('app/app/Http/Controllers/Organizations.php')
ROUTES = _read('app/routes/web.php')
SCOPE = _read('app/app/Custom/DigitalServicesScope.php')


def test_the_index_endpoint_selects_no_security_field_and_filters_retired_orgs():
    sql = ' '.join(re.findall(r'"([^"]*)"', FN))
    for f in ('has_csp', 'has_hsts', 'has_xfo', 'server', 'powered_by', 'version', 'detail'):
        assert not re.search(r'\b%s\b' % f, sql), f'the public endpoint selects {f}'
    assert 'web_estate_host_security' not in FN
    assert '_live_orgs(' in FN, 'every query serving orgs filters retired ones'
    assert {'host', 'page_kind', 'org_id'} <= set(re.findall(r'\b[a-z_]+\b', sql))


def test_running_counts_only_the_published_grades():
    assert 'webestate.PUBLISHED_EVIDENCE' in FN
    assert 'EVIDENCE_RANK' not in FN, 'a CSP allowance or a mention is not evidence it runs'


def test_the_index_page_reads_no_security_field_and_links_every_host_through_one_helper():
    assert INDEX.startswith("@extends('layout')")
    for f in ('has_csp', 'has_hsts', 'has_xfo', "['server']", "['powered_by']", "['version']"):
        assert f not in INDEX, f'the public page reads {f}'
    assert 'DigitalServicesScope::estateHref($h)' in INDEX
    assert "route('orgDigitalHost'" not in INDEX, 'a host link is built in one place'
    assert '<x-db.provenance-mark tier="derived"' in INDEX
    assert 'Absence from this scan is not evidence' in INDEX


def test_the_index_filters_by_agency_through_the_one_builder():
    # owner, 2026-11-03; column 1 is Agency
    assert re.search(r'<th>Site</th><th>Agency</th>', INDEX)
    assert "DBTable.columnFilters(t.DataTable(), {columns: [1], exact: true" in INDEX


def test_every_host_has_a_page_and_one_canonical_address():
    helper = _function(SCOPE, 'public static function estateHref(', '\n    /**')
    assert 'self::hostUrl(' in helper and "'research.digital-reform.web-estate.host'" in helper
    fn = _function(ORGS, 'public function webEstateHost(', '\n\t/**')
    # an org's host keeps its page under the org: this address only redirects there
    assert 'redirect(\\App\\Custom\\DigitalServicesScope::hostUrl(' in fn and '301' in fn
    assert 'abort(404)' in fn, 'a host the scan does not list is a 404, never an empty page'
    assert "'standalone' => true" in fn


def test_the_standalone_host_page_has_no_org_header_and_no_org_security_link():
    assert re.search(r"@if\(empty\(\$standalone\)\)\s*@include\('sub\.orgheader'", HOST_VIEW)
    assert '$orgId && \\App\\Custom\\SecurityLink::forAdmin($orgId)' in HOST_VIEW


def test_the_routes_sit_in_the_site_frame_before_the_project_site_catch_all():
    group = ROUTES.index("Route::middleware('site-artifact:digital-services')")
    catch_all = ROUTES.index("'/sites/{project}/{doc}'")
    for name in ("'research.digital-reform.web-estate'", "'research.digital-reform.web-estate.host'"):
        at = ROUTES.index(name)
        assert group < at < catch_all, f'{name} must be in the site-artifact group, before /sites/{{project}}/{{doc}}'


def test_the_index_is_reachable_from_the_agency_tab_and_the_agencies_page():
    link = "route('research.digital-reform.web-estate')"
    assert link in _read('app/resources/views/org_digital_services.blade.php')
    assert link in _read('app/resources/views/procurement/digital-reform-agencies.blade.php')
    assert link in HOST_VIEW
