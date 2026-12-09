"""Master agreements PASSPort does not hold, in Products (owner, 2026-09-30).

Measured on prod that day: the master-orders backfill traced 1,463 orders under 21
agreements Products did not list ($262.3M paid), 13 of them DOE's, found only
because their vendors were already on the page. discover_checkbook_masters.py lists
every master Checkbook registers; classify_checkbook_masters.py gives each the
Digital Services classifier's verdict; Products reads the technology licences.
"""
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))


def _read(*p):
    return io.open(os.path.join(ROOT, *p), encoding='utf-8').read()


def _code(src):
    return '\n'.join(l for l in src.split('\n') if not l.lstrip().startswith('#'))


DISC = _code(_read('api', 'discover_checkbook_masters.py'))
CLS = _code(_read('api', 'classify_checkbook_masters.py'))
LIC = _code(_read('api', 'routers', 'licenses.py'))
FAM = _code(_read('api', 'build_license_families.py'))
VIEW = _read('app', 'resources', 'views', 'procurement', 'digital-reform-license-family.blade.php')


def _main(src):
    return src[src.index('async def main('):]


def test_both_jobs_dry_run_touching_nothing_and_fail_on_zero():
    for name, src in (('discover', DISC), ('classify', CLS)):
        m = _main(src)
        first_apply = m.index('if args.apply')
        for w in ('PostgresModelAsync.execute', 'CREATE TABLE', 'INSERT INTO'):
            assert w not in m[:first_apply], f'{name}: the dry run would run `{w}`'
        assert 'sys.exit(2)' in src, f'{name}: a run that found or classified nothing must fail'


def test_discovery_keeps_masters_by_the_one_owner_and_flags_passport():
    assert 'contractkind.is_master(cid)' in DISC, 'the master rule has one owner'
    assert 'm["in_passport"] = m["contract_id"] in passport' in DISC
    assert 'v >= cur["version"]' in DISC, 'the latest version wins'
    assert 'checkbook_post(body' in DISC and 'time.sleep(args.delay)' in DISC


def test_the_classifier_is_the_digital_scopes_own_never_a_copy():
    assert 'import classify_digital_contracts as cdc' in CLS
    assert 'cdc._classify_batch' in CLS and 'INSTRUCTION = ' not in CLS
    assert 'MODEL = "gemini-3.1-flash-lite"' in CLS, 'the measured bulk model'
    assert 'checkbook_master_enrichment' in CLS and 'INSERT INTO digital_contract_enrichment' not in CLS


def test_products_reads_only_technology_licences_not_already_in_passport():
    block = LIC[LIC.index('if await _table_exists("checkbook_masters")'):]
    block = block[:block.index('rows += [dict(r, source="checkbook") for r in cb]') + 60]
    assert 'WHERE NOT m.in_passport AND ce.tech_relevant AND ce.is_license' in block, \
        'a PASSPort contract would be counted twice, or a non-licence would enter Products'
    assert "to_date(nullif(m.start_date, ''), 'YYYY-MM-DD'), 'MM/DD/YYYY'" in block, \
        'term dates must be PASSPort-shaped text or every term computation reads None'
    assert 'rows = [dict(r, source="passport") for r in rows]' in LIC


def test_the_family_build_folds_their_products_into_the_same_families():
    assert 'FROM checkbook_master_enrichment ce' in FAM
    assert 'WHERE NOT m.in_passport AND ce.tech_relevant AND ce.is_license' in FAM


def test_every_licence_step_after_the_family_build_reads_them_too():
    """2026-10-05: the family build and the describer read Checkbook-only
    masters, the purchase classifier and the replacement matcher did not, so
    180 families (DOE's education software) were never classified or matched."""
    for name in ('classify_license_purchases.py', 'build_license_procurement.py', 'describe_license_families.py'):
        src = _code(_read('api', name))
        assert 'FROM checkbook_master_enrichment ce' in src, f'{name} skips the Checkbook-only masters'
        assert 'WHERE NOT m.in_passport AND ce.tech_relevant AND ce.is_license' in src, \
            f'{name}: a PASSPort contract would count twice, or a non-licence would enter'


