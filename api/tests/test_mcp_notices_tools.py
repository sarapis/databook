"""The City Record notice tools: every date says what it is, a hearing says when and
where it is HELD, the State court is never printed as the US Supreme Court, "..." only
on a cut title, and the docs say what is searched and counted.

Measured 2026-10-12 on the public MCP, before the fix (defects of the notices tools):
- #3  search_notices(section="Court Notices") printed "Agency: Supreme Court of the
      United States" on 5 of 5 rows. All 153 crol rows under org 170030002 are Court
      Notices with AgencyName "Supreme Court" (condemnation proceedings in the NYS
      Supreme Court of a county); 78 say "Supreme Court of the State of New York" in
      their text and none names the United States court.
- #8  The DCAS lease hearing 20261002028 printed only "**10/09/2026**" (its
      publication date); it is held 11/10/2026 10:00 AM. No tool printed a location.
- #36 search_notices' docstring said "title or description"; it searches the title.
- #37 "Spring Creek..." - every title ended in "..." though whole.
- #38 get_notice_stats did not say its 30-day counts are by publication date.

Runs the real tools with the database stubbed. Needs the `mcp` package (skipped
without it, as test_mcp_hearing_tools.py).
"""
import asyncio
import importlib.util
import os
import sys

import pytest

if os.environ.get('REQUIRE_MCP') != '1':
    pytest.importorskip('mcp')

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, API)
import mcp_server  # noqa: E402

_spec = importlib.util.spec_from_file_location('crolnotice_for_tests', os.path.join(API, 'modules', 'crolnotice.py'))
cn = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cn)

MCP = open(os.path.join(API, 'mcp_server.py'), encoding='utf-8').read()

_BLANK_EVENT = {'EventDate': '', 'EventBuildingName': '', 'EventStreetAddress1': '', 'EventStreetAddress2': '',
                'EventCity': '', 'EventStateCode': '', 'EventZipCode': ''}

DCAS = dict(_BLANK_EVENT, **{
    'StartDate': '10/09/2026', 'SectionName': 'Public Hearings and Meetings',
    'ShortTitle': 'Notice of a Public Hearing in the matter of DCAS consenting to a proposed option to renew a '
                  'lease in the borough of Manhattan',
    'RequestID': '20261002028', 'wegov-org-name': 'Department of Citywide Administrative Services',
    'wegov-org-id': '170010819', 'TypeOfNoticeDescription': 'Public Hearings',
    'EventDate': '11/10/2026 10:00:00 AM', 'EventBuildingName': 'Municipal Building',
    'EventStreetAddress1': '1 Centre Street', 'EventCity': 'New York', 'EventStateCode': 'NY',
    'EventZipCode': '10007'})
COURT = dict(_BLANK_EVENT, **{
    'StartDate': '08/27/2026', 'SectionName': 'Court Notices',
    'ShortTitle': 'PRATT AVENUE RETAINING WALL', 'RequestID': '20250827007',
    'wegov-org-name': 'Supreme Court of the United States', 'wegov-org-id': '170030002',
    'TypeOfNoticeDescription': 'Notice of Petition'})
SPRING = dict(_BLANK_EVENT, **{
    'StartDate': '09/18/2026', 'SectionName': 'Public Hearings and Meetings', 'ShortTitle': 'Spring Creek',
    'RequestID': '20260827021', 'wegov-org-name': 'Department of Housing Preservation and Development',
    'wegov-org-id': '170010806', 'TypeOfNoticeDescription': 'Public Hearings',
    'EventDate': '10/14/2026 12:00:00 AM'})
RULE = dict(_BLANK_EVENT, **{
    'StartDate': '10/05/2026', 'SectionName': 'Agency Rules', 'ShortTitle': 'Notice of Adoption',
    'RequestID': '20261005002', 'wegov-org-name': 'Department of Sanitation', 'wegov-org-id': '170010827',
    'TypeOfNoticeDescription': 'Adopted Rules'})


@pytest.fixture
def stubbed(monkeypatch):
    calls = []

    async def query(sql, *args):
        calls.append((sql, args))
        if 'GROUP BY "SectionName"' in sql:
            return [{'SectionName': 'Procurement', 'count': 314}, {'SectionName': 'Public Hearings and Meetings',
                                                                    'count': 40}]
        return [DCAS, COURT, SPRING, RULE]

    monkeypatch.setattr(mcp_server, 'query', query)
    monkeypatch.setattr(mcp_server, 'crolnotice', cn)
    return calls


def _run(coro):
    r = asyncio.run(coro)
    return r if isinstance(r, str) else r.content[0].text


def _entry(out, rid):
    """The lines of the one notice whose ID is rid."""
    blocks = out.split('\n- ')
    hit = [b for b in blocks if f'ID: {rid}' in b]
    assert len(hit) == 1, (rid, out)
    return hit[0]


# ── #3: the State court, never the US Supreme Court ──────────────────────────

