"""A title's pay spread AT ONE AGENCY (`/get/titles/{code}/pay-spread?org=`, WHERE-I-WORK-PLAN
§3.1 and step 2 of §6), under the owner's minimum cell rule (§9 Q4, recommendation taken
2026-12-02): under 10 salaried people no figure is returned, and bands are merged so none holds
1-4 people. The band logic is modules/payspread, loaded by path (conftest mocks `modules`).
"""
import importlib.util
import os
import sys
from unittest.mock import AsyncMock, patch

import pytest

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, API)

import main  # noqa: E402

_spec = importlib.util.spec_from_file_location("payspread_real", os.path.join(API, "modules", "payspread.py"))
ps = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ps)


def _b(*counts):
    return [{'from': i * 10, 'to': (i + 1) * 10, 'people': c} for i, c in enumerate(counts)]


# --- the pure band rule ---------------------------------------------------------------------

def test_no_merged_band_holds_one_to_four_people_and_none_are_lost():
    cases = [(3, 0, 0, 50), (1, 1, 1, 1, 1, 1, 1, 1, 1, 1), (20, 2, 0, 0, 0, 30), (4, 40, 4),
             (0, 0, 7, 0, 3, 0, 0), (5, 0, 0, 0, 5), (12, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 15)]
    for counts in cases:
        out = ps.merge_small(_b(*counts))
        assert all(b['people'] == 0 or b['people'] >= 5 for b in out), (counts, out)
        assert sum(b['people'] for b in out) == sum(counts)
        # Contiguous: each band starts where the last ended, over the whole original range.
        assert out[0]['from'] == 0 and out[-1]['to'] == 10 * len(counts)
        assert all(a['to'] == b['from'] for a, b in zip(out, out[1:]))


def test_an_empty_band_away_from_a_merge_stays_so_the_gap_shows():
    # Police Officer's two humps (§3.1): nothing between them, and the gap is the finding.
    out = ps.merge_small(_b(60, 3, 0, 0, 0, 0, 0, 0, 0, 0, 0, 70))
    assert [b['people'] for b in out] == [63] + [0] * 9 + [70]


def test_a_small_band_joins_its_nearest_neighbour_then_the_smaller():
    assert [b['people'] for b in ps.merge_small(_b(50, 0, 2, 9))] == [50, 0, 11]   # 9 is nearer
    assert [b['people'] for b in ps.merge_small(_b(50, 2, 9))] == [50, 11]         # as near: smaller
    assert ps.merge_small(_b(5, 0, 6)) == _b(5, 0, 6), "a table with no small band changes"


def test_under_ten_salaried_people_returns_no_figure_at_all():
    for n in range(0, 10):
        got = ps.at_agency([50000.0 + i for i in range(n)], [20.0] * 30, n + 30)
        assert got == {'available': False, 'reason': 'fewer than 10 people'}, n
    assert ps.at_agency([50000.0] * 10, [], 10)['available'] is True


def test_small_counts_beside_the_bands_are_withheld_too():
    yearly = sorted([50000.0] * 20 + [90000.0] * 3)          # three at the top rate
    got = ps.at_agency(yearly, [17.0, 18.0], 25)              # two hourly people
    assert got['yearly']['at_max'] is None, "three people at the top rate is a small cell"
    assert got['other'] == {'count': None, 'withheld': 'fewer than 10 people'}
    assert got['people'] is None, "people minus the yearly count would give the hidden count"
    assert all(b['people'] == 0 or b['people'] >= 5 for b in got['bands']) and got['merged']


# --- the endpoint ---------------------------------------------------------------------------

DOT = 170010101


def _fake(rows):
    calls = []

    async def fake(sql, params=()):
        calls.append((sql, list(params)))
        if 'max("CALENDAR YEAR")' in sql:
            return {'rows': [{'max': '2025'}]}
        return {'rows': rows}
    return fake, calls


