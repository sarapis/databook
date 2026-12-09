"""Products states paid, committed and registered amount — three figures, never summed.

A master agreement's figure (MA/MMA, modules/contractkind) is its REGISTERED AMOUNT:
the most agencies may buy through it, on their own orders under other ids. It is
neither spend nor money on top of committed. Measured on prod 2026-09-29: 29
masters, $727M, 0 payments under their own ids; summed into `value` they made
Microsoft the #1 product at $643.6M on $8.9M committed, and the Data page's
"bought as data" $116.6M on $44.7M committed (owner decision, same day: rank by
committed, state the limit beside it, call it "registered amount").
"""
import importlib.util
import io
import os
import re
import sys

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
API = os.path.join(ROOT, 'api')
VIEWS = os.path.join(ROOT, 'app', 'resources', 'views')
SRC = io.open(os.path.join(API, 'routers', 'licenses.py'), encoding='utf-8').read()
CODE = '\n'.join(l for l in SRC.split('\n') if not l.lstrip().startswith('#'))

PRODUCTS_VIEWS = [
    'procurement/digital-reform-licenses.blade.php',
    'procurement/digital-reform-license-family.blade.php',
    'procurement/digital-reform-license-capability.blade.php',
    'procurement/digital-reform-data.blade.php',
    'procurement/partials/open-source-alternatives.blade.php',
]


def _lic():
    """The real router by path, with the REAL contractkind injected: conftest mocks
    the `modules` package, and a mocked is_master() is truthy for every row."""
    for pth in (API, os.path.join(API, 'modules')):
        if pth not in sys.path:
            sys.path.insert(0, pth)
    spec = importlib.util.spec_from_file_location('_lic_money', os.path.join(API, 'routers/licenses.py'))
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except Exception:                      # heavy deps absent in the unit env
        return None
    ck_spec = importlib.util.spec_from_file_location('_ck_money', os.path.join(API, 'modules/contractkind.py'))
    ck = importlib.util.module_from_spec(ck_spec)
    ck_spec.loader.exec_module(ck)
    mod.contractkind = ck
    return mod


def _row(cid, amount, family='Microsoft', nid=None):
    is_m = cid.upper().startswith(('MA', 'MMA'))
    return {'contract_id': cid, 'normalized_contract_id': nid or cid.replace('-', ''),
            'family': family, 'agency': 'OTI', 'vendor_name': 'V', 'product': 'P',
            'amount': amount, 'is_master': is_m,
            'value': 0.0 if is_m else amount, 'authorized_limit': amount if is_m else 0.0,
            'expiring': False, 'no_competition': False, 'start_date': '', 'end_date': ''}


def test_the_row_rule_zeroes_committed_on_a_master_and_carries_its_limit_apart():
    assert 'd["is_master"] = contractkind.is_master(d.get("contract_id"))' in CODE
    assert 'd["value"] = 0.0 if d["is_master"] else d["amount"]' in CODE
    assert 'd["authorized_limit"] = d["amount"] if d["is_master"] else 0.0' in CODE


def test_a_family_ranks_on_committed_and_states_the_limit_and_paid_apart():
    mod = _lic()
    if mod is None:
        import pytest
        pytest.skip('router deps unavailable in this environment')
    rows = [_row('MMA1-858-20231234', 634.7e6), _row('20226000061', 8.9e6),
            _row('20236000001', 112.5e6, family='Axon')]
    mod._SPEND_CACHE.update({"ts": 0.0, "data": None, "paid_by_id": None})
    fam = mod._agg(rows, 'family')
    ms = fam['Microsoft']
    assert ms['value'] == 8.9e6, 'a master agreement limit was summed into committed money'
    assert ms['authorized_limit'] == 634.7e6 and ms['masters'] == 1
    assert ms['paid'] is None, 'payments that have not loaded must read as not loaded, never $0'
    assert sorted(fam.values(), key=lambda a: -a['value'])[0]['key'] == 'Axon'

    import time
    mod._SPEND_CACHE.update({"ts": time.time(), "data": {"available": True},
                             "paid_by_id": {'20226000061': 10.7e6, '20236000001': 64.3e6}})
    try:
        fam = mod._agg(rows, 'family')
        assert fam['Microsoft']['paid'] == 10.7e6 and fam['Microsoft']['paid_contracts'] == 1
        # ⚠ A family holding a master has no measurable paid figure; Axon does.
        assert fam['Microsoft']['paid_complete'] is False and fam['Axon']['paid_complete'] is True
        money = mod._money(rows)
        assert money['committed'] == 121.4e6 and money['authorized_limit'] == 634.7e6
        assert money['paid_complete'] is False and money['paid'] == 75.0e6 and money['paid_contracts'] == 2
    finally:
        mod._SPEND_CACHE.update({"ts": 0.0, "data": None, "paid_by_id": None})


