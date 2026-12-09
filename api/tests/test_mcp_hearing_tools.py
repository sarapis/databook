"""The Council hearing tools: upcoming is from NOW in New York, soonest first, counted
truthfully; a hearing brief attaches only the agency its committee oversees.

Measured 2026-10-12 21:13 UTC on prod, before the fix:
- get_upcoming_hearings() sorted its window oldest first and cut it at 25: the window
  held 47 events, the tool printed 15 past + 10 upcoming and stopped at 10-16 under a
  header announcing "Oct 05 – Oct 26" (Land Use 10-21 and the Stated Meeting 10-22
  missing); it compared events at midnight on the server's UTC clock, so a hearing
  later today was "past".
- get_hearing_briefing("22756"), a Sanitation hearing, matched agencies by keyword ->
  ILIKE '%DEP%' and printed DOT's $998M camera contract, CDW's $3B citywide IT master
  and "1918 open positions"; its budget and capital blocks failed silently.

Runs the real tools with GitHub, the database and the api stubbed. Needs the `mcp`
package (skipped without it, as test_mcp_procurement_pages.py).
"""
import asyncio
import importlib.util
import os
import sys
from datetime import datetime, timezone

import pytest

if os.environ.get('REQUIRE_MCP') != '1':
    pytest.importorskip('mcp')

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, API)
import mcp_server  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    'hearingcalendar_for_tests', os.path.join(API, 'modules', 'hearingcalendar.py'))
hc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hc)

# 2026-10-12 21:13 UTC = 17:13 in New York: the measurement's moment.
NOW = datetime(2026, 10, 12, 21, 13, tzinfo=timezone.utc)

FILES = [
    '2026-10-06_10_00_fire-and-emergency-management_22694.json',
    '2026-10-08_13_25_city-council_22788.json',
    '2026-10-12_10_00_finance_30001.json',                 # earlier today: held
    '2026-10-12_18_00_health_30002.json',                  # later today: UPCOMING
    '2026-10-14_10_00_health_22725.json',
    '2026-10-15_13_00_sanitation-and-solid-waste-management_22756.json',
    '2026-10-21_13_00_land-use_22699.json',
    '2026-10-22_13_30_city-council_22543.json',
    '2026-10-26_13_00_general-welfare_22773.json',         # last day of a 14-day window
    '2026-10-27_10_00_finance_30003.json',                 # outside it
    'README.md',
]


def _event(fname):
    slug = fname[:-5].split('_')[3]
    return {'BodyName': 'Committee on ' + slug.replace('-', ' ').title(), 'Location': '250 Broadway',
            'Items': [{'MatterFile': 'Int 0030-2026', 'MatterName': 'A bill', 'AgendaSequence': 1}]}


@pytest.fixture
def stubbed(monkeypatch):
    calls = {'fetch': [], 'ds': [], 'sql': []}

    async def fetch(url):
        calls['fetch'].append(url)
        if 'api.github.com' in url:
            return [{'name': f} for f in FILES] if url.endswith('/2026') else []
        name = url.rsplit('/', 1)[-1]
        if name == 'last_sync.json':
            return {'Events': '2026-10-12T20:45:52.007Z'}
        if name == '2026-10-15_13_00_sanitation-and-solid-waste-management_22756.json':
            return {'BodyName': 'Committee on Sanitation and Solid Waste Management',
                    'Location': '250 Broadway - 8th Floor - Hearing Room 1',
                    'Items': [{'MatterFile': 'Int 0030-2026', 'AgendaSequence': 1,
                               'MatterName': 'Stationary on-street containers for waste from buildings'}]}
        if name.endswith('_30003.json') or 'finance' in name:
            return {'BodyName': 'Committee on Finance', 'Items': [
                {'MatterFile': 'LU 0146-2026', 'MatterName': 'Fordham Bedford', 'AgendaSequence': 1}]}
        return _event(name)

    async def ds_get(path, **params):
        calls['ds'].append((path, params))
        return {'agency': {'org_id': 170010827}, 'stats': {
            'committed': 1_267_429_012.74, 'committed_count': 421, 'ceiling': 18_100_000.0, 'ceiling_count': 1},
            'contracts': [{'contract_id': 'CT1-827-1', 'contract_title': 'Receive, transfer, transport waste',
                           'vendor': 'WASTE MANAGEMENT OF NEW YORK LLC', 'value': 1_300_220_544.0,
                           'amount_kind': 'committed'},
                          {'contract_id': 'MMA1-827-2', 'contract_title': 'A master', 'value': 9e9,
                           'amount_kind': 'ceiling'}]}

    async def query(sql, *args):
        calls['sql'].append((sql, args))
        return [{'start_date_parsed': '2026-10-05', 'SectionName': 'Agency Rules',
                 'ShortTitle': 'Notice of Adoption DSNY penalty', 'RequestID': '20261005002'}]

    class Alias:
        @staticmethod
        async def resolve_many(pg, names, logger=None):
            return {n: 170010827 for n in names if n == 'DEPARTMENT OF SANITATION'}

        @staticmethod
        async def org_names(pg, ids, logger=None):
            return {170010827: 'New York City Department of Sanitation'}

    real_now = hc.now_ny
    monkeypatch.setattr(hc, 'now_ny', lambda now=None: real_now(now or NOW))
    monkeypatch.setattr(mcp_server, 'hearingcalendar', hc)
    monkeypatch.setattr(mcp_server, '_fetch_json', fetch)
    monkeypatch.setattr(mcp_server, '_ds_get', ds_get)
    monkeypatch.setattr(mcp_server, 'query', query)
    monkeypatch.setattr(mcp_server, 'agencyalias', Alias)
    return calls


