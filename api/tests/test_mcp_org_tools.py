"""MCP org tools: what get_organization_profile / search_organizations print about an
org, and what get_agency_procurement / get_spending say about NYCHA.

⚠⚠ THE DEFECTS (api/seed/mcp_tool_defects.yml numbers; measured on the prod MCP 2026-10-12):
  4  "Special Narcotics" -> "Part of: District Attorney - Bronx". NYC's registry (OTI
     t3jq-9nkf) says it reports to ALL FIVE District Attorneys; adopt_nyc_orgs.first_parent
     keeps only the first in the register's single parent link. The tools now print the
     registry's full list (`nyc_org_enrichment.reports_to`).
  42 OTI printed "(DOITT)": the register's `alternate_name` is the legacy acronym. The
     registry's acronym is OTI, "DoITT" its former one; both tools now print that.
  6  the profile read headcount and spending at the latest year ANY agency reports and
     printed no year: OTI has no FY2025 headcount row, so it read "N/A" while the site
     shows 1,526 for FY2024. Now: the org's own latest year, printed with each figure.
  7  the profile printed Databook's 2021-22 description with no date, so its names and
     figures ("DoITT provides…") read as current. Now labelled as Databook's, with the
     record's last-edit month.
  43 get_agency_procurement / get_spending answered NYCHA with "No agency … matches",
     which reads as no data. NYCHA's own finances are out of these tools by owner decision
     (2026-10-07): they now say so and link NYCHA's profile.

Needs the `mcp` package (skipped in the api job without it; REQUIRE_MCP=1 forces it).
"""
import asyncio
import importlib.util
import os
import sys

import pytest

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))

FIVE_DAS = ("Bronx County District Attorney's Office;Brooklyn District Attorney's Office;"
            "Manhattan District Attorney's Office;Queens District Attorney's Office;"
            "Office of the District Attorney Richmond County")

# prod's records (ids, names, parents, acronyms, last_updated) as of 2026-10-12
ORGS = {
    170010858: dict(id=170010858, name='Office of Technology and Innovation', type='Mayoral Office',
                    acronym='DOITT', parent_name='Deputy Mayor for Operations',
                    website='http://www1.nyc.gov/site/doitt/index.page', phone='(718) 403-8500',
                    description="DoITT provides technology services, infrastructure, and telecommunications.",
                    last_updated='2024-06-11T02:58:56.000Z', retired_at=None, merged_into=None),
    170010906: dict(id=170010906, name='Office of Prosecutor & Special Narcotics', type='Division',
                    acronym='OSNP', parent_name='District Attorney - Bronx', website='http://www.snpnyc.org/',
                    phone='(212) 815-0400', description='An independent prosecutors’ office.',
                    last_updated='2021-11-10T17:35:03.000Z', retired_at=None, merged_into=None),
    170010040: dict(id=170010040, name='Department of Education', display_name='New York City Public Schools',
                    type='Mayoral Agency', acronym='NYCDOE', parent_name=None, website=None, phone=None,
                    description=None, last_updated=None, retired_at=None, merged_into=None),
    170010827: dict(id=170010827, name='Department of Sanitation', type='Mayoral Agency', acronym='DSNY',
                    parent_name='Deputy Mayor for Operations', website=None, phone=None, description=None,
                    last_updated=None, retired_at=None, merged_into=None),
}
# nyc_org_enrichment, as adopt_nyc_orgs.py stores OTI's record
REGISTRY = {
    170010858: dict(org_id=170010858, acronym='OTI', former='DoITT', reports_to='Deputy Mayor for Operations'),
    170010906: dict(org_id=170010906, acronym='', former='', reports_to=FIVE_DAS),
}
# {table: {org_id: {fy: total}}}: the site's /stats-headcount and /stats-as series
STATS = {
    'headcountactualsfunding': {'170010858': {'2020': 1687, '2023': 1508, '2024': 1526},
                                '170010827': {'2024': 10022, '2025': 9973}},
    'expenseactualsfunding': {'170010858': {'2024': 972622, '2025': 922303},
                              '170010827': {'2025': 2057939}},
}
GLOBAL_MAX = {'headcountactualsfunding': '2025', 'expenseactualsfunding': '2025'}


def _stats_answer(sql, org):
    """Answer the tool's figure query the way Postgres would, for the two shapes the
    tool has had: per-org latest (GROUP BY) and the old global-max filter."""
    table = next(t for t in STATS if t in sql)
    scale = 1000 if '* 1000' in sql else 1
    series = STATS[table].get(org, {})
    if 'GROUP BY "FISCAL YEAR"' in sql:
        if not series:
            return None
        fy = max(series)
        return {'fy': fy, 'total': series[fy] * scale, 'latest': GLOBAL_MAX[table]}
    if '= (SELECT MAX("FISCAL YEAR")' in sql:                       # the pre-fix shape
        v = series.get(GLOBAL_MAX[table])
        return {'total': v * scale if v is not None else None}
    raise AssertionError(f'unexpected stats SQL: {sql}')


