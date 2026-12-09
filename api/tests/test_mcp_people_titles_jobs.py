"""The MCP's people, civil-service-title and job-detail tools label what they print.

Measured on the public MCP 2026-10-12 (assessment `people-titles-jobs`, defects 5, 11-15,
39, 40):
- `get_title_positions 70112` printed "Positions in the 2025 Civil List: 7653": that is
  everyone who held the title at any point in calendar 2025. The title's budgeted
  positions are 6,970 (Position Schedule published 2026-05-12, the title page's tab).
- `search_civil_titles` printed "ENVIRONMENTAL POLICE OFFICER (70811)" three times with
  three unlabelled bands (assignment levels 01-03), College Aide's hourly band as
  "$17.50 - $21.90", and "$0.00 - $0.00" for a title with no published rate.
- `get_title_positions` and `search_people` printed Civil List hourly rates bare
  ("$11.79"), read as salaries.
- `search_people "Gregory Anderson"` found nothing (the Civil List holds a first initial
  only) and said only "No employees found"; "SMITH" listed longer names containing it
  first, alphabetically.
- `get_job_details` printed Post Until but not whether the posting is open, cut the
  description at 1,500 characters silently (1,350 of 1,390 postings are longer), read one
  of a posting's two listings and had no link.

⚠ PRIVACY (owner decision pending): these fixes must not widen what is returned about named
people. `test_..._no_wider` pins the columns and the one table the two named tools read.

Run against a stubbed `query` (needs the `mcp` package: skipped without it, run in CI's api job with REQUIRE_MCP=1).
"""
import asyncio
import datetime
import os
import re
import sys

import pytest

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
API = os.path.join(ROOT, 'api')


def _m():
    if os.environ.get('REQUIRE_MCP') != '1':
        pytest.importorskip('mcp')
    sys.path.insert(0, API)
    import mcp_server
    return mcp_server


class _DB:
    """Answers query/query_one by the first matching SQL fragment; records every call."""

    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def _match(self, sql):
        for frag, val in self.routes:
            if frag in sql:
                return val
        return []

    async def query(self, sql, *params):
        self.calls.append((sql, params))
        v = self._match(sql)
        return v if isinstance(v, list) else [v]

    async def query_one(self, sql, *params):
        self.calls.append((sql, params))
        v = self._match(sql)
        if isinstance(v, list):
            return v[0] if v else None
        return v


def _install(monkeypatch, m, routes):
    db = _DB(routes)
    monkeypatch.setattr(m, 'query', db.query)
    monkeypatch.setattr(m, 'query_one', db.query_one)
    return db


# ── get_title_positions (defects 5, 13) ───────────────────────────────────────

def _title_routes(budget):
    return [
        ('FROM nyccivilservicetitles', {'code': '70112', 'title': 'SANITATION WORKER'}),
        # The counts' one owner (build_title_rollups): people and budgeted positions.
        ('FROM title_summary', {'people': 7653, 'positions': budget['positions'], 'cl_year': 2025,
                                'ps_publication': datetime.date(2026, 5, 12)}),
        ('"EMPLOYEE NAME" as name', [{'name': 'A B EXAMPLE', 'agency': 'Department of Sanitation', 'salary': 92093.0},
                                    {'name': 'C D EXAMPLE', 'agency': 'Department of Sanitation', 'salary': 15.30}]),
    ]


def test_title_positions_names_the_civil_list_count_and_never_calls_it_positions(monkeypatch):
    m = _m()
    _install(monkeypatch, m, _title_routes({'positions': 6970, 'published': '20260512'}))
    out = asyncio.run(m.get_title_positions('70112'))
    assert 'Positions in the' not in out, "the Civil List headcount is labelled as positions again"
    assert 'People on the Civil List in calendar year 2025' in out and '7,653' in out
    assert 'not a count of positions' in out


