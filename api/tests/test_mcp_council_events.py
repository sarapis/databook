"""The Council member, hearing and City Record event tools state what the source says,
and say when a list is cut.

Measured on the live public MCP, 2026-10-12 ~22:45 New York, before the fix:
- get_recent_events(limit=30) printed 30 events under "30 shown" and stopped at 11-10;
  the source held 31 upcoming (the 11-17 LPC rule hearing dropped without a word)
  (#9). The DOT/FCRC hearing of 10-13 printed "10/13/2026 12:00:00 AM": the notice's
  event date carries no time (its text says 2:30pm) (#10).
- get_council_member("julie-menin") listed "Committee on Rules, Privileges and
  Elections", a post that ended 2026-01-15 (#26); get_council_member("lincoln-restler")
  listed "Caucus - Jewish Caucus" and "Caucus - Progressive Caucus" among 8 "Current
  Committee Assignments" (#25); neither printed a district, and "Lincoln Restler" was
  "not found" (#27).
- get_upcoming_hearings(days_ahead=3) printed 7 hearings as "Upcoming"; 5 of them
  (22718, 22721, 22722, 22726, 22727) are "Deferred" in their own Legistar files (#28).
- get_hearing_detail("22756", year=2025) -> "not found"; get_hearing_detail("22788")
  printed 157 "agenda items" in file order, opening with Invocation and Adoption of
  Minutes, repeating bills (#35).

Runs the real tools with GitHub and the database stubbed. Needs the `mcp` package.
"""
import asyncio
import importlib.util
import json
import os
import sys
from datetime import datetime, timezone

import pytest

if os.environ.get('REQUIRE_MCP') != '1':
    pytest.importorskip('mcp')

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, API)
import mcp_server  # noqa: E402


