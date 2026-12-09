"""The /council page and its two endpoints follow the MCP hearing tools' rules
(modules/hearingcalendar, #769 and #791), never a second copy of them.

Measured 2026-10-13 03:30 UTC (23:30 on the 12th in New York) on the live
`/pipeline/hearings?days_ahead=30&days_behind=14`, before the fix:
- 5 of the 7 hearings listed for Oct 14-15 (22718, 22721, 22722, 22726, 22727) were
  Deferred in their own Legistar files; the endpoint returned `agenda_status` and the
  page never showed it, so each read "Upcoming";
- the window and `is_past` used the server's UTC clock at midnight, and the page's
  "Today" was `new Date().toISOString()` (UTC: the 13th, while New York was on the 12th);
- agendas listed procedural entries and repeats;
- each request listed GitHub and fetched every event file one by one (5.1s cold).
`/pipeline/hearing-briefing/22756` (Sanitation) matched agencies by keyword: it carried
DOT's $998M camera contract, a "%DEP%" theme with DOE's $110,094M expense budget (a
SUM over every publication), 2023-retired capital rows and "1918" open jobs.

Since 2026-12-03 (Following plan §7, Phase 6) both read the STORED calendar, `council_hearings`
(modules/councilhearings, loaded with the bills), never GitHub per request. The rows here are built by the
loader's own `row_from_event` from event files, so the load's folding (deferred, agenda order) is what is tested.

Runs the real endpoints with the database and the procurement endpoint stubbed.
"""
import asyncio
import importlib.util
import os
import re
import types
from datetime import datetime, timezone

import pytest

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
PIPELINE = os.path.join(API, 'routers', 'data_pipeline.py')
VIEW = os.path.join(API, '..', 'app', 'resources', 'views', 'council.blade.php')

_spec = importlib.util.spec_from_file_location(
    'hearingcalendar_for_council_tests', os.path.join(API, 'modules', 'hearingcalendar.py'))
hc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hc)
_spec = importlib.util.spec_from_file_location(
    'councilhearings_for_council_tests', os.path.join(API, 'modules', 'councilhearings.py'))
chm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(chm)

# 03:30 UTC on the 13th = 23:30 on Mon Oct 12 in New York.
NOW = datetime(2026, 10, 13, 3, 30, tzinfo=timezone.utc)

FILES = [
    '2026-10-05_10_00_finance_30000.json',                        # outside a 6-day look-back
    '2026-10-08_13_25_city-council_22788.json',                   # held
    '2026-10-09_10_00_education_30005.json',                      # held AND deferred
    '2026-10-12_10_00_health_30001.json',                         # earlier today: held
    '2026-10-12_23_45_health_30002.json',                         # later TODAY (NY): upcoming
    '2026-10-14_13_00_disabilities_22726.json',                   # deferred
    '2026-10-15_10_00_workforce-development_22718.json',          # deferred
    '2026-10-15_13_00_sanitation-and-solid-waste-management_22756.json',
    '2026-10-21_13_00_land-use_22699.json',
    '2026-10-30_10_00_finance_30009.json',                        # beyond 14 days ahead
    'README.md',
]
DEFERRED = {'22726', '22718', '30005'}

STATED_ITEMS = [   # file order, as Legistar writes it
    {'AgendaSequence': 2, 'MatterFile': '', 'Title': 'Invocation'},
    {'AgendaSequence': 5, 'MatterFile': 'Int 0030-2026', 'MatterName': 'Containers', 'ActionName': 'Approved'},
    {'AgendaSequence': 3, 'MatterFile': 'Res 0101-2026', 'MatterName': 'A resolution'},
    {'AgendaSequence': 9, 'MatterFile': 'Int 0030-2026', 'MatterName': 'Containers'},   # repeat
    {'AgendaSequence': 1, 'MatterFile': '', 'Title': 'Roll Call'},
    {'AgendaSequence': 0, 'MinutesSequence': 40, 'MatterFile': 'LU 0146-2026', 'MatterName': 'Fordham'},
]


