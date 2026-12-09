"""get_agency_budget and compare_agency_budgets state the City expense budget exactly as
the /finances/budget page serves it (Checkbook, /oce/budget/{summary,agencies}).

The bug these pin (measured on prod, 2026-10-12): both tools read NYC Open Data
mwzb-yiwb and summed ALL its publications, so every agency read ~3x too big under the
wrong fiscal year (DSNY "FY2027 Total Adopted $5,963,890,968" against the page's
$2,136,988,620; DOE $105.0B against $38.6B); "Health" summed DOHMH and H+H under one
name; any fiscal_year errored ("expected str, got int"); no committed or spent figure.

Pinned here, by running the tools against stubbed endpoints:
- the tools read the page's endpoints and write no SQL of their own;
- an agency's figures are its page row (its Checkbook spellings merged on org id), each
  labelled Adopted / Modified / Committed / Spent, with the City fiscal year spelled out
  and whether it is in progress;
- a name matching several agencies returns the candidates, never a figure;
- fiscal_year is accepted as an int (and as "FY2025");
- a budget with nothing committed or spent is never read as $0 spent;
- the ranking marks citywide budget lines and prints no share of a top-N sum.

Needs the `mcp` package: skipped without it, run in CI's api job with REQUIRE_MCP=1.
"""
import ast
import asyncio
import datetime
import os
import sys

import pytest

if os.environ.get('REQUIRE_MCP') != '1':
    pytest.importorskip('mcp')

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, API)
import mcp_server  # noqa: E402


def _text(result):
    return result if isinstance(result, str) else result.content[0].text


def _run(coro):
    return asyncio.run(coro)


def _fn(name):
    f = getattr(mcp_server, name)
    return getattr(f, 'fn', f)


DCWP = ['Department of Consumer & Worker Protection', 'DEPT OF CONSUMER & WORKER PROTECTION']
ORGS = {'Department of Sanitation': 170010827, 'Department of Health and Mental Hygiene': 170010040,
        'Health and Hospitals Corporation': 170010819, DCWP[0]: 170010866, DCWP[1]: 170010866}
ORG_NAMES = {170010827: 'New York City Department of Sanitation',
             170010040: 'Department of Health and Mental Hygiene', 170010819: 'NYC Health + Hospitals',
             170010866: 'Department of Consumer and Worker Protection'}


class FakeAlias:
    key = staticmethod(lambda n: ' '.join((n or '').split()).upper())

    @staticmethod
    def agency_strings_for_term(term, logger=None):
        return []

    @staticmethod
    async def org_ids_for_term(pg, term, logger=None):
        return {'DSNY': ['170010827'], 'DCWP': ['170010866']}.get((term or '').upper(), [])

    @staticmethod
    async def resolve_many(pg, names, logger=None):
        return {n.strip(): ORGS[n.strip()] for n in names if n and n.strip() in ORGS}

    @staticmethod
    async def org_names(pg, ids, logger=None):
        return {i: ORG_NAMES[i] for i in ids if i in ORG_NAMES}

    @staticmethod
    async def group_by_org(pg, rows, name_key, sum_keys, logger=None, **kw):
        groups = {}
        for i, r in enumerate(rows):
            oid = ORGS.get(r[name_key])
            groups.setdefault(('org', oid) if oid else ('row', i), []).append(r)
        out = []
        for (kind, oid), members in groups.items():
            row = dict(members[0])
            for k in sum_keys:
                row[k] = sum(r[k] for r in members)
            row['org_id'] = oid if kind == 'org' else None
            row['spellings'] = [r[name_key] for r in members]
            if len(members) > 1:
                row[name_key] = ORG_NAMES[oid]
            out.append(row)
        return out


def _row(agency, adopted, modified, committed, spent):
    return {'agency': agency, 'adopted': adopted, 'modified': modified, 'committed': committed, 'spent': spent,
            'utilization': spent / modified if modified else 0.0}


