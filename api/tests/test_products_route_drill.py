"""The "Value by procurement route" pie and the list each slice opens count the SAME contracts.

⚠⚠ THE DEFECT (measured on prod 2026-09-25). The pie counts LICENCE contracts
(`/oce/licenses` by_method), but each slice linked to the Contracts page's
`contract_method` filter, which lists every tech contract with that method:

    MWBE Non Competitive Small Purchase   pie   735 contracts   link 2,157
    Intergovernmental GSA                 pie   211             link   518
    Renewal                               pie    99             link   268

The slice now opens the Products drill-down (`/oce/licenses/contracts?method=`),
filtered by the key the pie itself groups on, and an agency tab adds `org`.
"""

import os
import re

import pytest

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))


def _read(rel):
    return open(os.path.join(ROOT, rel), encoding='utf-8').read()


def _rows():
    def r(agency, method, value, family='F'):
        return {"agency": agency, "procurement_method": method, "value": value, "family": family,
                "product": family, "slug": "f", "expiring": False, "no_competition": False,
                "vendor_id": None, "vendor_name": "V", "start_date": "07/01/2024",
                "end_date": "06/30/2027"}
    # ⚠ Checkbook's spellings ride along (2026-10-20, audit P5): "RENEWAL OF CONTRACT"
    # and "SOLE SOURCE" are the same routes, so they are the same slices and the same
    # drill-downs, through modules/procmethod.
    return [r('DOT', 'Renewal', 100.0), r('DOT', 'Renewal', 50.0), r('OTI', 'Renewal', 7.0),
            r('OTI', 'Sole Source', 30.0), r('DOT', None, 5.0), r('OTI', '', 2.0),
            r('OTI', 'RENEWAL OF CONTRACT', 3.0), r('OTI', 'SOLE SOURCE', 4.0)]


async def _drill(**kw):
    import routers.licenses as L

    async def fake_load():
        return {"available": True, "rows": _rows(), "classes": {}, "product_classes": {}}

    async def fake_agency_rows(rows, org):
        # the tab's own slicing, stubbed: org 1 is DOT, anything else out of scope
        return [x for x in rows if x["agency"] == 'DOT'] if org == 1 else None

    real = (L._load, L._agency_rows)
    L._load, L._agency_rows = fake_load, fake_agency_rows
    try:
        return await L.contracts(**{"family": "", "agency": "", "expiring": "",
                                    "purchase_class": "", "method": "", "org": 0,
                                    "sort": "value", "limit": 200, **kw})
    finally:
        L._load, L._agency_rows = real


@pytest.mark.asyncio
async def test_every_route_slice_closes_on_its_own_drill_down():
    import routers.licenses as L
    slices = L._agg(_rows(), "procurement_method")     # what by_method is built from
    assert set(slices) == {'Renewal', 'Sole Source', '(unknown)'}, 'the fixture no longer covers a missing method'
    for key, s in slices.items():
        d = await _drill(method=key)
        assert d["total"] == s["contracts"], (key, d["total"], s["contracts"])
        assert abs(d["value"] - s["value"]) < 0.01, (key, d["value"], s["value"])
        assert d["method"] == key
    assert slices['Renewal']['contracts'] == 4 and slices['Sole Source']['contracts'] == 2, \
        'a route split by its spelling again (audit P5)'
    # An old link carrying the raw Checkbook spelling still lands on the whole route.
    assert (await _drill(method='RENEWAL OF CONTRACT'))["total"] == 4


@pytest.mark.asyncio
async def test_an_agency_tab_slice_stays_on_that_agency():
    dot_only = [x for x in _rows() if x["agency"] == 'DOT']
    import routers.licenses as L
    want = L._agg(dot_only, "procurement_method")["Renewal"]
    d = await _drill(method='Renewal', org=1)
    assert (d["total"], d["value"]) == (want["contracts"], want["value"]) == (2, 150.0)
    assert (await _drill(method='Renewal', org=99))["available"] is False


def test_the_route_pie_links_to_the_products_drill_not_the_contracts_page():
    part = _read('app/resources/views/procurement/partials/products-book.blade.php')
    link = re.search(r"SliceLinks::links\(\$pb\['route'\],\s*'([^']+)',\s*'([^']+)',\s*'([^']*)'", part)
    assert link, "the route pie's links no longer go through SliceLinks"
    assert link.groups() == ('research.digital-reform.products', 'method', 'family-detail'), link.groups()
    assert 'contract_method' not in part


def test_the_agency_tab_passes_its_org_and_the_page_forwards_it():
    tab = _read('app/resources/views/org_digital_services.blade.php')
    assert re.search(r"products-book',\s*\[[^\]]*'bookOrg'\s*=>\s*\$id", tab)
    ctrl = _read('app/app/Http/Controllers/ProcurementController.php')
    assert "'&method=' . urlencode($method)" in ctrl and "'&org=' . $org" in ctrl