def _payload(name):
    eid = name[:-5].split('_')[-1]
    slug = '-'.join(name[:-5].split('_')[3:-1])
    d = {'ID': int(eid), 'BodyName': 'Committee on ' + slug.replace('-', ' ').title(), 'Location': '250 Broadway',
         'AgendaStatusName': 'Deferred' if eid in DEFERRED else 'Final',
         'Items': [{'MatterFile': 'Int 0030-2026', 'MatterName': 'A bill', 'AgendaSequence': 1}]}
    if eid == '22788':
        d['BodyName'], d['Items'] = 'City Council', STATED_ITEMS
    if eid == '22756':
        d['BodyName'] = 'Committee on Sanitation and Solid Waste Management'
    if eid == '22699':
        d['BodyName'] = 'Committee on Land Use'
    return d


def _stored():
    """The store as the loader writes it: one row per event file (councilhearings.row_from_event)."""
    return [chm.row_from_event(f, _payload(f)) for f in FILES if f.endswith('.json')]


@pytest.fixture
def stubbed(monkeypatch):
    import routers.data_pipeline as dp
    import routers.oce as oce

    calls = {'sql': [], 'crol': [], 'procurement': []}
    state = {'rows': _stored(), 'broken': False}

    class NoGitHub:
        def __init__(self, *a, **k):
            raise AssertionError('the hearing endpoints read the store, never GitHub')

    async def select(sql, params=()):
        calls['sql'].append((sql, params))
        if state['broken']:
            raise RuntimeError('connection refused')
        if 'council_legislation_sync' in sql:
            return {'rows': [{'synced': datetime(2026, 10, 12, 20, 45, 52, tzinfo=timezone.utc), 'n': len(state['rows'])}]}
        if 'FROM council_hearings WHERE starts_at' in sql:
            lo, hi = params
            return {'rows': [r for r in state['rows'] if lo <= r['starts_at'] <= hi]}
        if 'FROM council_hearings WHERE event_id' in sql:
            return {'rows': [r for r in state['rows'] if r['event_id'] == params[0]]}
        calls['crol'].append((sql, params))
        return {'rows': [{'start_date_parsed': '2026-10-05', 'SectionName': 'Agency Rules',
                          'ShortTitle': 'Notice of Adoption DSNY penalty', 'RequestID': '20261005002'}]}

    async def procurement(name):
        calls['procurement'].append(name)
        return {'stats': {'committed': 1_267_429_012.74, 'committed_count': 421,
                          'ceiling': 18_100_000.0, 'ceiling_count': 1},
                'contracts': [{'contract_id': 'CT1-827-1', 'contract_title': 'Receive, transfer, transport waste',
                               'vendor': 'WASTE MANAGEMENT OF NEW YORK LLC', 'value': 1_300_220_544.0,
                               'amount_kind': 'committed'},
                              {'contract_id': 'MMA1-827-2', 'contract_title': 'A master', 'value': 9e9,
                               'amount_kind': 'ceiling'}]}

    class Alias:
        @staticmethod
        async def resolve_many(pg, names, logger=None):
            return {n: 170010827 for n in names if n == 'DEPARTMENT OF SANITATION'}

        @staticmethod
        async def org_names(pg, ids, logger=None):
            return {170010827: 'New York City Department of Sanitation'}

    real_now = hc.now_ny
    monkeypatch.setattr(hc, 'now_ny', lambda now=None: real_now(now or NOW))
    monkeypatch.setattr(dp, 'hearingcalendar', hc)
    monkeypatch.setattr(dp, 'aiohttp', types.SimpleNamespace(ClientSession=NoGitHub,
                                                             ClientTimeout=lambda total=None: None))
    monkeypatch.setattr(dp, '_select', select)
    monkeypatch.setattr(dp, 'agencyalias', Alias)
    monkeypatch.setattr(oce, 'get_agency_procurement', procurement)
    calls['state'] = state
    yield dp, calls


def _cal(dp, **kw):
    return asyncio.run(dp.get_hearings(**{'days_ahead': 14, 'days_behind': 6, **kw}))


# ── the calendar ───────────────────────────────────────────────────────────────