# Prod's /oce/budget/agencies, 2026-10-12 (FY2027 in progress; FY2026 the page's default).
AGENCIES = {
    2027: [_row('Department of Education', 38_603_762_678.0, 38_700_479_862.0, 13_489_688_143.0, 5_910_190_826.0),
           _row('Pension Contributions', 8_819_414_850.0, 8_819_414_850.0, 8_630_312_823.0, 2_162_072_496.0),
           _row('Department of Sanitation', 2_136_988_620.0, 2_138_371_574.0, 667_354_757.0, 435_007_941.0),
           _row('Department of Health and Mental Hygiene', 2_769_563_680.0, 2_828_897_069.0, 1_715_631_118.0,
                792_133_819.0),
           _row('Health and Hospitals Corporation', 1_745_016_699.0, 1_751_465_639.0, 0.0, 0.0),
           _row(DCWP[1], 139_531_289.0, 139_586_939.0, 94_714_361.0, 15_447_384.0),
           _row('DEPARTMENT OF JUVENILE JUSTICE', 0.0, 0.0, 0.0, 0.0)],
    2026: [_row('Department of Education', 34_996_591_607.0, 38_054_000_992.0, 39_041_780_000.0, 35_932_100_000.0),
           _row('Pension Contributions', 10_478_700_000.0, 9_819_100_000.0, 9_815_400_000.0, 9_815_400_000.0),
           _row('Department of Sanitation', 1_987_963_656.0, 2_364_900_000.0, 2_355_900_000.0, 2_283_100_000.0),
           _row('Department of Health and Mental Hygiene', 2_500_000_000.0, 3_000_000_000.0, 2_900_000_000.0,
                2_800_000_000.0),
           _row('Health and Hospitals Corporation', 1_672_900_000.0, 1_990_800_000.0, 1_969_700_000.0,
                1_872_900_000.0),
           _row(DCWP[0], 100_000_000.0, 110_000_000.0, 60_000_000.0, 50_000_000.0),
           _row(DCWP[1], 30_000_000.0, 29_000_000.0, 20_000_000.0, 19_000_000.0)],
}
for _y in range(2021, 2026):
    AGENCIES[_y] = [_row('Department of Sanitation', 1_900e6 + _y, 2_000e6, 1_990e6, 1_980e6)]

SUMMARY = {'available': True, 'latest_year': 2026,
           'totals': {'adopted': 117_791_473_676.0, 'modified': 129_364_642_186.0,
                      'committed': 131_540_067_918.0, 'spent': 120_446_876_158.0, 'utilization': 0.931},
           # ⚠ The endpoint's real shape: the year in progress is in `partial`, never `by_year`
           # (routers/budget_revenue._split_years). The stub once put FY2027 in `by_year`, so the
           # tests passed while prod said "FY2027 is outside it" (MCP audit 2026-12-02).
           'by_year': [{'year': y, 'adopted': 100e9 + y, 'modified': 110e9, 'spent': 105e9} for y in range(2010, 2027)],
           'partial': [{'year': 2027, 'adopted': 117e9, 'modified': 118e9, 'spent': 30.9e9}]}


@pytest.fixture
def stub(monkeypatch):
    calls = []

    async def ds_get(path, **params):
        params = {k: v for k, v in params.items() if v not in (None, '')}
        calls.append((path, params))
        if path == '/oce/budget/summary':
            return SUMMARY
        if path == '/oce/budget/agencies':
            fy = params.get('fiscal_year') or SUMMARY['latest_year']
            assert isinstance(fy, int), f'fiscal_year reached the endpoint as {type(fy).__name__}'
            return {'available': True, 'fiscal_year': fy, 'data': AGENCIES.get(fy, []),
                    'total': len(AGENCIES.get(fy, [])), 'page': 1, 'pages': 1}
        return None

    async def query(sql, *args):
        raise AssertionError('the budget tools read the page endpoints, never SQL: ' + sql[:80])

    monkeypatch.setattr(mcp_server, '_ds_get', ds_get)
    monkeypatch.setattr(mcp_server, 'query', query)
    monkeypatch.setattr(mcp_server, 'agencyalias', FakeAlias)
    monkeypatch.setattr(mcp_server, '_current_fy', lambda today=None: 2027)
    monkeypatch.setattr(mcp_server, '_budget_today', lambda: datetime.date(2026, 10, 12))
    return calls


BUDGET_FUNCS = ('get_agency_budget', 'compare_agency_budgets', '_budget_agencies', '_budget_money_lines',
                '_budget_fy_text')


def test_the_budget_tools_never_read_the_open_data_publications():
    """The 3x bug: mwzb-yiwb holds one row per object code per PUBLICATION; summing it
    sums three snapshots of one budget. The tools read the page's endpoints only."""
    src = open(os.path.join(API, 'mcp_server.py'), encoding='utf-8').read()
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in BUDGET_FUNCS:
            body = ast.get_source_segment(src, node)
            assert 'expensebudgetonnycopendata' not in body, node.name
            assert 'query(' not in body and 'query_one(' not in body, node.name


