"""The Positions and Employees tabs' figures (2026-10-26, the title page redesign):
/get/titles/{id}/positions-history and /get/titles/{id}/pay-spread, read with the title
rollup's own rules (build_title_rollups: _int, _rate, SALARIED_MIN, the newest period), so
a tab never states a different figure from the Overview.

Measured on prod 2026-10-26, Sanitation Worker (70112): 13 publications from 6,637
(Jun 30, 2020) to 6,970 (May 12, 2026), the newest in three units (6,606 + 264 + 100,
weighted mean $79,187, the rollup's positions_mean); 7,653 people on the 2025 Civil List,
4,392 of them at $92,093.
"""
import asyncio
import os
import re
import sys
from unittest.mock import AsyncMock, patch

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import main  # noqa: E402

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _code(fn):
    src = open(os.path.join(API, "main.py"), encoding="utf-8").read()
    i = src.index(fn)
    return src[i:src.index("\n@app.", i)]


@pytest.mark.asyncio
async def test_positions_history_is_every_publication_and_the_newest_by_unit(client):
    calls = []

    async def fake(sql, params=()):
        calls.append((sql, list(params)))
        if 'GROUP BY 1 ORDER BY 1' in sql:
            return {'rows': [{'publication': '20200630', 'positions': 6637, 'mean': 67523},
                             {'publication': '20260512', 'positions': 6970, 'mean': 79187}]}
        if 'max("PUBLICATION DATE")' in sql:
            return {'rows': [{'max': '20260512'}]}
        return {'rows': [{'agency': 'DEPARTMENT OF SANITATION', 'ua_code': '102', 'ua_name': 'CLEANING & COLLECTION',
                          'positions': 6606, 'min': 47752, 'mean': 79051, 'max': 95316}]}
    with patch.object(main, 'select', new=AsyncMock(side_effect=fake)), \
         patch('modules.agencyalias.resolve_many', new=AsyncMock(return_value={'DEPARTMENT OF SANITATION': 170010827})), \
         patch('modules.agencyalias.org_names', new=AsyncMock(return_value={170010827: 'Department of Sanitation'})):
        body = (await client.get('/get/titles/70112/positions-history')).json()
    assert body['available'] and [p['positions'] for p in body['publications']] == [6637, 6970]
    assert body['newest']['publication'] == '20260512'
    assert body['newest']['rows'][0]['org_name'] == 'Department of Sanitation'
    # The padded City code, as the tab's own table reads it; the newest is the whole schedule's.
    unit = [p for s, p in calls if 'GROUP BY 1, 2, 3' in s][0]
    assert unit == ['70112', '20260512']


def test_positions_history_reads_with_the_rollups_rules():
    fn = _code("async def get_title_positions_history(")
    assert "from build_title_rollups import _int, PS_PUB_SQL" in fn
    assert "sum({pos} * {mean}) / nullif(sum({pos}), 0)" in fn, "the mean is not weighted by positions"
    assert re.search(r"except asyncpg\.exceptions\.UndefinedTableError:\s+return \{'available': False", fn)


@pytest.mark.asyncio
async def test_the_pay_spread_bands_yearly_rates_and_keeps_hourly_ones_apart(client):
    rates = [44821.0] * 3 + [53187.0] * 4 + [92093.0] * 9 + [17.0, 18.0]   # two on an hourly rate

    async def fake(sql, params=()):
        if 'max("CALENDAR YEAR")' in sql:
            return {'rows': [{'max': '2025'}]}
        return {'rows': [{'r': r} for r in rates] + [{'r': None}]}
    with patch.object(main, 'select', new=AsyncMock(side_effect=fake)):
        body = (await client.get('/get/titles/70112/pay-spread')).json()
    assert body['year'] == '2025' and body['people'] == 18
    assert body['yearly']['count'] == 16 and body['other']['count'] == 2
    assert (body['other']['min'], body['other']['max']) == (17.0, 18.0)
    assert len(body['bands']) == 12 and sum(b['people'] for b in body['bands']) == 16
    assert body['bands'][0]['from'] == 44821 and body['bands'][-1]['to'] == 92093
    assert body['yearly']['at_max'] == 9 and body['yearly']['median'] == 92093.0


@pytest.mark.asyncio
async def test_a_title_nobody_holds_has_an_empty_spread_never_an_error(client):
    async def fake(sql, params=()):
        return {'rows': [{'max': '2025'}]} if 'max(' in sql else {'rows': []}
    with patch.object(main, 'select', new=AsyncMock(side_effect=fake)):
        body = (await client.get('/get/titles/00031/pay-spread')).json()
    assert body['available'] and body['people'] == 0 and body['bands'] == []
    assert body['yearly'] == {'count': 0} and body['other'] == {'count': 0}


def test_both_routes_come_before_the_generic_table_route():
    src = open(os.path.join(API, "main.py"), encoding="utf-8").read()
    generic = src.index("@app.get('/get/titles/{id}/{tbl}'")
    for route in ("positions-history", "pay-spread"):
        assert src.index(f"@app.get('/get/titles/{{id}}/{route}'") < generic, f"/{route} would be read as a table"


# ⚠⚠ The newest Civil List year is REMEMBERED (performance, 2026-10-31): CL_YEAR_SQL scans all
# 3.5M civillist rows (0.73s, a parallel scan) and the Employees tab asked it on every load.

def _year_counting_select(year='2025'):
    calls = {'year': 0}

    async def fake(sql, params=()):
        if 'max("CALENDAR YEAR")' in sql:
            calls['year'] += 1
            await asyncio.sleep(0.02)
            return {'rows': [{'max': year}]}
        return {'rows': [{'r': 50000.0}]}
    return fake, calls


@pytest.mark.asyncio
async def test_concurrent_pay_spreads_scan_for_the_year_once(client):
    main._CL_YEAR.update(year=None, at=0.0)
    fake, calls = _year_counting_select()
    with patch.object(main, 'select', new=AsyncMock(side_effect=fake)):
        bodies = await asyncio.gather(*(client.get(f'/get/titles/{c}/pay-spread')
                                        for c in ('70112', '10249', '95566', '22142', '12632', '00031')))
        again = (await client.get('/get/titles/70112/pay-spread')).json()
    assert all(b.json()['year'] == '2025' for b in bodies) and again['year'] == '2025'
    assert calls['year'] == 1, f"the 3.5M-row year scan ran {calls['year']} times for 7 loads"
    main._CL_YEAR.update(year=None, at=0.0)


@pytest.mark.asyncio
async def test_the_year_is_read_again_after_an_hour_and_an_empty_table_is_not_kept(client):
    fake, calls = _year_counting_select()
    with patch.object(main, 'select', new=AsyncMock(side_effect=fake)):
        main._CL_YEAR.update(year='2024', at=0.0)          # an hour and more ago
        assert (await client.get('/get/titles/70112/pay-spread')).json()['year'] == '2025'
    assert calls['year'] == 1
    fake, calls = _year_counting_select(year=None)
    main._CL_YEAR.update(year=None, at=0.0)
    with patch.object(main, 'select', new=AsyncMock(side_effect=fake)):
        await client.get('/get/titles/70112/pay-spread')
        await client.get('/get/titles/70112/pay-spread')
    assert calls['year'] == 2, "a missing year was remembered"
    main._CL_YEAR.update(year=None, at=0.0)