@pytest.fixture
def tool(monkeypatch):
    if os.environ.get('REQUIRE_MCP') != '1':
        pytest.importorskip('mcp')
    sys.path.insert(0, API)
    import mcp_server

    async def query_one(sql, *args):
        if 'FROM wegov_orgs o' in sql:
            o = ORGS.get(args[0])
            return dict(o) if o else None
        if 'actualsfunding' in sql:
            return _stats_answer(sql, args[0])
        raise AssertionError(f'unexpected query_one: {sql}')

    async def query(sql, *args):
        if 'nyc_org_enrichment' in sql:
            return [dict(REGISTRY[i]) for i in args[0] if i in REGISTRY]
        raise AssertionError(f'unexpected query: {sql}')

    async def live_orgs(*a, **k):
        return "AND retired_at IS NULL"

    async def parent_join(*a, **k):
        return " LEFT JOIN wegov_orgs par ON par.id = o.parent_org_id"

    monkeypatch.setattr(mcp_server, 'query_one', query_one)
    monkeypatch.setattr(mcp_server, 'query', query)
    monkeypatch.setattr(mcp_server, '_live_orgs', live_orgs)
    monkeypatch.setattr(mcp_server, '_parent_join', parent_join)
    return mcp_server


def _text(result):
    if isinstance(result, str):
        return result
    return result.content[0].text if hasattr(result, 'content') else str(result)


def _profile(tool, org_id):
    return _text(asyncio.run(tool.get_organization_profile(org_id)))


# ── 4: a record NYC lists under several parents ─────────────────────────────

def test_special_narcotics_is_not_printed_as_part_of_the_bronx_da(tool):
    text = _profile(tool, 170010906)
    assert 'District Attorney - Bronx' not in text, text
    part = next(line for line in text.splitlines() if line.startswith('- Part of:'))
    for da in FIVE_DAS.split(';'):
        assert da in part, f'{da!r} missing from {part!r}'
    assert 'jointly' in part and "NYC's organization registry" in part


def test_a_single_parent_still_prints_as_before(tool):
    assert '- Part of: Deputy Mayor for Operations' in _profile(tool, 170010858)


def test_the_parent_helper_prints_every_parent_the_registry_lists(tool):
    reg = {'reports_to': tool._split_list(FIVE_DAS)}
    out = tool._org_parent_text('District Attorney - Bronx', reg)
    assert 'District Attorney - Bronx' not in out and out.count("District Attorney") == 5
    assert tool._org_parent_text('Deputy Mayor for Operations', {}) == 'Deputy Mayor for Operations'


# ── 42: the acronym ─────────────────────────────────────────────────────────

def test_oti_prints_oti_and_doitt_only_as_its_former_acronym(tool):
    text = _profile(tool, 170010858)
    assert '(OTI (former: DoITT))' in text, text
    assert '(DOITT)' not in text


def test_an_org_the_registry_gives_no_acronym_keeps_the_one_on_file(tool):
    assert '(OSNP)' in _profile(tool, 170010906)
    assert tool._org_acronym('DOITT', {'acronym': 'OTI', 'former': ['DoITT']}) == ('OTI', ['DoITT'])
    assert tool._org_acronym('DSNY', {}) == ('DSNY', [])
    assert tool._org_acronym('', {'acronym': 'OTI', 'former': []}) == ('OTI', [])


def test_search_organizations_prints_the_registry_acronym_and_every_parent(tool, monkeypatch):
    rows = [dict(id=170010858, name='Office of Technology and Innovation', label='Office of Technology and Innovation',
                 alternate_name='DOITT', type='Mayoral Office', rank=0, group='City government', via=''),
            dict(id=170010906, name='Office of Prosecutor & Special Narcotics',
                 label='Office of the Special Narcotics Prosecutor', alternate_name='OSNP', type='Division',
                 rank=0, group='City government', via='')]

    class Alias:
        @staticmethod
        async def search_orgs(pg, term, logger=None):
            return rows, []

        @staticmethod
        def akas_for(org_id, logger=None):
            return ['OTI', 'DOITT', 'Technology and Innovation'] if org_id == 170010858 else []

    orig_query = tool.query

    async def query(sql, *args):
        if 'parent_name' in sql:
            return [{'id': 170010858, 'parent_name': 'Deputy Mayor for Operations'},
                    {'id': 170010906, 'parent_name': 'District Attorney - Bronx'}]
        return await orig_query(sql, *args)

    monkeypatch.setattr(tool, 'agencyalias', Alias)
    monkeypatch.setattr(tool, 'query', query)
    out = asyncio.run(tool.search_organizations('Office'))
    text = _text(out)
    assert '(acronym: OTI (former: DoITT))' in text and 'acronym on file: DOITT' not in text, text
    assert 'District Attorney - Bronx' not in text
    assert "Manhattan District Attorney's Office" in text
    assert '(also known as: Technology and Innovation)' in text    # OTI / DOITT not repeated
    parents = {r['id']: r['parent'] for r in out.structuredContent['artifacts'][0]['rows']}
    assert parents['170010858'] == 'Deputy Mayor for Operations'
    assert 'Bronx' in parents['170010906'] and 'Queens' in parents['170010906']