def _load(name):
    spec = importlib.util.spec_from_file_location(
        f'{name}_for_council_tests', os.path.join(API, 'modules', f'{name}.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


hc = _load('hearingcalendar')
cm = _load('councilmembers')

# 2026-10-12 22:45 New York = 2026-10-13 02:45 UTC: the measurement's moment.
NOW = datetime(2026, 10, 13, 2, 45, tzinfo=timezone.utc)
TODAY = hc.now_ny(NOW).date()


def _run(coro):
    r = asyncio.run(coro)
    return r if isinstance(r, str) else r.content[0].text


def _rec(body, title, start, end, member_type='PRIMARY COUNCIL MEMBERS'):
    return {'BodyName': body, 'Title': title, 'MemberType': member_type,
            'Start': f'{start}T00:00:00Z', 'End': f'{end}T00:00:00Z'}


RESTLER = {'ID': 7820, 'Slug': 'lincoln-restler', 'IsActive': True, 'FullName': 'Lincoln Restler',
           'Email': 'District33@council.nyc.gov', 'WWW': 'https://council.nyc.gov/lincoln-restler/',
           'DistrictOffice': {'Address': '410 Atlantic Avenue', 'City': 'Brooklyn ', 'State': 'NY', 'Zip': '11217'},
           'OfficeRecords': [
               _rec('City Council', 'Council Member', '2026-01-01', '2029-12-31'),
               _rec('Committee on Contracts', 'CHAIRPERSON', '2026-01-15', '2029-12-31'),
               _rec('Committee on Finance', 'Committee Member', '2026-01-15', '2029-12-31'),
               _rec('Caucus - Jewish Caucus', 'Council Member', '2026-06-11', '2029-12-31'),
               _rec('Caucus - Progressive Caucus', 'Council Member', '2026-06-11', '2029-12-31'),
               _rec('Brooklyn Delegation of the New York City Council ', 'Council Member', '2026-01-01', '2029-12-31'),
               _rec('Committee on Governmental Operations, State & Federal Legislation', 'CHAIRPERSON',
                    '2024-01-18', '2025-12-31'),
           ]}
MENIN = {'ID': 7803, 'Slug': 'julie-menin', 'IsActive': True, 'FullName': 'Julie Menin',
         'Email': 'SpeakerMenin@council.nyc.gov', 'WWW': 'https://council.nyc.gov/speaker/',
         'OfficeRecords': [
             _rec('City Council', 'The Speaker', '2026-01-01', '2029-12-31', 'PRIMARY SPEAKER'),
             # ended in January of THIS year: not a current post in October
             _rec('Committee on Rules, Privileges and Elections', 'Committee Member', '2026-01-07', '2026-01-15'),
             _rec('Committee of the Whole', 'The Speaker', '2026-01-01', '2029-12-31', 'PRIMARY SPEAKER'),
         ]}
PEOPLE = {'lincoln-restler': RESTLER, 'julie-menin': MENIN}

# ccmembers as the CSV loads it (prod column spelling and dates)
ROSTER = [
    {'Council Member Name': 'Lincoln Restler', 'Council Member ID': '7820', 'Term Start': '01/01/2026',
     'Term End': '12/31/2029', 'District': '33', 'Office ID': '5835'},
    {'Council Member Name': 'Lincoln Restler', 'Council Member ID': '7820', 'Term Start': '01/01/2024',
     'Term End': '12/31/2025', 'District': '33', 'Office ID': '5247'},
    {'Council Member Name': 'Julie Menin', 'Council Member ID': '7803', 'Term Start': '01/01/2026',
     'Term End': '12/31/2029', 'District': '5', 'Office ID': '5829'},
    {'Council Member Name': 'Stephen Levin', 'Council Member ID': '5000', 'Term Start': '01/01/2018',
     'Term End': '12/31/2021', 'District': '33', 'Office ID': '1'},
]

HEARING_FILES = [
    '2026-10-14_10_00_health_22725.json',
    '2026-10-14_13_00_disabilities_22726.json',          # Deferred in its own file
    '2026-10-15_13_00_sanitation-and-solid-waste-management_22756.json',
    '2026-10-08_13_25_city-council_22788.json',
]
EVENTS = {
    '22725': {'BodyName': 'Committee on Health', 'AgendaStatusName': 'Final', 'MinutesStatusName': 'Draft',
              'Items': [{'MatterFile': 'T2026-2545', 'MatterName': 'Oversight - Food Service', 'AgendaSequence': 1}]},
    '22726': {'BodyName': 'Committee on Disabilities', 'AgendaStatusName': 'Deferred',
              'MinutesStatusName': 'Deferred', 'Comment': 'Jointly with the Committee on Civil and Human Rights.',
              'Items': [{'MatterFile': 'T2026-2548', 'MatterName': 'Oversight topic', 'AgendaSequence': 1}]},
    '22756': {'BodyName': 'Committee on Sanitation and Solid Waste Management', 'AgendaStatusName': 'Final',
              'MinutesStatusName': 'Draft', 'Location': '250 Broadway - 8th Floor - Hearing Room 1',
              'Items': [  # file order is NOT agenda order
                  {'MatterFile': 'Int 0030-2026', 'MatterName': 'Stationary on-street containers', 'AgendaSequence': 2},
                  {'MatterFile': 'Int 0987-2026', 'MatterName': 'Associations request containers', 'AgendaSequence': 5},
                  {'MatterFile': 'T2026-2585', 'MatterName': 'Oversight - Waste Equity', 'AgendaSequence': 1},
              ]},
    '22788': {'BodyName': 'City Council', 'AgendaStatusName': 'Final', 'MinutesStatusName': 'Final',
              'Items': [
                  {'Title': 'Roll Call', 'AgendaSequence': 1, 'RollCallFlag': 1,
                   'RollCall': [{'FullName': 'Julie Menin', 'Value': 'Present'}]},
                  {'Title': 'Invocation', 'AgendaSequence': 2},
                  {'Title': 'Adoption of Minutes', 'AgendaSequence': 3},
                  {'Title': 'Report of the Committee on Education', 'AgendaSequence': 13},
                  {'MatterFile': 'Int 0684-2026', 'MatterName': 'Gifted and talented study', 'AgendaSequence': 14,
                   'ActionName': 'Approved by Council'},
                  {'MatterFile': 'Int 0684-2026', 'MatterName': 'Gifted and talented study', 'AgendaSequence': 51},
                  {'MatterFile': 'LU 0123-2026', 'MatterName': '158-06 Northern Boulevard', 'AgendaSequence': 0,
                   'MinutesSequence': 42, 'ActionName': 'Approved, by Council'},
                  {'MatterFile': 'M 0092-2026', 'MatterName': 'Studio 54 call-up', 'AgendaSequence': 8},
              ]},
}


@pytest.fixture
def stubbed(monkeypatch):
    calls = {'fetch': [], 'sql': []}
    state = {'crol_total': 45, 'roster': ROSTER}

    async def fetch(url):
        calls['fetch'].append(url)
        if 'api.github.com' in url and '/events/' in url:
            return [{'name': f} for f in HEARING_FILES] if url.endswith('/2026') else []
        name = url.rsplit('/', 1)[-1]
        if name == 'last_sync.json':
            return {'Events': '2026-10-12T20:45:52.007Z', 'Persons': '2026-09-03T14:38:21.49Z'}
        if '/people/' in url:
            return PEOPLE.get(name[:-5])
        if '/events/' in url:
            return EVENTS.get(name[:-5].rsplit('_', 1)[-1])
        return None

    def crol_row(i):
        day = 13 + i // 3
        times = ['12:00:00 AM', '01:00:00 PM', '07:30:00 PM']
        return {'EventDate': f'10/{day:02d}/2026 {times[i % 3]}', 'SectionName': 'Public Hearings and Meetings',
                'ShortTitle': f'Event {i}', 'RequestID': f'2026100{i:04d}', 'wegov-org-name': 'Transportation',
                'TypeOfNoticeDescription': 'Public Hearings', 'total': state['crol_total']}

    async def query(sql, *args):
        calls['sql'].append((sql, args))
        if 'ccmembers' in sql:
            return [{'j': json.dumps(r)} for r in state['roster']]
        if 'count(*) AS total' in sql:
            return [{'total': state['crol_total']}]
        if 'FROM crol' in sql:
            _, limit, offset = args
            return [crol_row(i) for i in range(offset, min(offset + limit, state['crol_total']))]
        return []

    real_now = hc.now_ny
    monkeypatch.setattr(hc, 'now_ny', lambda now=None: real_now(now or NOW))
    monkeypatch.setattr(mcp_server, 'hearingcalendar', hc)
    monkeypatch.setattr(mcp_server, 'councilmembers', cm)
    monkeypatch.setattr(mcp_server, '_fetch_json', fetch)
    monkeypatch.setattr(mcp_server, 'query', query)
    mcp_server._council_roster_cache.clear()
    yield calls, state
    mcp_server._council_roster_cache.clear()


# ── #9 get_recent_events says how many there are and where it cut ─────────────

def test_recent_events_states_the_total_and_the_cut(stubbed):
    calls, _ = stubbed
    out = _run(mcp_server.get_recent_events(limit=30))
    assert '45 in all; showing 1-30' in out, out
    assert '15 more upcoming events are not shown: call again with offset=30' in out
    sql, args = [c for c in calls['sql'] if 'FROM crol' in c[0]][0]
    assert args[0] == TODAY and str(TODAY) == '2026-10-12'     # today in New York, not the db's clock
    assert 'OFFSET $3' in sql and 'count(*) OVER ()' in sql

    rest = _run(mcp_server.get_recent_events(limit=30, offset=30))
    assert '45 in all; showing 31-45' in rest and 'not shown' not in rest

    whole = _run(mcp_server.get_recent_events(limit=5, offset=0))
    assert '45 in all; showing 1-5' in whole and '40 more upcoming events' in whole


def test_recent_events_all_shown_says_so(stubbed):
    _, state = stubbed
    state['crol_total'] = 3
    out = _run(mcp_server.get_recent_events(limit=10))
    assert '3 in all; showing all 3' in out and 'not shown' not in out


# ── #10 never a placeholder time ──────────────────────────────────────────────

def test_recent_events_never_prints_the_midnight_placeholder(stubbed):
    out = _run(mcp_server.get_recent_events(limit=6))
    assert '12:00:00 AM' not in out and '12:00 AM' not in out, out
    assert 'October 13, 2026 (no time in the notice' in out
    assert 'October 13, 2026, 1:00 pm ET' in out and 'October 13, 2026, 7:30 pm ET' in out


def test_city_record_time_parsing():
    assert mcp_server._city_record_when('10/14/2026 01:00:00 PM') == 'October 14, 2026, 1:00 pm ET'
    assert mcp_server._city_record_when('10/14/2026 12:30:00 PM') == 'October 14, 2026, 12:30 pm ET'
    assert 'no time' in mcp_server._city_record_when('10/13/2026 12:00:00 AM')
    assert 'no time' in mcp_server._city_record_when('10/13/2026')


def test_recent_events_orders_by_time_within_a_day():
    src = open(os.path.join(API, 'mcp_server.py'), encoding='utf-8').read()
    body = src[src.index('async def get_recent_events'):src.index('def _city_record_when')]
    assert "to_timestamp(right(\"EventDate\", 11), 'HH12:MI:SS AM')::time" in body


# ── #25 caucuses are not committee assignments ───────────────────────────────

def test_body_kinds_come_from_the_bodys_own_name():
    assert cm.body_kind('Caucus - Progressive Caucus') == 'caucus'
    assert cm.body_kind('Committee on Contracts') == 'committee'
    assert cm.body_kind('Committee of the Whole') == 'committee'
    assert cm.body_kind('Subcommittee on Zoning and Franchises') == 'subcommittee'
    assert cm.body_kind('Brooklyn Delegation of the New York City Council ') == 'delegation'
    assert cm.body_kind('Minority (Republican) Conference of the Council of the City of New York') == 'conference'
    assert cm.body_kind('Task Force to Combat Antisemitism') == 'task force'
    assert cm.body_kind('City Council') == 'council'


def test_member_profile_lists_caucuses_apart_from_committees(stubbed):
    out = _run(mcp_server.get_council_member('lincoln-restler'))
    committees = out[out.index('Committee assignments'):out.index('Caucus memberships')]
    assert 'Committee on Contracts' in committees and 'Caucus' not in committees, out
    assert 'Caucus memberships (member groups, not committee assignments) (2)' in out
    assert 'Borough delegation (1)' in out
    assert 'Chairperson: Committee on Contracts' in out


# ── #26 current means today is inside the post's dates ───────────────────────

def test_a_post_that_ended_earlier_this_year_is_not_current():
    rules = MENIN['OfficeRecords'][1]
    assert not cm.is_current(rules, TODAY)
    posts = cm.current_posts(MENIN, TODAY)
    assert [b for _, b in posts['committee']] == ['Committee of the Whole']
    assert cm.is_current(rules, datetime(2026, 1, 10).date())


def test_menins_ended_rules_seat_is_not_printed(stubbed):
    out = _run(mcp_server.get_council_member('julie-menin'))
    assert 'Rules, Privileges and Elections' not in out, out
    assert 'Role: The Speaker' in out and 'The Speaker: Committee of the Whole' in out
    restler = _run(mcp_server.get_council_member('lincoln-restler'))
    assert 'Governmental Operations' not in restler     # ended 2025-12-31


# ── #27 district printed; found by district or name ──────────────────────────

def test_member_found_by_district_and_district_printed(stubbed):
    out = _run(mcp_server.get_council_member(district=33))
    assert '**Lincoln Restler**' in out and 'District: **33**' in out, out
    assert 'term January 1, 2026 to December 31, 2029' in out
    assert 'Stephen Levin' not in out                    # a former holder of the seat


def test_member_found_by_name_or_full_name(stubbed):
    for kw in ({'name': 'Restler'}, {'name': 'lincoln restler'}, {'slug': 'Lincoln Restler'}):
        out = _run(mcp_server.get_council_member(**kw))
        assert '**Lincoln Restler**' in out and 'District: **33**' in out, (kw, out)
    menin = _run(mcp_server.get_council_member('julie-menin'))
    assert 'District: **5**' in menin


def test_roster_parses_either_column_spelling():
    socrata = [{'name': 'Julie Menin', 'council_member_id': '7803', 'term_start': '2026-01-01T00:00:00.000',
                'term_end': '2029-12-31T00:00:00.000', 'district': '5', 'office_id': '5829'}]
    for rows in (socrata, ROSTER[2:3]):
        r = cm.parse_roster(rows)[0]
        assert (r['name'], r['person_id'], r['district'], str(r['start'])) == ('Julie Menin', '7803', 5, '2026-01-01')


def test_ambiguous_name_lists_candidates_and_bad_district_says_so(stubbed):
    _, state = stubbed
    state['roster'] = ROSTER + [{'Council Member Name': 'Lincoln Other', 'Council Member ID': '9', 'Term Start':
                                 '01/01/2026', 'Term End': '12/31/2029', 'District': '9', 'Office ID': '2'}]
    out = _run(mcp_server.get_council_member(name='Lincoln'))
    assert "matches 2 people" in out and 'District 33' in out and 'District 9' in out, out
    assert 'no Council District 52' in _run(mcp_server.get_council_member(district=52))


def test_unreadable_roster_says_so_not_a_blank_district(stubbed, monkeypatch):
    async def broken(sql, *args):
        raise RuntimeError('relation "ccmembers" does not exist')
    monkeypatch.setattr(mcp_server, 'query', broken)
    out = _run(mcp_server.get_council_member('lincoln-restler'))
    assert 'District: not available' in out and 'Committee on Contracts' in out


# ── #28 a deferred hearing is never listed as upcoming ───────────────────────

def test_deferred_hearing_is_labelled_and_the_calendar_linked(stubbed):
    out = _run(mcp_server.get_upcoming_hearings(days_ahead=3))
    line = [ln for ln in out.splitlines() if 'Committee on Disabilities' in ln][0]
    assert line.startswith('- DEFERRED'), out
    health = [ln for ln in out.splitlines() if 'Committee on Health' in ln][0]
    assert health.startswith('- Upcoming')
    assert '1 of them is marked DEFERRED' in out
    assert hc.CALENDAR_URL in out and 'October 12, 2026, 4:45 pm' in out
    assert 'no separate cancelled status' in out


def test_event_status_reads_the_events_own_field():
    assert hc.event_status(EVENTS['22726']) == 'deferred'
    assert hc.event_status(EVENTS['22725']) == ''
    assert hc.event_status(None) == 'unknown'


def test_hearing_detail_says_deferred(stubbed):
    out = _run(mcp_server.get_hearing_detail('22726'))
    assert 'DEFERRED' in out and 'Jointly with the Committee on Civil and Human Rights' in out


# ── #35 found without the year; agenda matters only, in agenda order ─────────

def test_hearing_detail_found_without_or_with_the_wrong_year(stubbed):
    out = _run(mcp_server.get_hearing_detail('22756', year=2025))
    assert 'not found' not in out and 'Committee on Sanitation' in out, out
    assert 'Found in the 2026 calendar, not 2025' in out
    assert 'Committee on Sanitation' in _run(mcp_server.get_hearing_detail('22756'))
    missing = _run(mcp_server.get_hearing_detail('99999'))
    assert 'not on the Council' in missing and '2026' in missing and '2025' in missing


def test_hearing_detail_lists_matters_in_agenda_order(stubbed):
    out = _run(mcp_server.get_hearing_detail('22756'))
    assert out.index('T2026-2585') < out.index('Int 0030-2026') < out.index('Int 0987-2026'), out
    assert '1. **T2026-2585**' in out and 'Agenda (3 matters, in agenda order)' in out


def test_stated_meeting_drops_procedure_and_repeats(stubbed):
    out = _run(mcp_server.get_hearing_detail('22788'))
    agenda = out[out.index('## Agenda'):out.index('**Attendance**')]
    for proc in ('Invocation', 'Adoption of Minutes', 'Report of the Committee on Education', 'Roll Call'):
        assert proc not in agenda.split('(4 procedural')[0], (proc, out)
    assert agenda.count('Int 0684-2026') == 1 and 'Approved by Council' in agenda
    assert agenda.index('M 0092-2026') < agenda.index('Int 0684-2026') < agenda.index('LU 0123-2026')
    assert 'not on the printed agenda (1)' in agenda
    assert '4 procedural entries' in agenda and '1 repeat listing' in agenda
    assert 'Agenda (2 matters' in agenda
    assert '**Attendance** (1 present' in out


def test_hearing_brief_also_finds_the_event_without_the_year(stubbed, monkeypatch):
    async def ds_get(path, **params):
        return {}
    monkeypatch.setattr(mcp_server, '_ds_get', ds_get)
    out = _run(mcp_server.get_hearing_briefing('22788', year=2025))
    assert 'not on the Council' not in out and 'Invocation' not in out
