"""The master agreement page, /sites/digital-services/master-agreements/{id} (2026-10-16).

What was bought under one master agreement, by fiscal year, ordering agency and order,
from the orders traced to it through Checkbook's parent_contract_id. 337 of the
Products page's 346 masters reconcile with Checkbook's spent-to-date since #832/#836.
"""
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))


def _read(*p):
    return io.open(os.path.join(ROOT, *p), encoding='utf-8').read()


ROUTES = _read('app', 'routes', 'web.php')
VIEW = _read('app', 'resources', 'views', 'procurement', 'digital-reform-master-agreement.blade.php')
CTRL = _read('app', 'app', 'Http', 'Controllers', 'ProcurementController.php')
LIC = _read('api', 'routers', 'licenses.py')


def test_the_route_is_named_in_the_section_group_and_before_the_generic_site_route():
    line = "Route::get('/sites/digital-services/master-agreements/{id}', [ProcurementController::class, 'digitalReformMasterAgreement'])"
    assert line in ROUTES and "->name('research.digital-reform.agreement')" in ROUTES
    i = ROUTES.index(line)
    group = ROUTES.index("Route::middleware('site-artifact:digital-services')->group(function () {")
    assert group < i < ROUTES.index("Route::middleware('site-artifact:civil-service-reform')"), \
        'outside the section group the page loses its frame and its members-only check'
    generic = [m.start() for m in re.finditer(r"Route::get\('/sites/\{project\}", ROUTES)]
    assert generic and all(i < g for g in generic), 'the generic site route would swallow it'


def test_one_owner_builds_the_pages_url():
    views = os.path.join(ROOT, 'app', 'resources', 'views')
    offenders = []
    for root, _, files in os.walk(views):
        for f in files:
            src = open(os.path.join(root, f), encoding='utf-8').read()
            if '/sites/digital-services/master-agreements/' in src:
                offenders.append(f)
    assert not offenders, f'build the link with MasterAgreementPage::href, not by hand: {offenders}'
    for v in ('digital-reform-agreements.blade.php', 'digital-reform-license-family.blade.php',
              'digital-reform-licenses.blade.php'):
        assert 'MasterAgreementPage::href(' in _read('app', 'resources', 'views', 'procurement', v), v


def test_the_three_figures_are_shown_side_by_side_and_never_summed():
    for label in ('Registered amount', 'Paid through its orders', 'Checkbook: spent to date'):
        assert label in VIEW, label
    code = re.sub(r'\{\{--.*?--\}\}', '', VIEW, flags=re.S)
    assert not re.search(r'\$limit\s*\+|\+\s*\$limit|\$paid\s*\+\s*\$cbSpent|\$cbSpent\s*\+\s*\$paid', code), \
        'a registered amount is never added to money paid'
    assert '<x-db.provenance-mark tier="derived"' in VIEW, 'Paid is calculated by Databook: it carries the mark'


def test_an_untraced_master_reads_not_tracked_never_zero_and_an_unknown_id_is_a_404():
    assert 'not tracked here' in VIEW
    body = CTRL[CTRL.index('public function digitalReformMasterAgreement('):CTRL.index('private static function _mdyKey')]
    assert "abort(404)" in body and "$data['record'] === null && $data['master'] === null" in body
    assert "MasterAgreementPage::isMaster($key)" in body, 'only a master agreement id has a page'
    assert "redirect()->route('research.digital-reform.agreement'" in body and '301' in body, \
        'a dashed or lower-case id 301s to the one spelling'


def test_the_api_serves_the_masters_paid_by_year():
    body = LIC[LIC.index('async def master_orders('):LIC.index('@router.get("/capabilities/export")')]
    assert '"by_year": _orders_by_year(kids)' in body