# ── 6: each figure at the org's own latest year, with the year ────────────────

def test_oti_headcount_is_its_own_fy2024_figure_not_na(tool):
    text = _profile(tool, 170010858)
    assert 'Headcount (actual): 1,526 in FY2024' in text, text
    assert 'the dataset runs to FY2025' in text           # an older year never reads as this year's
    assert 'Spending (actual): $922,303,000.00 in FY2025' in text   # prod's figure, unchanged


def test_dsny_figures_are_unchanged_and_now_carry_their_year(tool):
    text = _profile(tool, 170010827)
    assert 'Headcount (actual): 9,973 in FY2025' in text
    assert 'Spending (actual): $2,057,939,000.00 in FY2025' in text
    assert 'runs to FY' not in text


def test_no_figure_says_not_reported_never_a_bare_na(tool):
    text = _profile(tool, 170010906)
    # ⚠ 2026-12-02: the two sources cover only some large agencies, so a bare "not reported"
    # read as "no staff, no spending" for LPC, TLC, CCRB, DCWP...: say where the figure is.
    assert "Headcount (actual): not in NYC's Headcount Actuals, which covers only some large agencies" in text
    assert "get_agency_workforce (Citywide Payroll)" in text
    assert "Spending (actual): not in NYC's Expense Actuals, which covers only some large agencies" in text
    assert "get_agency_budget (Checkbook NYC)" in text
    assert 'not reported' not in text
    stats = text.split('**Statistics**', 1)[1].split('Capital projects', 1)[0]
    assert 'N/A' not in stats


def test_the_profile_is_titled_with_the_name_in_use_and_notes_the_name_on_file(tool):
    # 2026-12-02: NYC Public Schools was titled "Department of Education", the name it is
    # filed under; the register's display name is the one in use (and the site's).
    text = _profile(tool, 170010040)
    assert text.startswith('**New York City Public Schools**'), text[:80]
    assert "(recorded in Databook's register as Department of Education)" in text
    # an org with no display name is titled as before, with no note
    plain = _profile(tool, 170010827)
    assert plain.startswith('**Department of Sanitation**') and 'recorded in' not in plain


# ── 7: the description is Databook's, dated ─────────────────────────────────

def test_the_description_is_labelled_databooks_with_its_edit_month(tool):
    text = _profile(tool, 170010858)
    assert "**Databook's description** (written by Databook, not NYC; its record was last edited 2024-06;" in text
    assert 'do not quote them as current' in text
    assert '**Description:**' not in text
    assert text.rstrip().endswith('telecommunications.'), 'a short description is not truncated'


# ── 43: NYCHA ───────────────────────────────────────────────────────────────

@pytest.fixture
def nycha(tool, monkeypatch):
    async def org_ids_for_term(pg, term, logger=None):
        return ['170020034'] if term.upper() in ('NYCHA', 'HOUSING AUTHORITY') else []

    async def nothing(*a, **k):
        return []

    class Alias:
        pass
    Alias.org_ids_for_term = staticmethod(org_ids_for_term)
    monkeypatch.setattr(tool, 'agencyalias', Alias)
    monkeypatch.setattr(tool, '_resolve_procurement_agency', nothing)
    monkeypatch.setattr(tool, '_group_agency_strings', nothing)

    async def spend_window(fy):
        return ([2025], 'FY2025', None)

    async def ds_get(path, **params):
        return {'agency': [{'value': 'Department of Sanitation'}]} if path.endswith('facets') else {}
    monkeypatch.setattr(tool, '_spend_window', spend_window)
    monkeypatch.setattr(tool, '_ds_get', ds_get)
    return tool


@pytest.mark.parametrize('term', ['NYCHA', 'Housing Authority', '170020034'])
def test_nycha_is_out_of_scope_not_no_data(nycha, term):
    for out in (asyncio.run(nycha._agency_procurement(term)),
                _text(asyncio.run(nycha._spending_agency(term, None, 10)))):
        assert 'No agency' not in out, out
        assert 'NYCHA' in out and 'owner decision (2026-10-07)' in out
        assert 'not a finding that NYCHA has none' in out
        assert 'https://databook.nyc/o/170020034-nyc-housing-authority' in out


def test_another_unknown_agency_still_says_no_agency_matches(nycha):
    assert asyncio.run(nycha._agency_procurement('Zzz Agency')).startswith("No agency in the City's contracts matches")
    assert _text(asyncio.run(nycha._spending_agency('Zzz Agency', None, 10))).startswith(
        "No agency in Checkbook's payments matches")
