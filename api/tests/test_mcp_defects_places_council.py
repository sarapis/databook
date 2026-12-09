"""The MCP defects of 2026-12-02 in the buildings, Council member, bill and housing tools.

Found by calling the live public MCP that day:
- get_owner / get_building printed the board of 305 East 108th Street (Magnolia Mansion Condominium, BBL
  1016807501) a "portfolio" of 200 buildings linked only through a shared HPD head officer, and "registrations 1
  buildings" beside it (api2's `registrations` is the lot's HPD registrations, not buildings).
- get_council_member listed a renamed committee twice as a current post (Gale Brewer: "Subcommittee on Senior
  Centers and Food Security" and "... Food Insecurity").
- get_legislation_detail printed "Withdrawn" twice for Int 1201-2026 and counted "(by request of the Brooklyn
  Borough President)" as one of Int 0994-2024's 31 sponsors.
- get_housing_development(kinds="demolitions") said "New buildings and demolitions among them" over demolition
  jobs only, and nothing on its lines said the kind filter applied.

The pure rules are tested by path (conftest mocks `modules`); the tools over stubs, with the `mcp` package.
"""
import asyncio
import importlib.util
import json
import os
import sys
from datetime import date, datetime, timezone

import pytest

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))


def _load(name):
    spec = importlib.util.spec_from_file_location(f'{name}_for_places_council_tests',
                                                  os.path.join(API, 'modules', f'{name}.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cb = _load('councilbills')
cm = _load('councilmembers')

TODAY = date(2026, 12, 3)


def _rec(body, title='Committee Member', start='2026-01-15T00:00:00Z', end='2029-12-31T00:00:00Z', body_id=None):
    return {'BodyName': body, 'Title': title, 'Start': start, 'End': end, 'BodyID': body_id}


# Gale A. Brewer's current records as the mirror held them on 2026-12-03 (trimmed)
BREWER = {'ID': 7631, 'FullName': 'Gale A. Brewer', 'Slug': 'gale-a-brewer', 'OfficeRecords': [
    _rec('City Council', 'Council Member', '2026-01-01T00:00:00Z', body_id=1),
    _rec('Committee on Education', body_id=9),
    _rec('Committee on Governmental Operations, State & Federal Legislation', 'CHAIRPERSON', end='2026-01-16T00:00:00Z',
         body_id=5293),
    _rec('Committee on Governmental Operations, State & Federal Legislation', 'CHAIRPERSON', body_id=5293),
    _rec('Subcommittee on Senior Centers and Food Insecurity', start='2026-01-16T00:00:00Z', body_id=5272),
    _rec('Subcommittee on Early Childhood Education', body_id=5313),
    _rec('Subcommittee on Senior Centers and Food Security', body_id=5104),
]}
CULTURAL_OLD = 'Committee on Cultural Affairs, Libraries and International Intergroup Relations'
CULTURAL_NEW = 'Committee on Cultural Affairs, Libraries and International Relations'
STEVENS = {'ID': 7777, 'FullName': 'Althea V.  Stevens', 'OfficeRecords': [
    _rec(CULTURAL_OLD, start='2026-01-30T00:00:00Z', body_id=5105),
    _rec(CULTURAL_NEW, start='2026-01-30T00:00:00Z', body_id=5316),
    _rec('Committee on Education', body_id=9),
    _rec('Committee on Higher Education', body_id=15),
]}


# ── get_council_member: a renamed body is one post ───────────────────────────

def test_a_renamed_body_is_one_group_and_similar_distinct_bodies_are_not():
    assert cm.renamed_groups(BREWER, TODAY) == [['Subcommittee on Senior Centers and Food Insecurity',
                                                 'Subcommittee on Senior Centers and Food Security']]
    assert cm.renamed_groups(STEVENS, TODAY) == [[CULTURAL_OLD, CULTURAL_NEW]], \
        'Education and Higher Education are two bodies (0.86), the cultural rename one (0.93)'


def test_the_name_that_last_met_is_kept_and_the_other_said():
    # the 2026 hearings: "Food Security" met 2026-02-19; the "Food Insecurity" body last met in 2023
    met = {'Subcommittee on Senior Centers and Food Security': datetime(2026, 2, 19, tzinfo=timezone.utc),
           'Subcommittee on Senior Centers and Food Insecurity': datetime(2023, 5, 1, tzinfo=timezone.utc)}
    subs = cm.current_posts(BREWER, TODAY, met)['subcommittee']
    assert len(subs) == 2, subs
    senior = [b for _, b in subs if 'Senior' in b]
    assert senior == ['Subcommittee on Senior Centers and Food Security (Legistar also lists this post under '
                      'another name: Subcommittee on Senior Centers and Food Insecurity)']
    # the other way round for the cultural rename: the newer body met last
    met = {CULTURAL_NEW: datetime(2026, 10, 19, tzinfo=timezone.utc), CULTURAL_OLD: datetime(2025, 12, 1, tzinfo=timezone.utc)}
    com = [b for _, b in cm.current_posts(STEVENS, TODAY, met)['committee']]
    assert len(com) == 3 and com[0].startswith(CULTURAL_NEW + ' (Legistar also lists'), com


def test_with_no_meeting_to_decide_both_names_are_one_post():
    subs = cm.current_posts(BREWER, TODAY)['subcommittee']
    assert len(subs) == 2
    assert ('Subcommittee on Senior Centers and Food Insecurity / Subcommittee on Senior Centers and Food Security '
            '(one body listed under two names on Legistar)') in [b for _, b in subs]


def test_one_body_recorded_twice_under_one_name_is_one_post_and_keeps_the_chair():
    p = {'OfficeRecords': [_rec('Committee on Contracts'), _rec('Committee on Contracts', 'CHAIRPERSON')]}
    assert cm.current_posts(p, TODAY)['committee'] == [('Chairperson', 'Committee on Contracts')]


# ── get_legislation_detail: a repeated entry once; "by request of" is not a sponsor ──

WITHDRAWN_1201 = [
    {'Date': '2026-11-19T13:20:00Z', 'Action': 'Introduced by Council', 'BodyName': 'City Council'},
    {'Date': '2026-11-19T13:25:00Z', 'Action': 'Withdrawn', 'BodyName': 'City Council', 'ID': 444156},
    {'Date': '2026-11-19T13:30:00Z', 'Action': 'Withdrawn', 'BodyName': 'City Council', 'ID': 444500, 'EventID': 22897},
]


def test_a_repeated_action_on_one_day_by_one_body_is_one_event():
    out = cb.dedupe_history(WITHDRAWN_1201)
    assert [h['Action'] for h in out] == ['Introduced by Council', 'Withdrawn']
    assert out[1]['EventID'] == 22897, 'the agenda entry is kept'


def test_the_same_action_by_two_bodies_or_on_two_days_stays():
    h = [{'Date': '2026-09-18T11:00:00Z', 'Action': 'Amended by Committee', 'BodyName': 'Committee on Finance'},
         {'Date': '2026-09-18T11:00:00Z', 'Action': 'Amended by Committee', 'BodyName': 'Committee on Aging'},
         {'Date': '2026-10-22T10:00:00Z', 'Action': 'Amended by Committee', 'BodyName': 'Committee on Finance'}]
    assert cb.dedupe_history(h) == h


def test_two_roll_calls_are_two_votes_and_a_roll_call_beats_a_bare_entry():
    v = [{'Vote': 'Affirmative'}]
    two = [{'Date': '2026-03-10T13:30:00Z', 'Action': 'Approved by Council', 'BodyName': 'City Council', 'Votes': v},
           {'Date': '2026-03-10T13:40:00Z', 'Action': 'Approved by Council', 'BodyName': 'City Council', 'Votes': v}]
    assert len(cb.dedupe_history(two)) == 2
    bare_first = [dict(two[0], Votes=None, EventID=1), two[1]]
    assert cb.dedupe_history(bare_first) == [two[1]]
    assert cb.dedupe_history([two[0], dict(two[1], Votes=None, EventID=1)]) == [two[0]]


def test_by_request_of_and_in_conjunction_with_are_not_sponsors():
    people, notes = cb.split_sponsors(['Lincoln Restler', 'Public Advocate Jumaane Williams',
                                       '(by request of the Brooklyn Borough President)',
                                       '(in conjunction with the Manhattan Borough President)', ''])
    assert people == ['Lincoln Restler', 'Public Advocate Jumaane Williams']
    assert notes == ['by request of the Brooklyn Borough President',
                     'in conjunction with the Manhattan Borough President']


# ── the tools, over stubs ────────────────────────────────────────────────────

def _mcp():
    if os.environ.get('REQUIRE_MCP') != '1':
        pytest.importorskip('mcp')
    sys.path.insert(0, API)
    import mcp_server
    return mcp_server


def _run(coro):
    r = asyncio.run(coro)
    return r if isinstance(r, str) else r.content[0].text


BILL = {'File': 'Int 1201-2026', 'Name': 'A bill', 'Title': 'A Local Law', 'StatusName': 'Withdrawn',
        'BodyName': 'City Council', 'IntroDate': '2026-11-19T00:00:00Z',
        'Sponsors': [{'FullName': 'Lincoln Restler'}, {'FullName': 'Sandy Nurse'},
                     {'FullName': '(by request of the Brooklyn Borough President)'}],
        'History': WITHDRAWN_1201}


def test_detail_prints_withdrawn_once_and_counts_people_only(monkeypatch):
    mcp_server = _mcp()

    async def sync():
        return None

    async def fetch(url):
        assert url == 'https://intro.nyc/1201-2026.json'
        return BILL
    monkeypatch.setattr(mcp_server, 'councilbills', cb)    # conftest mocks `modules`
    monkeypatch.setattr(mcp_server, '_bill_sync', sync)
    monkeypatch.setattr(mcp_server, '_fetch_json', fetch)
    out = _run(mcp_server.get_legislation_detail('Int 1201-2026'))
    hist = out[out.index('**Legislative history**'):]
    assert hist.count(': Withdrawn (City Council)') == 1, hist
    assert '(all 2 events; 1 repeated entry of the same action, day and body shown once)' in hist
    assert '**Sponsors (2):**' in out
    assert 'Introduced by request of the Brooklyn Borough President (not counted as a sponsor)' in out
    assert '  - (by request of' not in out


OWNER = {'available': True, 'found': True, 'bbl': '1016807501',
         'landlord': {'corp': 'Magnolia Mansion Condominium', 'head_officer': 'Chris Swensen',
                      'business_address': '385 5th Ave, New York NY 10016', 'registrations': 1},
         'corporate': None, 'vendor': None,
         'totals': {'buildings': 200, 'units': 4456, 'units_known': 199, 'open_violations': 1051,
                    'total_violations': 2870, 'evictions': 7},
         'lots_available': True, 'unread': [],
         'buildings': [{'bbl': '1016807501', 'address': '305 EAST 108 STREET', 'bin': '1074279', 'units': 33,
                        'open_violations': 81}]}
BUILDING = {'available': True, 'found': True, 'bin': '1074279', 'bbl': '1016807501', 'address': '305 EAST 108 STREET',
            'borough': 'MN', 'pluto_available': True, 'building': {'building_class': 'RM'},
            'housing': {'available': False}, 'unread': [],
            'owner': {'landlord': OWNER['landlord'], 'corporate': None, 'vendor': None,
                      'portfolio': {'building_count': 200, 'units_total': 4456, 'units_known': 199,
                                    'units_capped': False, 'more': 199,
                                    'buildings': [{'bbl': '1012150056', 'address': '160 WEST 85 STREET',
                                                   'bin': '1032133', 'units': 60, 'open_violations': 69}]}}}
HOUSING = {'available': True, 'projects': 13631, 'added': 0, 'removed': 30067, 'placed': 13631, 'source': 'HDB'}
PERMITS = {'available': True, 'jobs': 1371, 'added': 0, 'removed': 1656, 'placed': 1367, 'since': '2025-11-30',
           'to': '2026-11-30', 'source': 'DOB NOW'}


@pytest.fixture
def ds(monkeypatch):
    mcp_server = _mcp()
    data = {'/get/owner/1016807501': OWNER, '/get/building/1074279': BUILDING,
            '/get/map/housing/stats': HOUSING, '/get/map/permits/stats': PERMITS}

    async def ds_get(path, **params):
        return data.get(path)
    monkeypatch.setattr(mcp_server, '_ds_get', ds_get)
    return mcp_server


def test_owner_says_the_buildings_are_linked_by_contacts_not_held(ds):
    out = _run(ds.get_owner(bbl='1016807501'))
    assert 'Buildings in this portfolio' not in out
    # wording since the owner / management split (owner, 2026-12-04; test_management_portfolio.py)
    assert 'Buildings linked through shared owner-side registration contacts: 200 (every linked building, no cap)' in out
    assert 'not a list of buildings the owner holds' in out
    assert 'condominium or co-op board, whose head officer is usually its managing agent' in out
    assert 'its management portfolio' in out
    assert '1 HPD registration on file for this lot' in out


def test_building_never_calls_registrations_buildings(ds):
    out = _run(ds.get_building('1074279'))
    assert 'registrations 1 buildings' not in out and '1 HPD registration on file for this lot' in out
    assert "this owner's registrations cover" not in out
    assert '- Owner portfolio: 200 buildings, 4,456 units, linked to this one because their HPD registrations' in out
    assert 'managing agent' in out, 'building class RM is a condominium'
    assert 'All buildings in the owner portfolio: https://databook.nyc/owner/1016807501' in out


def test_a_non_condo_owner_gets_no_managing_agent_caveat(ds):
    assert ds._bld_portfolio_caveat('ACME REALTY LLC', 'C1') == ''
    assert ds._bld_portfolio_caveat('100 Main Owners Corp') != ''
    assert ds._bld_portfolio_caveat('X LLC', 'D4') != ''


def test_housing_kinds_filter_is_said_on_every_line(ds):
    out = _run(ds.get_housing_development(kinds='demolitions'))
    assert 'New buildings and demolitions among them' not in out
    assert 'Demolitions among them: 0 homes added, 1,656 removed.' in out
    assert '**City Planning\'s Housing Database** (projects, demolitions only):' in out
    assert '**DOB permits** (one row per JOB, demolitions only):' in out
    assert 'citywide totals for demolitions only' in out
    assert "An alteration's homes" not in out, 'no alteration in the figures'
    out = _run(ds.get_housing_development(kinds='new buildings'))
    assert 'New buildings among them:' in out
    out = _run(ds.get_housing_development())
    assert 'only' not in out and 'New buildings and demolitions among them:' in out
    assert "An alteration's homes are DOB's form entries" in out


def test_renamed_committee_printed_once_by_the_tool(monkeypatch):
    mcp_server = _mcp()
    sql = []

    async def roster():
        return [], None

    async def person(slug):
        return BREWER if slug == 'gale-a-brewer' else None

    async def query(q, *args):
        sql.append((q, args))
        return [{'body_name': 'Subcommittee on Senior Centers and Food Security',
                 'last': datetime(2026, 2, 19, tzinfo=timezone.utc)}]
    monkeypatch.setattr(mcp_server, '_council_roster', roster)
    monkeypatch.setattr(mcp_server, '_fetch_person', person)
    monkeypatch.setattr(mcp_server, 'query', query)
    hc = _load('hearingcalendar')
    monkeypatch.setattr(hc, 'now_ny', lambda now=None: datetime(2026, 12, 3, 12, 0))
    monkeypatch.setattr(mcp_server, 'hearingcalendar', hc)
    monkeypatch.setattr(mcp_server, 'councilmembers', cm)
    out = _run(mcp_server.get_council_member('gale-a-brewer'))
    assert 'Subcommittee assignments (2):' in out, out
    assert out.count('Senior Centers') == 2 and 'under another name: Subcommittee on Senior Centers and Food Insecurity' in out
    assert 'council_hearings' in sql[0][0] and sorted(sql[0][1][0]) == sorted(
        ['Subcommittee on Senior Centers and Food Insecurity', 'Subcommittee on Senior Centers and Food Security'])
    assert json.dumps(out).count('Governmental Operations') == 1