def test_today_and_the_window_are_new_york_time_not_utc(stubbed):
    dp, _ = stubbed
    out = _cal(dp)
    assert out['today'] == '2026-10-12', 'New York is still on the 12th at 03:30 UTC on the 13th'
    assert out['timezone'] == 'America/New_York'
    assert out['window'] == {'start': '2026-10-06', 'end': '2026-10-26'}
    by_id = {e['event_id']: e for e in out['events']}
    assert by_id['30002']['is_past'] is False, 'a hearing later today (New York) is upcoming'
    assert by_id['30001']['is_past'] is True
    assert '30000' not in by_id and '30009' not in by_id
    # held first (oldest first), then upcoming soonest first: one chronological list
    assert [e['event_id'] for e in out['events']] == [
        '22788', '30005', '30001', '30002', '22726', '22718', '22756', '22699']


def test_a_deferred_hearing_is_marked_and_counted(stubbed):
    dp, _ = stubbed
    out = _cal(dp)
    by_id = {e['event_id']: e for e in out['events']}
    for eid in ('22726', '22718'):
        assert by_id[eid]['status'] == 'deferred' and by_id[eid]['deferred'] is True
    assert by_id['22756']['status'] == '' and by_id['22756']['deferred'] is False
    # deferred_count counts UPCOMING deferred events only (30005 was held, deferred)
    assert out['deferred_count'] == 2
    assert out['upcoming_count'] == 5 and out['held_count'] == 3 and out['total'] == 8
    assert out['calendar_synced'] == 'October 12, 2026, 4:45 pm'
    assert out['calendar_url'] == 'https://legistar.council.nyc.gov/Calendar.aspx'


def test_agendas_are_matters_in_agenda_order_once_with_procedural_entries_counted(stubbed):
    dp, _ = stubbed
    stated = next(e for e in _cal(dp)['events'] if e['event_id'] == '22788')
    assert [m['matter_file'] for m in stated['agenda_items']] == ['Res 0101-2026', 'Int 0030-2026']
    assert stated['agenda_count'] == 2
    assert stated['agenda_items'][1]['action'] == 'Approved'
    assert stated['agenda_items'][1]['intro_link'] == 'https://intro.nyc/0030-2026'
    assert [m['matter_file'] for m in stated['recorded_items']] == ['LU 0146-2026']
    assert stated['procedural_count'] == 2


def test_the_calendar_is_one_read_of_the_store(stubbed):
    dp, calls = stubbed
    out = _cal(dp)
    assert len(calls['sql']) == 2, 'the sync time and the window: never a request per event'
    assert out['unknown_count'] == 0, 'a stored row was read: its status is known'


def test_an_unreadable_or_empty_store_is_an_error_not_an_empty_calendar(stubbed):
    dp, calls = stubbed
    calls['state']['broken'] = True
    assert getattr(_cal(dp), 'status_code', None) == 502
    calls['state'].update(broken=False, rows=[])
    assert getattr(_cal(dp), 'status_code', None) == 502, 'an empty store is a failed load, not a quiet month'
    assert getattr(_brief(dp, '22756'), 'status_code', None) == 404
    calls['state']['broken'] = True
    assert getattr(_brief(dp, '22756'), 'status_code', None) == 502


# ── the brief ──────────────────────────────────────────────────────────────────

def _brief(dp, eid, year=None):
    return asyncio.run(dp.get_hearing_briefing_api(eid, year))


def test_the_brief_attaches_only_the_overseen_agency_read_from_its_procurement_tab(stubbed):
    dp, calls = stubbed
    out = _brief(dp, '22756', 2026)
    assert [a['org_id'] for a in out['agencies']] == [170010827]
    assert calls['procurement'] == ['DEPARTMENT OF SANITATION']
    p = out['agencies'][0]['procurement']
    assert p['available'] and p['committed'] == pytest.approx(1_267_429_012.74) and p['committed_count'] == 421
    assert [c['contract_id'] for c in p['top']] == ['CT1-827-1'], 'a master limit is never a committed contract'
    assert p['url'] == '/o/170010827-new-york-city-department-of-sanitation/procurement-highlights'
    assert out['agencies'][0]['notices']['rows'][0]['url'].endswith('/20261005002')
    # one City Record query, by org id; no keyword ILIKE, no budget/capital/jobs table
    assert len(calls['crol']) == 1
    sql, params = calls['crol'][0]
    assert '"wegov-org-id" = $1' in sql and params == ('170010827',)


def test_budget_capital_and_jobs_are_said_absent_never_printed(stubbed):
    dp, _ = stubbed
    out = _brief(dp, '22756')
    absent = ' '.join(out['not_included'])
    for word in ('Budget', 'Capital projects', 'Job postings'):
        assert word in absent
    for gone in ('themes', 'theme_count', 'budget', 'capital_projects', 'open_jobs'):
        assert gone not in out
        assert all(gone not in a for a in out['agencies'])


