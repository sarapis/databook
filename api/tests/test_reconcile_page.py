"""What doesn't reconcile, /sites/digital-services/reconcile (owner decision 2026-10-16;
"spent above the limit" removed 2026-10-18: all 194 items were requirements contracts, whose
registered amount is an estimate of need, not a cap).

⚠⚠ A DELIBERATE EXCEPTION to "only tier='curated' rows render as findings": that rule is
about AI-derived findings. These items are two City figures side by side, CALCULATED, so
the owner chose to publish them from day one with no reviewer sign-off per item. They must
therefore carry the Calculated mark, state both figures, and never read as a conclusion.
Our own pipeline gaps (stale lake, unresolved vendor names) are not items here.
"""
import importlib.util
import io
import os
import sys
import time

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
VIEW = io.open(os.path.join(ROOT, 'app', 'resources', 'views', 'procurement', 'digital-reform-reconcile.blade.php'), encoding='utf-8').read()
ROUTES = io.open(os.path.join(ROOT, 'app', 'routes', 'web.php'), encoding='utf-8').read()


def _lic():
    api = os.path.join(ROOT, 'api')
    for pth in (api, os.path.join(api, 'modules')):
        if pth not in sys.path:
            sys.path.insert(0, pth)
    spec = importlib.util.spec_from_file_location('_lic_recon', os.path.join(api, 'routers/licenses.py'))
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except Exception:
        return None
    return mod


def test_the_page_is_calculated_and_draws_no_conclusion():
    assert '<x-db.provenance-mark tier="derived"' in VIEW
    assert 'not by itself a finding of wrongdoing' in VIEW
    for word in ('overspent', 'overspend', 'violation', 'illegal', 'fraud', 'waste'):
        assert word not in VIEW.lower(), word
    assert "Route::get('/sites/digital-services/reconcile', [ProcurementController::class, 'digitalReformReconcile'])" in ROUTES


def test_spending_above_a_requirements_estimate_is_never_listed_as_a_disagreement():
    """10-18: the 194 "spent above the limit" items were all requirements contracts; the
    registered amount is an estimate of need. Neither the api nor the page may bring it back."""
    src = io.open(os.path.join(ROOT, 'api', 'routers', 'licenses.py'), encoding='utf-8').read()
    body = src[src.index('async def reconcile('):src.index('@router.get("/capabilities/export")')]
    code = '\n'.join(l for l in body.split('\n') if not l.lstrip().startswith(('#', '-')))
    assert 'spent_over_limit' not in code and ('authorized' + ' limit') not in VIEW.lower()
    assert 'requirements' in VIEW and 'estimate of need, not a cap' in VIEW


def test_every_listed_master_with_checkbook_spending_and_no_traced_order_is_an_item():
    """Audit M8 (2026-10-20): the check covers EVERY master on the Master agreements list
    (the job traces them all since #832), not the Products page's 346; an agreement with an
    order traced is not an item, and one whose orders account for little of Checkbook's
    figure is counted as context, never listed (the gap may be our payment records')."""
    import pytest
    mod = _lic()
    if mod is None:
        pytest.skip('router deps unavailable')
    tech = {n: {'contract_id': n, 'title': 't', 'vendor_name': 'V', 'agency': 'OTI', 'source': src}
            for n, src in (('MA1A', 'passport'), ('MA1B', 'passport'), ('MMA1D', 'checkbook'),
                           ('MA1E', 'passport'), ('MA1F', 'checkbook'))}
    T = {'cb': {'MA1A': {'found': True, 'spent': 148.8e6, 'amount': 87.5e6},   # far above its estimate: NOT an item
                'MA1B': {'found': True, 'spent': 2.0e6, 'amount': 3.0e6},      # orders cover it: nothing
                'MMA1D': {'found': True, 'spent': 0.79e6, 'amount': 5.0e6},    # spending, no order: the item
                'MA1E': {'found': True, 'spent': 0.0, 'amount': 1.0e6},        # no spending, no order: nothing
                'MA1F': {'found': True, 'spent': 10.0e6, 'amount': 9.0e6},     # ONE order, 10% traced: context
                'MA9Z': {'found': True, 'spent': 5.0e6}},                      # not on the list: not checked
         'total': {'MA1A': {'paid': 140.0e6, 'orders_linked': 30},
                   'MA1B': {'paid': 2.0e6, 'orders_linked': 4},
                   'MA1F': {'paid': 1.0e6, 'orders_linked': 1}}}
    out = mod.reconcile_items(T, tech)
    assert [(i['kind'], i['normalized_contract_id'], i['source']) for i in out['items']] == [('no_orders', 'MMA1D', 'checkbook')]
    assert out['masters_checked'] == 5
    assert out['partly_traced'] == {'count': 1, 'gap': 9.0e6, 'threshold_pct': 80}, \
        'one linked order must not pass an agreement whose payments fall far short of Checkbook\'s figure'


def test_the_page_states_the_scope_the_partial_count_and_the_as_of():
    assert 'licence master agreements on the Products page' not in VIEW, 'the old 346-master scope is back'
    assert "$rc['partly_traced']" in VIEW and 'MasterFigures::asOf($rc' in VIEW
    assert "Checkbook's spending is traced to orders that name it" not in VIEW, \
        'the empty state claims more than "at least one order" was checked'


def test_requirements_contracts_are_named_by_checkbooks_contract_type():
    mod = _lic()
    if mod is None:
        import pytest
        pytest.skip('router deps unavailable')
    for t in ('DOITT-REQUIREMENTSCONTRACT(RC)', 'DEPT OF ED-REQUIREMENT CONTRACT', 'REQUIREMENTS-GOODS'):
        assert mod.requirements_contract(t), t
    for t in ('CONSULTANT', 'WORK/LABOR', '', None):
        assert not mod.requirements_contract(t), t