def test_a_checkbook_only_row_says_so_and_links_no_missing_contract_page():
    i = VIEW.index("@if(($r['source'] ?? 'passport') === 'checkbook')")
    row = VIEW[i:i + 900]
    assert 'Checkbook only' in row and 'HelpIcon::info(' in row
    assert "route('procurement.contract'" not in row[:row.index('@else')]


def _lic():
    import importlib.util, sys
    api = os.path.join(ROOT, 'api')
    for pth in (api, os.path.join(api, 'modules')):
        if pth not in sys.path:
            sys.path.insert(0, pth)
    spec = importlib.util.spec_from_file_location('_lic_cbm', os.path.join(api, 'routers/licenses.py'))
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except Exception:
        return None
    return mod


def test_an_untraced_checkbook_master_is_paid_by_checkbooks_total_and_flagged_by_year():
    """Option 1 (owner, 2026-09-30): all-years Paid from Checkbook's own total while
    the orders are traced nightly; the by-year figures are flagged until then."""
    mod = _lic()
    if mod is None:
        import pytest
        pytest.skip('router deps unavailable')
    saved = dict(mod._MASTER_ORDERS)
    try:
        mod._MASTER_ORDERS.update({"available": True, "order_agency": {},
            "children": {'MA104020249477545': ['DO1'], 'MA185820268802305': ['DO2']},
            "cb": {'MA104020249477545': {"found": True, "spent": 30.7e6},
                   'MA185820268802305': {"found": True, "spent": 371.9e6}},
            "cb_only": {'MA104020249477545'}})
        paid = {'DO1': 1.0e6, 'DO2': 100e6}
        cov = mod._paid_coverage({'MA104020249477545': 103.8e6}, paid)
        assert cov["paid_via_masters"] == 30.7e6, "Checkbook's total stands in for untraced orders"
        assert cov["masters_cb_total"] == 1 and cov["masters_fy_untraced"] == 1 and cov["paid_complete"]
        cov2 = mod._paid_coverage({'MA185820268802305': 992e6}, paid)
        assert cov2["paid_via_masters"] == 100e6 and cov2["masters_partial"] == 1, \
            'a PASSPort master keeps its traced figure and its gap'
        assert cov2["masters_fy_untraced"] == 0
    finally:
        mod._MASTER_ORDERS.clear(); mod._MASTER_ORDERS.update(saved)


def test_candidate_orders_are_narrowed_by_agency_and_term_with_citywide_exempt():
    job = _code(_read('api', 'refresh_master_orders.py'))
    fn = job[job.index('def candidate_orders(masters, since_fy):'):job.index('def _record(')]
    assert 'CITYWIDE_AGENCIES = {"857", "858"}' in job
    assert "WHERE (m.cw OR regexp_extract(o.k, '{ORDER_AGENCY_RE}', 1) = m.ag)" in fn
    assert 'INTERVAL {TERM_SLACK_DAYS} DAY' in fn
    assert 'orders = candidate_orders(ms, since)' in job


def test_the_agreements_page_lists_every_checkbook_only_technology_master():
    oce = _code(_read('api', 'routers', 'oce.py'))
    ep = oce[oce.index('async def get_digital_reform_masters('):]
    ep = ep[:ep.index('\n@router', 10)]
    assert 'WHERE NOT m.in_passport AND ce.tech_relevant' in ep, 'every technology master, licences or not'
    assert 'ce.is_license' not in ep, 'the Agreements page is not limited to licences'
    assert "cmap.get((r.get(\"agency\") or \"\").strip()) == org" in ep, 'an agency slice resolves Checkbook spellings to the org'
    assert '"source": r.get("source") or "passport"' in ep
    view = _read('app', 'resources', 'views', 'procurement', 'digital-reform-agreements.blade.php')
    assert "($r['source'] ?? '') === 'checkbook'" in view and 'Checkbook only' in view


