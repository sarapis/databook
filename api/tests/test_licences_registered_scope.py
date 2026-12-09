"""The Products page counts REGISTERED licence contracts only, and states the rest
(audit 2026-10-20 follow-up to M3, listed in #910).

The page said "Only registered contracts are counted", while its scope took every
contract id from `contracts`: 51 licence contracts whose every PASSPort record is In
Progress, Pending … or Draft (no Registered record at all; money nulled by #607) were
counted among the licence contracts, the families and the agencies. They now leave the
scope in `licenses._load`, through `masterfigures.sql_registered` (the predicate the
masters page uses for M3), and the payload states them as `summary.in_approval`,
sliced to an agency tab like every other figure. The weekly
`site_consistency.the_products_page_counts_registered_licences_and_states_the_rest`
compares the count with PASSPort on prod.
"""
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))


def _read(rel):
    with io.open(os.path.join(ROOT, rel), encoding='utf-8') as fh:
        return fh.read()


def _fn(src, head, nxt):
    i = src.index(head)
    return src[i:src.index(nxt, i + len(head))]


LIC = _read('api/routers/licenses.py')


def test_the_loader_filters_on_passports_status_and_keeps_the_rest_apart():
    load = _fn(LIC, 'async def _load():', '\nasync def ')
    assert 'masterfigures.sql_registered("c")' in load, 'the scope no longer filters on PASSPort status'
    assert re.search(r'rows = \[r for r in rows if r\.pop\("registered", False\)\]', load)
    assert re.search(r'in_approval = \[.*for r in rows if not r\.get\("registered"\)\]', load, re.S), \
        'the in-approval contracts are dropped, not kept apart'
    assert '"in_approval": in_approval' in load
    # The status the predicate reads is selected by the deduped CTE.
    contracts = LIC[LIC.index('_CONTRACTS = """'):]
    assert ' status\n    FROM contracts' in contracts[:contracts.index('"""', 20)]


def test_the_payload_states_them_on_the_same_agency_slice():
    body = _fn(LIC, 'async def licenses(org: int = 0):', '\ndef _paid_ids(')
    assert 'ia_rows = data.get("in_approval") or []' in body
    assert 'ia_rows = await _agency_rows(ia_rows, org) or []' in body, 'an agency tab would state the citywide count'
    assert '"in_approval": _in_approval_summary(ia_rows)' in body


def test_the_summary_counts_and_names_the_statuses():
    ns = {}
    exec(_fn(LIC, 'def _in_approval_summary(ia_rows):', '\n\n\n'), ns)
    rows = [{"status": "In Progress"}, {"status": "Draft"}, {"status": "In Progress"}]
    assert ns['_in_approval_summary'](rows) == {
        "contracts": 3,
        "by_status": [{"status": "In Progress", "contracts": 2}, {"status": "Draft", "contracts": 1}]}
    assert ns['_in_approval_summary']([]) == {"contracts": 0, "by_status": []}


def test_the_page_states_them_beside_both_claims_and_on_the_tile():
    v = _read('app/resources/views/procurement/digital-reform-licenses.blade.php')
    code = re.sub(r'\{\{--.*?--\}\}', '', v, flags=re.S)
    assert "$inAppr = (int) (($sum['in_approval'] ?? [])['contracts'] ?? 0);" in code
    assert 'Only registered contracts are counted here. {{ $inApprNote }}' in code
    assert '<strong>Only registered contracts are counted.</strong> {{ $inApprNote }}' in code
    assert "' in approval, not counted'" in code, 'the tile no longer states them'


def test_the_weekly_check_compares_with_passport():
    sc = _read('api/site_consistency.py')
    assert 'def the_products_page_counts_registered_licences_and_states_the_rest' in sc
    assert "c.status IS DISTINCT FROM 'Registered'" in sc
    assert 'def the_storys_licence_count_is_the_products_count' in sc