@pytest.mark.asyncio
async def test_a_cell_under_ten_never_returns_figures(client):
    main._CL_YEAR.update(year=None, at=0.0)
    rows = [{'r': 45000 + i * 1000, 'org_id': str(DOT), 'agency': 'DEPT OF TRANSPORTATION'} for i in range(9)]
    fake, _ = _fake(rows)
    with patch.object(main, 'select', new=AsyncMock(side_effect=fake)):
        body = (await client.get(f'/get/titles/10251/pay-spread?org={DOT}')).json()
    assert body == {'title_code': '10251', 'org_id': DOT, 'year': '2025',
                    'available': False, 'reason': 'fewer than 10 people'}
    main._CL_YEAR.update(year=None, at=0.0)


@pytest.mark.asyncio
async def test_the_agency_is_matched_by_identity_and_its_bands_have_no_small_cell(client):
    main._CL_YEAR.update(year=None, at=0.0)
    rows = ([{'r': 40000 + i * 100, 'org_id': str(DOT), 'agency': 'DEPT OF TRANSPORTATION'} for i in range(30)]
            + [{'r': 90000, 'org_id': None, 'agency': 'DOT OLD SPELLING'} for _ in range(2)]      # alias -> DOT
            + [{'r': 99999, 'org_id': None, 'agency': 'SOME OTHER AGENCY'} for _ in range(5)])    # not DOT
    fake, calls = _fake(rows)
    idents = {'DOT OLD SPELLING': {'org_id': DOT}, 'SOME OTHER AGENCY': {'org_id': 170099999}}
    with patch.object(main, 'select', new=AsyncMock(side_effect=fake)), \
         patch('modules.agencyalias.identities', new=AsyncMock(return_value=idents)) as ident:
        body = (await client.get(f'/get/titles/10251/pay-spread?org={DOT}')).json()
    assert body['available'] and body['org_id'] == DOT and body['yearly']['count'] == 32
    assert body['yearly']['max'] == 90000.0, "the alias-resolved rows were dropped"
    assert all(b['people'] == 0 or b['people'] >= 5 for b in body['bands']) and body['merged']
    assert sum(b['people'] for b in body['bands']) == 32
    # Only names WITHOUT an org id go through agencyalias; the query is scoped to the org.
    assert set(ident.await_args.args[1]) == {'DOT OLD SPELLING', 'SOME OTHER AGENCY'}
    sql, params = [c for c in calls if 'wegov-org-id' in c[0]][0]
    assert params == ['10251', '2025', str(DOT)]
    main._CL_YEAR.update(year=None, at=0.0)


@pytest.mark.asyncio
async def test_without_org_the_city_wide_answer_is_unchanged(client):
    main._CL_YEAR.update(year=None, at=0.0)
    rates = [44821.0] * 3 + [53187.0] * 4 + [92093.0] * 9 + [17.0, 18.0]
    fake, calls = _fake([{'r': r} for r in rates])
    with patch.object(main, 'select', new=AsyncMock(side_effect=fake)):
        body = (await client.get('/get/titles/70112/pay-spread')).json()
    # The 2026-10-26 shape, byte for byte: twelve bands, small ones NOT merged (City-wide is
    # not under the agency rule), counts of 1-4 shown, no org keys.
    assert body == {
        'available': True, 'title_code': '70112', 'year': '2025', 'people': 18,
        'yearly': {'count': 16, 'min': 44821.0, 'max': 92093.0, 'median': 92093.0, 'at_max': 9},
        'other': {'count': 2, 'min': 17.0, 'max': 18.0, 'median': 18.0},
        'bands': ps.bands(sorted(r for r in rates if r >= 10000))}
    assert [b['people'] for b in body['bands']] == [3, 0, 4, 0, 0, 0, 0, 0, 0, 0, 0, 9]
    assert not any('wegov-org-id' in s for s, _ in calls), "the City-wide read changed"
    main._CL_YEAR.update(year=None, at=0.0)
