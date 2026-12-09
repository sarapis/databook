"""The function trend (Products gap #3) reconciles with the awarded chart beside it.

`_function_by_year` splits AWARDED value by start year into functions. It uses the
same year rule as `_award_by_year` and the same function rule as
`_capability_rollup`, so for every year its stack plus `unassigned` equals the
awarded bar. A third count that disagreed with both would be the defect this
section has spent weeks removing.
"""

import os
import re
import time

import pytest

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
Y = int(time.strftime('%Y'))


def _rows():
    def r(fam, start_year, value):
        return {"family": fam, "start_date": f"07/01/{start_year}", "value": value}
    rows = []
    # seven real functions (so two fold), the abstention, and a family with no function
    for i, fam in enumerate(['A', 'B', 'C', 'D', 'E', 'F', 'G']):
        rows += [r(fam, Y - 2, 100.0 * (7 - i)), r(fam, Y - 1, 10.0 * (7 - i))]
    rows += [r('X', Y - 2, 55.0), r('Z', Y - 1, 33.0),
             r('A', Y, 999.0),            # the year in progress: left off
             r('A', Y - 40, 7.0),         # older than the window: dropped
             {"family": "A", "start_date": "", "value": 3.0}]   # no date
    return rows


def _classes():
    c = {fam: {"capability": f"cap-{fam.lower()}"} for fam in 'ABCDEFG'}
    c['X'] = {"capability": "other"}      # the classifier's abstention
    return c                              # 'Z' has no function at all


def _trend():
    import routers.licenses as L
    real = L._capability_labels
    L._capability_labels = lambda: {}
    try:
        return L, L._function_by_year(_rows(), _classes())
    finally:
        L._capability_labels = real


def test_each_years_stack_plus_unassigned_equals_the_awarded_bar():
    L, t = _trend()
    award = {y["label"]: y["value"] for y in L._award_by_year(_rows())["years"]}
    assert [y["label"] for y in t["years"]] == sorted(award) == [str(Y - 2), str(Y - 1)]
    for y in t["years"]:
        assert abs(sum(y["values"].values()) + y["unassigned"] - award[y["label"]]) < 1e-6, y
        assert abs(y["value"] - award[y["label"]]) < 1e-6


def test_top_functions_then_one_fold_then_the_abstention_never_merged():
    _, t = _trend()
    kinds = [(s["key"], s["kind"]) for s in t["series"]]
    assert kinds[:5] == [(f"cap-{f}", "function") for f in 'abcde']
    assert kinds[5] == ("__fold__", "fold") and t["series"][5]["label"] == "2 other functions"
    assert kinds[6] == ("other", "abstention")
    assert len(kinds) == 7


def test_rows_without_a_function_are_reported_not_stacked():
    _, t = _trend()
    assert t["unassigned"] == 33.0
    assert all("" not in y["values"] for y in t["years"])


def test_the_page_draws_it_as_awarded_with_the_shared_colour_rule():
    page = open(os.path.join(ROOT, 'app/resources/views/procurement/digital-reform-licenses.blade.php'),
                encoding='utf-8').read()
    assert "$lic['function_by_year']" in page and 'licFunctionTrendChart' in page
    card = page.split('id="function-trend"', 1)[1].split('</div>\n        @endif', 1)[0]
    assert 'Awarded value, not payments' in card
    assert "stacked: true" in page and 'DBChart.sliceOther' in page and 'DBChart.sliceUnknown' in page
    assert re.search(r"'fold' \? 'OTHER' : \(\$sr\['kind'\] === 'abstention' \? 'UNKNOWN'", card)


def test_products_page_degrades_when_the_licence_payload_is_unavailable():
    """⚠ #448 shipped a 500. The chart script read `$fbyOK`, which was set inside a
    section that renders only when the licence payload is available, so with the
    api down (CI's empty stack, or prod while the api warms after a restart) the
    page threw "Undefined variable $fbyOK" instead of saying it was unavailable.
    Every variable the scripts section reads must be set in the page's TOP @php
    block (which always runs) or passed by the controller."""
    page = open(os.path.join(ROOT, 'app/resources/views/procurement/digital-reform-licenses.blade.php'),
                encoding='utf-8').read()
    top = page[page.index('@php'):page.index('@endphp')]
    script = re.sub(r'\{\{--.*?--\}\}', '', page[page.index("@section('scripts')"):], flags=re.S)
    ctrl = open(os.path.join(ROOT, 'app/app/Http/Controllers/ProcurementController.php'), encoding='utf-8').read()
    fn = ctrl[ctrl.index('public function digitalReformLicenses('):]
    fn = fn[:fn.index("return view('procurement.digital-reform-licenses'")] + \
        fn[fn.index("return view('procurement.digital-reform-licenses'"):].split(']);', 1)[0]
    passed = set(re.findall(r"'(\w+)'\s*=>", fn.split("return view('procurement.digital-reform-licenses'", 1)[1]))
    used = set(re.findall(r'\$([A-Za-z_]\w*)', script))
    defined = set(re.findall(r'\$([A-Za-z_]\w*)\s*=', top))
    assert len(used) >= 5 and len(passed) >= 5, 'non-vacuity: the scan found almost nothing'
    missing = sorted(used - defined - passed)
    assert missing == [], f'the scripts read variables that are not always defined: {missing}'