def test_the_per_id_payment_map_never_rides_in_the_served_series():
    assert '_SPEND_CACHE["paid_by_id"] = out.pop("_paid_by_id", None)' in CODE


def test_a_payload_is_not_cached_while_payments_are_loading():
    tail = CODE[CODE.index('if payload["summary"]["money"]["paid"] is None:'):]
    tail = tail[:tail.index('return payload')]
    assert 'await _spend_by_year(data["rows"])' in tail
    assert tail.index('_CACHE[ckey]') > tail.index('elif'), 'a loading payload would be cached for 6h'


def _visible(src):
    src = re.sub(r'\{\{--.*?--\}\}', ' ', src, flags=re.S)
    src = re.sub(r'@php.*?@endphp', ' ', src, flags=re.S)
    return '\n'.join(l for l in src.split('\n') if not l.strip().startswith('//'))


def test_no_products_view_shows_a_reader_the_word_ceiling():
    offenders = []
    for name in PRODUCTS_VIEWS:
        for i, line in enumerate(_visible(io.open(os.path.join(VIEWS, name), encoding='utf-8').read()).split('\n'), 1):
            # a payload KEY named expiring_ceiling is data, not words on the page
            text = re.sub(r"\['[a-z_]*ceiling[a-z_]*'\]|\bexpiring_ceiling\b|\['ceiling'\]", '', line)
            if re.search(r'\bceiling', text, re.I):
                offenders.append(f'{name}:{i}: {line.strip()[:120]}')
    assert not offenders, 'say "registered amount" (App\\Custom\\AuthorizedLimit):\n  ' + '\n  '.join(offenders)


def test_no_products_table_heads_a_committed_figure_plain_value():
    offenders = [name for name in PRODUCTS_VIEWS
                 if re.search(r'<th[^>]*>\s*(Value|Current value|Total value)\s*</th>',
                              io.open(os.path.join(VIEWS, name), encoding='utf-8').read())]
    assert not offenders, f'a column of committed money is headed "Value": {offenders}'


def test_every_paid_figure_is_shown_and_flagged_through_paidcell():
    """Owner rule 2026-09-30: always show Paid when there is a number, and flag it
    when it is known or suspected to be incomplete. Every Paid figure goes through
    AuthorizedLimit::paidCell, and there is no "Not measurable" state any more."""
    # The two-route panel (owner, 2026-09-30): on the family page directly, and on
    # the Products page as the Products book's middle card.
    for name in ('procurement/digital-reform-license-family.blade.php',
                 'procurement/partials/products-book.blade.php'):
        src = io.open(os.path.join(VIEWS, name), encoding='utf-8').read()
        assert "@include('procurement.partials.money-routes'" in src, f'{name}: the two-route panel is gone'
    for name in ('procurement/digital-reform-licenses.blade.php',
                 'procurement/partials/money-routes.blade.php',
                 'org_digital_services.blade.php'):
        src = io.open(os.path.join(VIEWS, name), encoding='utf-8').read()
        assert 'paidCell' in src, f'{name}: a Paid figure bypasses paidCell'
        # the flag renders through the one icon owner (its words in the hover, owner 2026-09-30)
        assert 'flagIcon(' in src, f'{name}: an incomplete Paid is no longer flagged'
        assert not re.search(r"\{\{\s*\$\w*[Pp]aid\s*\?\?\s*'…'", src), f'{name}: a bare paid sum is printed'
        visible = re.sub(r'\{\{--.*?--\}\}', '', src, flags=re.S)
        assert 'Not measurable' not in visible, f'{name}: "Not measurable" is back; show the number and flag it'
    helper = io.open(os.path.join(ROOT, 'app', 'app', 'Custom', 'AuthorizedLimit.php'), encoding='utf-8').read()
    assert "'unmeasurable'" not in helper and 'NOT_MEASURABLE' not in helper