def test_title_positions_prints_budgeted_positions_with_source_and_date(monkeypatch):
    m = _m()
    db = _install(monkeypatch, m, _title_routes({'positions': 6970, 'published': '20260512'}))
    out = asyncio.run(m.get_title_positions('70112'))
    assert 'Budgeted positions: 6,970 (Position Schedule, NYC Open Data f4wx-5ve6, published May 12, 2026)' in out
    # One owner: the counts come from the rollup the title page prints, never a query of their own.
    assert not [sql for sql, _ in db.calls if 'FROM positionschedule' in sql], \
        "the tool counts budgeted positions itself again, beside the title page's figure"
    assert [sql for sql, _ in db.calls if 'FROM title_summary' in sql]


def test_title_positions_says_when_the_title_is_not_in_the_position_schedule(monkeypatch):
    m = _m()
    _install(monkeypatch, m, _title_routes({'positions': None, 'published': '20260512'}))
    out = asyncio.run(m.get_title_positions('70112'))
    assert 'not in the Position Schedule published May 12, 2026' in out
    assert 'Budgeted positions: 0' not in out


def test_title_positions_labels_each_rate_with_its_unit(monkeypatch):
    m = _m()
    _install(monkeypatch, m, _title_routes({'positions': 6970, 'published': '20260512'}))
    out = asyncio.run(m.get_title_positions('70112'))
    assert '$92,093.00 per year, unit inferred' in out
    assert '$15.30 per hour, unit inferred' in out
    assert '($15.30)' not in out and '($92,093.00)' not in out
    assert 'SALARY RATE, not pay received' in out


# ── search_civil_titles (defects 11, 12) ──────────────────────────────────────

_EPO = [dict(code='70811', title='ENVIRONMENTAL POLICE OFFICER', level=lvl, min_salary=lo, max_salary=hi,
             std_hours='45.00', union_name='LAW ENF EE BEN ASSOC')
        for lvl, lo, hi in (('01', '52333.00', '80391.00'), ('02', '85995.00', '85995.00'),
                            ('03', '96210.00', '96210.00'))]


def test_civil_titles_lists_a_title_once_with_each_assignment_level_labelled(monkeypatch):
    m = _m()
    db = _install(monkeypatch, m, [('nyccivilservicetitles', _EPO)])
    out = asyncio.run(m.search_civil_titles('ENVIRONMENTAL POLICE'))
    assert out.count('**ENVIRONMENTAL POLICE OFFICER** (Code: 70811)') == 1, "one line per level again"
    for lvl in ('01', '02', '03'):
        assert f'Assignment level {lvl}: ' in out
    assert 'Found 1 title(s)' in out
    sql, params = db.calls[0]
    assert re.search(r'GROUP BY trim\("Title Code"\)\s*\n', sql), "the limit must count titles, not level rows"
    assert 'union: LAW ENF EE BEN ASSOC' in out and '45 hours/week' in out
    assert 'https://databook.nyc/t/70811' in out


def test_civil_titles_marks_an_hourly_band_as_per_hour(monkeypatch):
    m = _m()
    _install(monkeypatch, m, [('nyccivilservicetitles', [dict(
        code='10209', title='COLLEGE AIDE (ALL CITY DEPTS)', level='01', min_salary='17.50',
        max_salary='21.90', std_hours='35.00', union_name='PART TIME OJ')])])
    out = asyncio.run(m.search_civil_titles('COLLEGE AIDE'))
    assert '$17.50 - $21.90 per hour (inferred)' in out
    assert 'does not state' in out


def test_civil_titles_never_prints_zero_dollars_for_an_absent_rate(monkeypatch):
    m = _m()
    _install(monkeypatch, m, [('nyccivilservicetitles', [dict(
        code='82203', title='COMMUNITY CENTER ATTENDANT', level='00', min_salary='0.00',
        max_salary='0.00', std_hours='35.00', union_name=None)])])
    out = asyncio.run(m.search_civil_titles('COMMUNITY CENTER ATTENDANT'))
    assert '$0.00' not in out
    assert 'no salary rate published' in out