def test_a_committee_with_no_single_agency_gets_the_agenda_and_says_so(stubbed):
    dp, calls = stubbed
    out = _brief(dp, '22699')
    assert out['agencies'] == [] and out['agency_note'].startswith('Not attached')
    assert calls['crol'] == [] and calls['procurement'] == []


def test_the_brief_states_deferred_and_finds_an_event_under_the_wrong_year(stubbed):
    dp, _ = stubbed
    out = _brief(dp, '22726', 2025)
    assert out['status'] == 'deferred' and out['deferred'] is True and out['year'] == 2026
    missing = _brief(dp, '99999')
    assert missing.status_code == 404


# ── the source: no second copy of a rule ───────────────────────────────────────

def _hearing_source():
    """The two endpoints and their helpers, comment lines dropped (prose may name a bug)."""
    src = open(PIPELINE, encoding='utf-8').read()
    start = src.index('_HEARINGS_SQL = ')
    end = src.index('def _agency_abbr(')
    return '\n'.join(l for l in src[start:end].split('\n') if not l.lstrip().startswith('#'))


def test_no_server_clock_in_the_hearing_endpoints():
    src = _hearing_source()
    for clock in ('utcnow', 'datetime.now(', 'date.today(', 'datetime.today('):
        assert clock not in src, f'the hearing endpoints read the server clock ({clock}): use hearingcalendar'
    assert 'hearingcalendar.window(' in src and 'hearingcalendar.split_events(' in src


def test_the_rules_come_from_hearingcalendar():
    src = _hearing_source()
    for rule in ('hearingcalendar.agencies_for_committee(', 'agencyalias.resolve_many(', 'FROM council_hearings'):
        assert rule in src, rule
    assert 'AgendaSequence' not in src, 'agenda order is agenda_matters\' rule'
    assert 'githubusercontent' not in src and 'api.github.com' not in src, 'the page reads the store'
    # Status and agenda order are folded ONCE, when the store is loaded (councilhearings.row_from_event).
    load = open(os.path.join(API, 'modules', 'councilhearings.py'), encoding='utf-8').read()
    assert 'hc.event_status(' in load and 'hc.agenda_matters(' in load


def test_no_keyword_agency_patterns_anywhere_in_the_pipeline_router():
    src = open(PIPELINE, encoding='utf-8').read()
    code = '\n'.join(l for l in src.split('\n') if not l.lstrip().startswith('#'))
    pats = re.findall(r"""['"]%[A-Za-z][A-Za-z ]*%['"]""", code)
    assert not pats, f'agency matched by name fragment (%DEP% matches every Department): {pats}'
    assert '_HEARING_THEME_MAP' not in code


def test_the_brief_reads_no_budget_capital_or_jobs_table():
    src = _hearing_source()
    for table in ('expensebudgetonnycopendata', 'capitalprojectslist', 'nycjobs', 'ILIKE'):
        assert table not in src, f'the hearing brief reads {table}'


# ── the page ───────────────────────────────────────────────────────────────────

def _view():
    return open(VIEW, encoding='utf-8').read()


def test_the_page_marks_deferred_from_a_precomputed_flag():
    v = _view()
    assert "var isDeferred = h.status === 'deferred';" in v
    badge = re.search(r"var statusBadge = isDeferred \? '<span class=\"badge badge-deferred\">DEFERRED</span>'", v)
    assert badge, 'the card badge must lead with DEFERRED, from isDeferred'
    assert 'calendar.deferred_count' in v and 'calendar.calendar_synced' in v and 'calendar.calendar_url' in v


def test_the_page_takes_today_from_the_api_never_the_browser_clock():
    v = _view()
    assert 'toISOString' not in v
    assert 'today = calendar.today' in v


def test_the_page_renders_no_removed_brief_section():
    v = _view()
    for gone in ('theme.', 'data.themes', 'capital_projects', 'open_jobs', 'theme_count', '/ 1000000'):
        assert gone not in v, f'the page still renders a removed brief section: {gone}'
    assert 'data.not_included' in v and 'data.agency_note' in v
