"""`/oce/agency/procurement`: the org profile's Procurement tab, and what the chat's
get_contract_stats(agency=) reads (procurement plan P1.1, 2026-10-08).

Until then it counted AMENDMENT rows, summed every row's award with master authorized
limits and unregistered rows in, under "Total Value", and read one spelling of the asked
name only: SBS read $12,462.8M for $2,112.4M committed (local copy, 2026-10-08), DCAS
half its contracts, and OTI's org page nothing (its contracts are filed as DoITT).
"""
import asyncio
import importlib.util
import inspect
import os
from unittest.mock import AsyncMock, patch

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))

AGENCY_STRINGS = ['DCASDIVISION OF MUNICIPAL SUPPLY SERVICE', 'DEPARTMENT OF CITYWIDE ADMINISTRATIVE SERVICES',
                  'DEPARTMENT OF INFORMATION TECHNOLOGY AND TELECOMMUNICATIONS',
                  'DEPARTMENT OF HEALTH AND MENTAL HYGIENE', 'HEALTH AND HOSPITALS CORPORATION']
ORGS = {'DCASDIVISION OF MUNICIPAL SUPPLY SERVICE': 170010856,
        'DEPARTMENT OF CITYWIDE ADMINISTRATIVE SERVICES': 170010856,
        'DEPARTMENT OF INFORMATION TECHNOLOGY AND TELECOMMUNICATIONS': 170010858,
        'DEPARTMENT OF HEALTH AND MENTAL HYGIENE': 170010001}


def _real(name):
    # conftest replaces the `modules` package with a MagicMock: load the real one by path.
    spec = importlib.util.spec_from_file_location(f'{name}_for_agency_endpoint', os.path.join(API, 'modules', f'{name}.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run(coro):
    return asyncio.run(coro)


def _oce():
    from routers import oce
    return oce


def test_the_agency_endpoint_covers_every_spelling_of_one_org_and_never_merges_unresolved():
    oce = _oce()
    rows = [{'agency': a} for a in AGENCY_STRINGS]
    known = {**ORGS, 'Department of Citywide Administrative Services': 170010856}

    async def resolve(names):
        return {n.strip(): known[n.strip()] for n in names if n.strip() in known}

    with patch.object(oce.PostgresModelAsync, 'select_safe', new=AsyncMock(return_value=rows)), \
         patch.object(oce, '_resolve_org_ids', new=resolve), \
         patch.object(oce, 'agencyalias', _real('agencyalias')):
        oid, spell = _run(oce._agency_spellings('Department of Citywide Administrative Services'))
        assert oid == 170010856 and spell == AGENCY_STRINGS[:2]
        oid, spell = _run(oce._agency_spellings('health and hospitals corporation'))
        assert oid is None and spell == ['HEALTH AND HOSPITALS CORPORATION']
        assert _run(oce._agency_spellings('Nowhere')) == (None, [])


def test_the_agency_endpoint_serves_committed_and_never_a_sum_of_amendment_rows_or_limits():
    """The page's "Total Value" was SUM(award_amount) over AMENDMENT rows, limits and
    unregistered rows in (SBS $12,462.8M for $2,112.4M committed, local copy 2026-10-08)."""
    oce = _oce()
    src = inspect.getsource(oce.get_agency_procurement)
    code = '\n'.join(l for l in src.splitlines() if not l.strip().startswith('#'))
    assert 'SUM(award_amount)' not in code.replace('sum(', 'SUM(') and 'SUM(c.award_amount)' not in code
    assert 'contractgrain.current_sql(' in code and 'contractkind.sql_is_master(' in code

    async def select(sql, params=None):
        if 'SELECT DISTINCT agency FROM contracts' in sql:
            return [{'agency': 'DEPARTMENT OF HOMELESS SERVICES'}]
        if 'AS committed_count' in sql:
            return [{'count': 1059, 'committed_count': 1058, 'committed': 34_285_572_707.26, 'ceiling_count': 1,
                     'ceiling': 7_776_319.0, 'in_approval_count': 91, 'in_approval': 4_173_720_015.36}]
        if 'GROUP BY c.vendor_name' in sql:
            return [{'name': 'Westhab, Inc.', 'contract_count': 31, 'total_value': 2_848_843_071.0,
                     'ceiling': 0, 'ceiling_count': 0}]
        if 'COUNT(*) as count FROM solicitations' in sql or 'COUNT(DISTINCT vendor_name)' in sql:
            return [{'count': 5}]
        return []

    real = {n: _real(n) for n in ('contractgrain', 'contractkind', 'contractterm', 'vendorids', 'agencyalias')}
    with patch.object(oce.PostgresModelAsync, 'select_safe', new=AsyncMock(side_effect=select)), \
         patch.object(oce, '_resolve_org_ids', new=AsyncMock(return_value={})), \
         patch.object(oce, '_dr_cache_get', new=lambda k: None), patch.object(oce, '_dr_cache_set', new=lambda k, v: None), \
         patch.multiple(oce, **real), \
         patch.object(real['vendorids'], 'unique_map', new=AsyncMock(return_value={'westhab, inc.': '1652282'})):
        d = _run(oce.get_agency_procurement('DEPARTMENT OF HOMELESS SERVICES'))
    st = d['stats']
    assert st['total_value'] == st['committed'] == 34_285_572_707.26
    assert st['ceiling'] == 7_776_319.0 and st['in_approval'] == 4_173_720_015.36 and st['contracts'] == 1059
    assert d['agency']['spellings'] == ['DEPARTMENT OF HOMELESS SERVICES']
    assert d['vendors'][0]['vendor_id'] == '1652282' and d['vendors'][0]['ceiling'] == 0.0