def test_an_agency_budget_is_the_pages_row_not_three_publications_summed(stub):
    out = _text(_run(_fn('get_agency_budget')(agency='Sanitation', fiscal_year=2027)))
    assert '- Adopted: $2,137.0M' in out            # the page's FY2027 adopted, $2,136,988,620
    assert '$5,963' not in out and '$5,964' not in out   # never the three publications summed
    assert '- Committed: $667.4M' in out and '- Spent: $435.0M' in out
    assert 'FY2027 (City fiscal year July 1, 2026 to June 30, 2027; IN PROGRESS' in out
    assert 'https://databook.nyc/finances/budget?fiscal_year=2027' in out
    assert 'https://databook.nyc/o/170010827-' in out
    assert ('/oce/budget/agencies', {'fiscal_year': 2027, 'limit': 200}) in stub


def test_fiscal_year_is_accepted_as_an_int_and_as_fy_text(stub):
    for arg in (2025, '2025', 'FY2025'):
        out = _text(_run(_fn('get_agency_budget')(agency='DSNY', fiscal_year=arg)))
        assert 'FY2025 (City fiscal year July 1, 2024 to June 30, 2025; ended, books closed)' in out, arg
        assert 'Error' not in out
    assert 'fiscal_year must be a year' in _text(_run(_fn('get_agency_budget')(agency='DSNY', fiscal_year='soon')))
    assert 'outside it' in _text(_run(_fn('get_agency_budget')(agency='DSNY', fiscal_year=2009)))


def test_a_name_matching_several_agencies_returns_the_candidates_never_a_sum(stub):
    out = _text(_run(_fn('get_agency_budget')(agency='Health')))
    assert "'Health' matches 2 agencies" in out
    assert 'Department of Health and Mental Hygiene' in out and 'NYC Health + Hospitals' in out
    assert '$' not in out


def test_the_default_year_is_the_pages_and_the_year_in_progress_follows_labelled(stub):
    out = _text(_run(_fn('get_agency_budget')(agency='Sanitation')))
    assert out.index('FY2026 (City fiscal year July 1, 2025 to June 30, 2026; ended, books closed)') < \
        out.index('FY2027 (City fiscal year July 1, 2026 to June 30, 2027; IN PROGRESS')
    assert '- FY2022: adopted' in out and '- FY2025: adopted' in out


def test_a_budget_with_nothing_committed_or_spent_is_never_read_as_zero_spent(stub):
    out = _text(_run(_fn('get_agency_budget')(agency='Health and Hospitals', fiscal_year=2027)))
    assert 'none recorded in Checkbook' in out and 'not proof nothing was spent' in out
    assert '- Spent: $0' not in out


def test_an_agency_filed_under_two_checkbook_names_is_one_agency(stub):
    out = _text(_run(_fn('get_agency_budget')(agency='DCWP', fiscal_year=2026)))
    assert 'Department of Consumer and Worker Protection' in out
    assert '- Adopted: $130.0M' in out and '- Modified: $139.0M' in out   # both spellings, once each
    assert 'Checkbook files this agency as:' in out


def test_compare_ranks_the_pages_rows_and_marks_citywide_lines(stub):
    out = _text(_run(_fn('compare_agency_budgets')(fiscal_year=2026, limit=10)))
    assert 'Total (Top' not in out                  # no top-N sum, and no share of one
    assert '- Modified: $129,364.6M' in out          # the page's citywide headline
    assert 'Pension Contributions [citywide budget line, not an agency]' in out
    assert '1. Department of Education: modified $38,054.0M' in out
    dcwp = [l for l in out.splitlines() if 'Consumer' in l]
    assert len(dcwp) == 1 and 'modified $139.0M' in dcwp[0]
    out27 = _text(_run(_fn('compare_agency_budgets')(fiscal_year=2027)))
    assert 'JUVENILE' not in out27                   # a $0 line is not ranked as a budget
    assert 'Health and Hospitals Corporation: modified $1,751.5M' in out27 and 'not proof of $0' in out27
    assert 'Committed: not published citywide for this year' in out27


def test_the_year_in_progress_is_served_from_the_summarys_partial_years(stub):
    """MCP audit 2026-12-02: both tools bounded the year by `by_year` alone and answered
    "FY2027 is outside it" while the page and get_city_revenue served FY2027."""
    for name, kw in (('get_agency_budget', {'agency': 'Sanitation'}), ('compare_agency_budgets', {})):
        out = _text(_run(_fn(name)(fiscal_year=2027, **kw)))
        assert 'outside it' not in out, name
        assert 'FY2027 (City fiscal year July 1, 2026 to June 30, 2027; IN PROGRESS' in out, name
    out = _text(_run(_fn('compare_agency_budgets')(fiscal_year=2027)))
    assert '- Spent: $30,900.0M' in out              # the partial year's citywide figure, labelled in progress
    assert 'outside it' in _text(_run(_fn('get_agency_budget')(agency='DSNY', fiscal_year=2028)))
    assert sorted(mcp_server._budget_year_rows(SUMMARY))[-1] == 2027