def _run(coro):
    r = asyncio.run(coro)
    return r if isinstance(r, str) else r.content[0].text


# ── the calendar rules ────────────────────────────────────────────────────────

def _events():
    return [e for e in (hc.parse_event_filename(f, 2026) for f in FILES) if e]


def test_upcoming_is_from_this_minute_in_new_york_soonest_first_and_held_is_apart():
    up, held = hc.split_events(_events(), NOW, 14, 7)
    ids = [e['event_id'] for e in up]
    assert ids == ['30002', '22725', '22756', '22699', '22543', '22773'], ids
    assert ids[0] == '30002', 'a hearing later today must be upcoming, not past'
    assert '30001' in [e['event_id'] for e in held] and '30001' not in ids
    assert [e['event_id'] for e in held] == ['30001', '22788', '22694']   # newest first


def test_new_york_today_is_not_the_servers_utc_today():
    # 03:30 UTC on the 13th is 23:30 on the 12th in New York: a 23:45 hearing is still today's.
    late = hc.parse_event_filename('2026-10-12_23_45_health_40001.json', 2026)
    up, held = hc.split_events([late], datetime(2026, 10, 13, 3, 30, tzinfo=timezone.utc), 0, 0)
    assert [e['event_id'] for e in up] == ['40001'] and not held


def test_a_committee_names_its_agency_through_the_map_never_a_keyword():
    assert hc.agencies_for_committee('Committee on Sanitation and Solid Waste Management') == ['DEPARTMENT OF SANITATION']
    assert hc.agencies_for_committee('Committee on Finance') == []
    assert hc.agencies_for_committee('City Council') == []
    assert hc.matches_committee(hc.parse_event_filename('2026-10-21_13_00_land-use_22699.json'), 'Land Use')
    assert not hc.matches_committee(
        hc.parse_event_filename('2026-10-21_11_00_subcommittee-on-zoning-and-franchises_1.json'), 'land use')


# ── get_upcoming_hearings ─────────────────────────────────────────────────────

def test_upcoming_hearings_counts_the_window_and_never_drops_its_end_silently(stubbed):
    out = _run(mcp_server.get_upcoming_hearings())
    assert '6 events' in out, out
    assert 'Land Use' in out and '22543' in out and '22773' in out   # 10-21, 10-22, 10-26 all present
    assert out.index('30002') < out.index('22725') < out.index('22699') < out.index('22773')
    assert '22694' not in out and '30001' not in out    # held: not listed unless asked
    assert '30003' not in out                           # outside the window
    assert 'New York time' in out

    capped = _run(mcp_server.get_upcoming_hearings(limit=2))
    assert '6 events; showing the first 2, soonest first' in capped, capped
    assert '4 more upcoming events, the last on October 26, 2026, are not shown' in capped

    both = _run(mcp_server.get_upcoming_hearings(days_behind=7))
    assert 'Held,' in both and both.index('Upcoming,') < both.index('Held,')
    assert both.index('30001') < both.index('22694')    # held: newest first


def test_an_unreadable_calendar_is_never_an_empty_one(stubbed, monkeypatch):
    async def down(url):
        return None
    monkeypatch.setattr(mcp_server, '_fetch_json', down)
    out = _run(mcp_server.get_upcoming_hearings())
    assert 'could not be read' in out and 'not an empty calendar' in out


# ── get_hearing_briefing ──────────────────────────────────────────────────────

def test_hearing_brief_attaches_only_the_overseen_agency_by_org_id(stubbed):
    out = _run(mcp_server.get_hearing_briefing('22756'))
    assert 'New York City Department of Sanitation' in out
    assert 'WASTE MANAGEMENT OF NEW YORK LLC' in out and 'across 421 registered contracts' in out
    # the agency's Procurement tab's own endpoint, under the agency's PASSPort string
    assert stubbed['ds'] == [('/oce/agency/procurement', {'name': 'DEPARTMENT OF SANITATION'})]
    # notices by the normalizer's org id; no agency matched by a name fragment anywhere
    assert stubbed['sql'] and all(args == ('170010827',) for _, args in stubbed['sql'])
    assert not any('ILIKE' in sql.upper() for sql, _ in stubbed['sql'])
    assert 'MMA1-827-2' not in out                      # a master's limit is not a committed contract
    assert 'none of these figures is linked to an agenda item' in out
    for absent in ('Budget: not included', 'Capital projects: not included', 'Job postings: not included'):
        assert absent in out
    for wrong in ('Open Positions', 'TRANSPORTATION', 'Automated Enforcement', 'CDW'):
        assert wrong not in out


def test_a_committee_overseeing_no_single_agency_gets_the_agenda_alone(stubbed):
    out = _run(mcp_server.get_hearing_briefing('30003'))
    assert 'Not attached' in out and 'Committee on Finance' in out
    assert stubbed['ds'] == [] and stubbed['sql'] == []


def test_the_keyword_theme_map_is_gone():
    src = open(os.path.join(API, 'mcp_server.py'), encoding='utf-8').read()
    assert '_THEME_MAP' not in src and '_extract_themes' not in src