def test_a_court_notice_never_prints_the_us_supreme_court(stubbed):
    out = _run(mcp_server.search_notices(section='Court Notices'))
    court = _entry(out, '20250827007')
    assert 'Agency: New York State Supreme Court' in court
    assert 'Agency: Supreme Court of the United States' not in out
    # the other agencies are untouched
    assert 'Agency: Department of Citywide Administrative Services' in _entry(out, '20261002028')


def test_the_rule_keys_on_the_register_id_not_the_name():
    assert cn.agency_name({'wegov-org-id': 170030002, 'wegov-org-name': 'whatever'}).startswith(
        'New York State Supreme Court')
    assert cn.agency_name({'wegov-org-id': '170020056', 'wegov-org-name': 'NYS Supreme Court - First'}) == \
        'NYS Supreme Court - First'
    assert cn.agency_name({}) == 'N/A'


def test_the_org_listing_for_the_mis_mapped_id_says_whose_notices_they_are(stubbed):
    out = _run(mcp_server.get_organization_notices(170030002))
    head = out.split('\n- ')[0]
    assert 'New York State Supreme Court' in head and 'in error' in head
    other = _run(mcp_server.get_organization_notices(170010827))
    assert 'Supreme Court' not in other.split('\n- ')[0]


# ── #8: every date says what it is; a hearing says when and where it is held ──

def test_search_notices_labels_publication_and_prints_when_and_where_a_hearing_is_held(stubbed):
    out = _run(mcp_server.search_notices(section='Public Hearings'))
    dcas = _entry(out, '20261002028')
    assert '**Published October 9, 2026**' in dcas
    assert 'Held on: November 10, 2026, 10:00 am (the event date, not the publication date)' in dcas
    assert 'Where: Municipal Building, 1 Centre Street, New York, NY 10007' in dcas
    # a notice with no event gets no "Held" line
    assert 'Held on' not in _entry(out, '20261005002')
    assert '**Published October 5, 2026**' in _entry(out, '20261005002')


def test_get_organization_notices_labels_publication_and_prints_the_event(stubbed):
    out = _run(mcp_server.get_organization_notices(170010819))
    dcas = _entry(out, '20261002028')
    assert '**Published October 9, 2026**' in dcas and 'Held on: November 10, 2026, 10:00 am' in dcas
    assert 'Where: Municipal Building' in dcas
    assert 'Type: Public Hearings' in dcas, 'the field it printed before is kept'


def test_midnight_is_no_time_given_and_a_missing_place_is_said():
    assert cn.event_when('10/14/2026 12:00:00 AM') == '10/14/2026 (no time given)'
    assert cn.event_when('10/14/2026 07:30:00 PM') == '10/14/2026 7:30 PM'
    assert cn.event_when('') == ''
    line = cn.event_line(SPRING)
    assert 'Held on: 10/14/2026 (no time given)' in line and "Where: not given" in line


def test_both_tools_select_the_event_columns():
    for name in ('search_notices', 'get_organization_notices'):
        n = MCP.index(f'async def {name}(')
        body = MCP[n:MCP.index('\n@mcp.tool(', n)]
        assert '{crolnotice.EVENT_COLUMNS}' in body and '_notice_entry(r' in body, name
    for col in ('EventDate', 'EventBuildingName', 'EventStreetAddress1', 'EventCity', 'EventZipCode'):
        assert f'"{col}"' in cn.EVENT_COLUMNS


# ── #36: the description says what is searched ───────────────────────────────

def test_search_notices_says_it_searches_the_title_only(stubbed):
    n = MCP.index('async def search_notices(')
    doc = MCP[n:MCP.index('"""', MCP.index('"""', n) + 3)]
    assert 'title or description' not in doc
    assert 'TITLE' in doc and 'description is not searched' in doc
    _run(mcp_server.search_notices(query_text='lease'))
    sql = stubbed[-1][0]
    assert '"ShortTitle" ILIKE' in sql and 'AdditionalDescription' not in sql.split('WHERE', 1)[1]


# ── #37: "..." only on a cut title ───────────────────────────────────────────

def test_a_whole_title_has_no_ellipsis_and_a_cut_one_does(stubbed):
    out = _run(mcp_server.search_notices())
    assert '\n  Spring Creek\n' in _entry(out, '20260827021') + '\n'
    assert 'Spring Creek...' not in out
    long = cn.title({'ShortTitle': 'x' * (cn.TITLE_CHARS + 5)})
    assert long.endswith('...') and len(long) == cn.TITLE_CHARS + 3
    assert cn.title({'ShortTitle': 'x' * cn.TITLE_CHARS}) == 'x' * cn.TITLE_CHARS
    org = _run(mcp_server.get_organization_notices(170010806))
    assert 'Spring Creek...' not in org


# ── #38: the stats say they count by publication date ────────────────────────

def test_notice_stats_say_they_count_by_publication_date(stubbed):
    out = _run(mcp_server.get_notice_stats())
    assert 'by publication date' in out.split('\n')[0]
    assert 'Total: 354 notices' in out, 'the figure printed before is kept'
    assert 'not the day a hearing or meeting is held' in out
    n = MCP.index('async def get_notice_stats(')
    assert 'PUBLICATION' in MCP[n:n + 500]