@pytest.mark.parametrize('lo,hi,want', [
    ('47752', '95316', '$47,752.00 - $95,316.00 per year (inferred)'),
    ('212.17', '294.90', 'per hour or per day (inferred)'),
    ('10', '1000', 'unit unclear'),
    (None, None, 'no salary rate published'),
])
def test_band_labels(lo, hi, want):
    m = _m()
    assert want in m._band_label(lo, hi)


# ── search_people (defects 13, 14, 40) ────────────────────────────────────────

@pytest.mark.parametrize('q,want', [
    ('Gregory Anderson', ('G', 'ANDERSON')),
    ('Anderson, Gregory', ('G', 'ANDERSON')),
    ('G Anderson', ('G', 'ANDERSON')),
    ('John Q. Public', ('J', 'PUBLIC')),
    ('Maria De La Cruz', ('M', 'DE LA CRUZ')),
    ('Smith', (None, 'SMITH')),
    ('Robert Smith Jr.', ('R', 'SMITH')),
])
def test_a_full_name_is_searched_as_surname_and_first_initial(q, want):
    m = _m()
    assert m._civillist_name_query(q) == want


def _people_row(**kw):
    r = dict(name='G   ANDERSON', title='SCHOOL SAFETY AGENT', agency='Police Department',
             salary=56508.0, year='2025', closeness=0)
    r.update(kw)
    return r


def test_search_people_tries_last_name_and_first_initial_for_a_full_name(monkeypatch):
    m = _m()
    db = _install(monkeypatch, m, [('FROM civillist', [_people_row()])])
    out = asyncio.run(m.search_people('Gregory Anderson'))
    sql, params = db.calls[0]
    assert params[0] == '%ANDERSON%' and params[2] == 'G', "a full name is searched as one ILIKE string again"
    assert 'surname ANDERSON with first initial G' in out


def test_search_people_says_what_it_searches_when_nothing_matches(monkeypatch):
    m = _m()
    _install(monkeypatch, m, [('FROM civillist', [])])
    out = asyncio.run(m.search_people('Gregory Anderson'))
    assert 'only the Civil List' in out and 'last name and first initial' in out
    assert 'no other source is searched' in out
    doc = m.search_people.__doc__ or ''
    assert 'LAST NAME and FIRST INITIAL' in doc and 'Civil List only' in doc


def test_search_people_matches_whole_words_and_ranks_exact_surnames_first(monkeypatch):
    m = _m()
    db = _install(monkeypatch, m, [('FROM civillist', [_people_row()])])
    asyncio.run(m.search_people('SMITH'))
    sql, params = db.calls[0]
    assert params[1] == r'\mSMITH\M', "the surname must match a whole word, not any substring"
    assert '"EMPLOYEE NAME" ~* $2' in sql
    assert re.search(r'ORDER BY closeness,', sql), "results sort alphabetically again, not by closeness"
    assert 'ORDER BY "EMPLOYEE NAME"' not in sql
    # the closeness pattern ends at the surname (suffixes stripped), so BROWN-SMITH ranks after A SMITH
    assert params[3] == r'(^|\s)SMITH$'
    assert re.search(r'(^|\s)SMITH$', 'A   SMITH') and not re.search(r'(^|\s)SMITH$', 'A   BROWN-SMITH')


def test_search_people_labels_each_rate_with_its_unit(monkeypatch):
    m = _m()
    _install(monkeypatch, m, [('FROM civillist', [_people_row(salary=11.79), _people_row(salary=57747.0)])])
    out = asyncio.run(m.search_people('Anderson'))
    assert '$11.79 per hour, unit inferred' in out and '$57,747.00 per year, unit inferred' in out
    assert re.search(r'- \$11\.79\s*$', out, re.M) is None