def test_every_traced_order_counts_and_the_gap_is_stated():
    """Owner rule 2026-09-30: always show Paid and state the gap. The Citywide
    Microsoft ELA's orders reconcile (98% of Checkbook's $371.9M); Gartner's 2019
    agreement traced $0.4M of Checkbook's $15.9M: its $0.4M COUNTS, and the $15.5M
    gap is stated. A master missing from Checkbook is counted by its limit."""
    mod = _lic()
    if mod is None:
        import pytest
        pytest.skip('router deps unavailable in this environment')
    import time
    rows = [_row('MA185820268802305', 573.8e6, nid='MA185820268802305'),
            _row('20226000061', 8.9e6),
            _row('MMA185720196201381', 17.5e6, family='Gartner', nid='MMA185720196201381')]
    saved = dict(mod._MASTER_ORDERS)
    mod._MASTER_ORDERS.update({"available": True,
        "children": {'MA185820268802305': ['DO185820262006811', 'DO185820262000001'],
                     'MMA185720196201381': ['DO185720200000001']},
        "cb": {'MA185820268802305': {"found": True, "spent": 371.9e6},
               'MMA185720196201381': {"found": True, "spent": 15.9e6}}})
    mod._SPEND_CACHE.update({"ts": time.time(), "data": {"available": True}, "paid_by_id": {
        'DO185820262006811': 327.5e6, 'DO185820262000001': 40.5e6, '20226000061': 10.7e6,
        'DO185720200000001': 0.4e6}})
    try:
        fam = mod._agg(rows, 'family')
        ms, g = fam['Microsoft'], fam['Gartner']
        assert ms['paid_complete'] is True and ms['masters_measured'] == 1
        assert ms['paid'] == 10.7e6 + 368.0e6 and ms['paid_via_masters'] == 368.0e6
        assert ms['cb_master_spent'] == 371.9e6 and ms['master_orders'] == 2
        assert g['paid_complete'] is False and g['masters_partial'] == 1
        assert g['paid'] == 0.4e6, 'a partly traced master must still count what was traced'
        assert abs(g['paid_gap'] - 15.5e6) < 1, 'the known gap must be stated'
        money = mod._money(rows)
        assert money['paid_complete'] is False and money['paid'] == 10.7e6 + 368.0e6 + 0.4e6
        # no map (the job never ran): every master counts as missing, with its limit
        mod._MASTER_ORDERS.update({"available": False, "children": {}, "cb": {}})
        m2 = mod._agg(rows, 'family')['Microsoft']
        assert m2['paid_complete'] is False and m2['masters_missing'] == 1 and m2['missing_limit'] == 573.8e6
        assert m2['paid'] == 10.7e6, 'with no map, Paid is what the own ids were paid'
    finally:
        mod._MASTER_ORDERS.clear(); mod._MASTER_ORDERS.update(saved)
        mod._SPEND_CACHE.update({"ts": 0.0, "data": None, "paid_by_id": None})


def test_a_zero_passport_limit_takes_checkbooks_amount_and_says_so():
    """Owner decision 2026-09-29: PASSPort lists the previous Microsoft ELA at $0,
    Checkbook at $357.3M — the registered amount is Checkbook's, labelled."""
    mod = _lic()
    if mod is None:
        import pytest
        pytest.skip('router deps unavailable in this environment')
    saved = dict(mod._MASTER_ORDERS)
    rows = [_row('MA185820211200826', 0.0, nid='MA185820211200826'),
            _row('MA185820268802305', 573.8e6, nid='MA185820268802305'),
            _row('MA112820258806326', 0.0, nid='MA112820258806326')]
    mod._MASTER_ORDERS.update({"available": True, "children": {}, "cb": {
        'MA185820211200826': {"found": True, "spent": 453.2e6, "amount": 357.3e6},
        'MA185820268802305': {"found": True, "spent": 371.9e6, "amount": 999.0e6},
        'MA112820258806326': {"found": False, "spent": None, "amount": None}}})
    try:
        mod._limits_from_checkbook(rows)
        old, cur, gone = rows
        assert old['authorized_limit'] == 357.3e6 and old['amount'] == 357.3e6
        assert old['limit_source'] == 'checkbook'
        assert cur['authorized_limit'] == 573.8e6 and cur['limit_source'] == 'passport', \
            'a non-zero PASSPort figure must never be overridden'
        assert gone['authorized_limit'] == 0.0 and gone['limit_source'] == 'passport'
        assert old['value'] == 0.0, 'a limit never becomes committed money'
    finally:
        mod._MASTER_ORDERS.clear(); mod._MASTER_ORDERS.update(saved)


def test_the_job_stores_null_never_an_empty_parent():
    job = io.open(os.path.join(API, 'refresh_master_orders.py'), encoding='utf-8').read()
    assert 'parent = None if not parent or parent.strip() in ("-", "") else _norm(parent)' in job