def test_a_masters_paid_by_year_sums_its_orders_and_is_none_until_payments_load():
    """The master agreement page's chart (2026-10-16): traced orders only, oldest year first."""
    mod = _lic()
    if mod is None:
        import pytest
        pytest.skip('router deps unavailable')
    import time
    saved = dict(mod._SPEND_CACHE)
    try:
        mod._SPEND_CACHE.update({"ts": time.time(), "data": {}, "paid_by_id": {"DO1": 3.0, "DO2": 5.0},
                                 "paid_by_id_fy": {"DO1": {2025: 1.0, 2026: 2.0}, "DO2": {2026: 5.0},
                                                   "DO9": {2024: 99.0}}})
        assert mod._orders_by_year(["DO1", "DO2", "DO-unpaid"]) == [{"fy": 2025, "paid": 1.0}, {"fy": 2026, "paid": 7.0}]
        assert mod._orders_by_year([]) == []
        mod._SPEND_CACHE.update({"data": None})
        assert mod._orders_by_year(["DO1"]) is None, 'unloaded payments are "not yet", never an empty series'
    finally:
        mod._SPEND_CACHE.clear(); mod._SPEND_CACHE.update(saved)


def test_a_master_beyond_the_products_page_is_served_from_the_jobs_totals():
    """2026-10-17: any technology master's page, from master_paid_* (the api cannot hold
    every master's ~700,000 orders in memory)."""
    mod = _lic()
    if mod is None:
        import pytest
        pytest.skip('router deps unavailable')
    T = {'total': {'MA9X': {'paid': 90.0, 'orders_linked': 4}},
         'cb': {'MA9X': {'found': True, 'spent': 100.0, 'amount': 120.0}},
         'year': {'MA9X': [{'fy': 2025, 'paid': 40.0}, {'fy': 2026, 'paid': 50.0}]},
         'agency': {'MA9X': [{'agency': 'DOE', 'orders': 4, 'paid': 90.0}]},
         'payee': {'MA9X': [{'payee': 'SHI', 'orders': 4, 'paid': 90.0}]},
         'top': {'MA9X': [{'order_id': f'DO{i}', 'agency': 'DOE', 'payee': 'SHI', 'paid': 10.0, 'rank': i} for i in range(1, 5)]}}
    row = {'contract_id': 'MA9-X', 'title': 'Licences', 'vendor_name': 'V', 'agency': 'DOE', 'ceiling': 120.0,
           'source': 'checkbook', 'end_date': '06/30/2027'}
    m = mod._master_from_totals('MA9X', row, T, 2)
    assert m['status'] == 'measured' and m['paid_orders'] == 90.0 and m['cb_spent'] == 100.0
    assert m['orders_total'] == 4 and [o['order_id'] for o in m['orders']] == ['DO1', 'DO2'], 'the limit caps the list'
    assert m['by_year'] == [{'fy': 2025, 'paid': 40.0}, {'fy': 2026, 'paid': 50.0}]
    assert m['payees'][0]['payee'] == 'SHI' and m['authorized_limit'] == 120.0 and m['totals_from_job']
    T['total']['MA9X']['paid'] = 50.0
    assert mod._master_from_totals('MA9X', row, T, 2)['status'] == 'partial', 'below 80% of Checkbook'
    T['cb'] = {}
    assert mod._master_from_totals('MA9X', row, T, 2)['status'] == 'untraced', 'not in Checkbook: no verdict'



def test_a_master_with_no_orders_found_reads_not_tracked_never_zero():
    """10-18: 433 of 1,166 technology masters have no order found. No totals row means the
    master-orders endpoint must not build a "$0, partial" master from nothing."""
    src = io.open(os.path.join(ROOT, 'api', 'routers', 'licenses.py'), encoding='utf-8').read()
    body = src[src.index('async def master_orders('):src.index('@router.get("/reconcile")')]
    assert 'if row is not None and key in T["total"]:' in body