@pytest.mark.parametrize('tool,args', [('search_people', ('Anderson',)), ('get_title_positions', ('70112',))])
def test_named_tools_return_no_wider_personal_data(monkeypatch, tool, args):
    """Privacy rule (owner decision pending): no new person source, no new personal column."""
    m = _m()
    routes = _title_routes({'positions': 1, 'published': '20260512'}) if tool == 'get_title_positions' \
        else [('FROM civillist', [_people_row()])]
    db = _install(monkeypatch, m, routes)
    asyncio.run(getattr(m, tool)(*args))
    person_sql = [sql for sql, _ in db.calls if '"EMPLOYEE NAME"' in sql]
    assert person_sql
    for sql in person_sql:
        tables = {t.lower() for t in re.findall(r'\b(?:FROM|JOIN)\s+"?([a-z_]\w*)', sql, re.I)}
        assert tables == {'civillist'}, f"a named-person query reads {tables}"
        cols = set(re.findall(r'"([A-Za-z][^"]*)"', sql.split('FROM')[0]))
        assert cols <= {'EMPLOYEE NAME', 'wegov-service-title-desc', 'wegov-org-name', 'SALARY RATE',
                        'CALENDAR YEAR'}, f"new personal columns returned: {cols}"


# ── get_job_details (defects 15, 39) ──────────────────────────────────────────

def _listing(ptype, **kw):
    r = {'Job ID': '786540', 'Business Title': 'Strategic Performance Analyst', 'Agency': 'DEPARTMENT FOR THE AGING',
         'Posting Type': ptype, 'Posting Date': '10/06/2026', 'Post Until': '05-DEC-2026',
         'Salary Range From': '87743', 'Salary Range To': '100904', 'Salary Frequency': 'Annual',
         'Title Code No': '21744', 'Job Description': 'x' * 7000, 'Minimum Qual Requirements': 'A degree.',
         '_posted': datetime.date(2026, 10, 6), '_until': datetime.date(2026, 12, 5), '_no_until': False,
         '_today': datetime.date(2026, 10, 12)}
    r.update(kw)
    return r


def test_job_details_says_open_or_closed_as_of_today(monkeypatch):
    m = _m()
    _install(monkeypatch, m, [('FROM nycjobs', [_listing('External'), _listing('Internal')])])
    out = asyncio.run(m.get_job_details('786540'))
    assert '**Open** as of October 12, 2026: Post Until December 5, 2026' in out
    _install(monkeypatch, m, [('FROM nycjobs', [_listing('External', _until=datetime.date(2026, 10, 10))])])
    out = asyncio.run(m.get_job_details('786540'))
    assert '**Closed** as of October 12, 2026' in out and 'October 10, 2026, has passed' in out
    _install(monkeypatch, m, [('FROM nycjobs', [_listing('External', _until=None, _no_until=True)])])
    assert 'no Post Until date is published' in asyncio.run(m.get_job_details('786540'))


def test_job_details_reads_every_listing_of_the_posting(monkeypatch):
    m = _m()
    db = _install(monkeypatch, m, [('FROM nycjobs', [_listing('External'), _listing('Internal')])])
    out = asyncio.run(m.get_job_details('786540'))
    assert 'Listed 2 times on the portal under this one Job ID (External and Internal)' in out
    assert db.calls and all('LIMIT 1' not in sql for sql, _ in db.calls)
    # a closed listing does not close a posting another listing keeps open
    _install(monkeypatch, m, [('FROM nycjobs', [_listing('External', _until=datetime.date(2026, 10, 1)),
                                               _listing('Internal')])])
    assert '**Open**' in asyncio.run(m.get_job_details('786540'))


def test_job_details_says_when_text_is_cut_and_links_the_posting(monkeypatch):
    m = _m()
    _install(monkeypatch, m, [('FROM nycjobs', [_listing('External')])])
    out = asyncio.run(m.get_job_details('786540'))
    assert 'https://cityjobs.nyc.gov/jobs?q=786540' in out
    assert '[Cut at 6,000 of 7,000 characters. Full posting: https://cityjobs.nyc.gov/jobs?q=786540]' in out
    assert 'x' * 6000 in out and 'x' * 6001 not in out
    assert 'A degree.' in out and 'A degree.…' not in out