def test_the_two_routes_pair_each_paid_with_its_own_yardstick():
    """Owner 2026-09-30: Microsoft read Paid $880.9M beside Committed $8.9M — both routes
    against one route. Now `paid_own` pairs with committed, `paid_via_masters` with the
    registered amount, and a year's payments cover both routes."""
    mod = _lic()
    if mod is None:
        import pytest
        pytest.skip('router deps unavailable in this environment')
    import time
    rows = [_row('MA185820268802305', 573.8e6, nid='MA185820268802305'), _row('20226000061', 8.9e6)]
    saved = dict(mod._MASTER_ORDERS)
    mod._MASTER_ORDERS.update({"available": True, "children": {'MA185820268802305': ['DO185820262006811']},
                               "order_agency": {'DO185820262006811': 'Police Department'},
                               "cb": {'MA185820268802305': {"found": True, "spent": 327.5e6, "amount": 573.8e6}}})
    mod._SPEND_CACHE.update({"ts": time.time(), "data": {"available": True},
                             "paid_by_id": {'DO185820262006811': 327.5e6, '20226000061': 10.7e6},
                             "paid_last_fy": {"fy": 2026, "by_id": {'DO185820262006811': 327.5e6, '20226000061': 1.0e6}}})
    try:
        m = mod._money(rows)
        assert m['paid_own'] == 10.7e6 and m['committed'] == 8.9e6
        assert m['paid_via_masters'] == 327.5e6 and m['authorized_limit'] == 573.8e6
        assert m['paid'] == 338.2e6 and m['last_fy'] == 2026 and m['paid_last_fy'] == 328.5e6
        own, via = mod._row_paid(rows[0], mod._paid_by_id())
        assert (own, via) == (0.0, 327.5e6), 'a master row carries what its orders were paid'
    finally:
        mod._MASTER_ORDERS.clear(); mod._MASTER_ORDERS.update(saved)
        mod._SPEND_CACHE.update({"ts": 0.0, "data": None, "paid_by_id": None, "paid_last_fy": None})


def test_the_family_mix_and_its_buyers_are_weighed_by_what_was_paid():
    src = CODE[CODE.index('async def family('):]
    src = src[:src.index('\n@router', 10)]
    assert 'licenseclass.mix(rows, prod_classes, data.get("classes") or {},\n                                           value_of=weigh)' in src, \
        'the family mix must weigh by paid: by committed the ELA counted as $0 and Microsoft read "support"'
    assert '_MASTER_ORDERS.get("order_agency", {}).get(o)' in src, \
        "an order's paid must be credited to the agency that PLACED it, not the master's holder"


def test_the_two_route_panel_never_adds_committed_to_an_authorized_limit():
    panel = io.open(os.path.join(VIEWS, 'procurement/partials/money-routes.blade.php'), encoding='utf-8').read()
    assert 'Through master agreements' in panel and 'Ordinary contracts' in panel
    assert "$mrVia / $mrLimit" in panel, 'the master row must be read against its registered amount'
    code = re.sub(r'\{\{--.*?--\}\}', '', panel, flags=re.S)
    assert not re.search(r"committed'\]\s*\?\?\s*0\)\s*\+|\$mrLimit\s*\+|\+\s*\$mrLimit", code), \
        'committed money and a registered amount are never added'


def test_the_product_spend_per_year_stacks_both_routes_and_leaves_the_year_in_progress_undrawn():
    """Owner, 2026-09-30: a Spend per year chart on the product page, both routes by
    City fiscal year. Full years only; the year in progress is reported, not drawn;
    a year with nothing paid inside the run is a zero bar, never a missing one."""
    mod = _lic()
    if mod is None:
        import pytest
        pytest.skip('router deps unavailable in this environment')
    import time
    cur = mod._fy_of(time.strftime("%Y-%m-%d"))
    rows = [_row('MA185820268802305', 573.8e6, nid='MA185820268802305'), _row('20226000061', 8.9e6)]
    saved_mo, saved_sc = dict(mod._MASTER_ORDERS), dict(mod._SPEND_CACHE)
    try:
        mod._MASTER_ORDERS.update({"available": True, "children": {'MA185820268802305': ['DO1', 'DO2']}, "cb": {}})
        mod._SPEND_CACHE.update({"ts": time.time(), "data": {"available": True}, "paid_by_id": {},
                                 "paid_by_id_fy": {'20226000061': {cur - 4: 1.0e6, cur - 1: 2.0e6},
                                                   'DO1': {cur - 2: 300e6, cur - 1: 80e6},
                                                   'DO2': {cur - 1: 4e6, cur: 29e6},
                                                   'UNRELATED': {cur - 1: 9e9}}})
        s = mod._family_spend_by_year(rows)
        assert [y["fy"] for y in s["years"]] == [cur - 4, cur - 3, cur - 2, cur - 1]
        by = {y["fy"]: y for y in s["years"]}
        assert by[cur - 3]["paid"] == 0.0, 'a gap year is a zero bar'
        assert by[cur - 1] == {"fy": cur - 1, "label": f"FY{cur - 1}", "own": 2.0e6, "orders": 84e6, "paid": 86e6}
        assert s["partial"]["fy"] == cur and s["partial"]["orders"] == 29e6
        assert s["since"] == cur - 2
        mod._SPEND_CACHE["ts"] = 0.0
        assert mod._family_spend_by_year(rows) is None, 'loading is None, never an empty chart'
    finally:
        mod._MASTER_ORDERS.clear(); mod._MASTER_ORDERS.update(saved_mo)
        mod._SPEND_CACHE.clear(); mod._SPEND_CACHE.update(saved_sc)
