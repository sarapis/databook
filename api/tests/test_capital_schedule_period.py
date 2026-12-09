"""A project's schedule is served WITH the Dashboard period it comes from.

⚠⚠ THE DEFECT (measured 2026-10-12). 850BBJ-Q's page (the Queens borough-based
jail) read "Phase Construction · Forecast completion 18 Feb 2024" in October
2026, with nothing saying which publication that came from. The May 2026
Capital Projects Dashboard still printed that date for one of the project's two
agency rows. Of the 824 Dashboard rows in phase Construction in May 2026, **149
publish a completion date already earlier than the period itself** and 323 one
earlier than today; and 2,836 spine schedules come from a period OLDER than the
newest, because the Dashboard stopped listing the project. A reader could tell
none of them from a current, on-time forecast.
"""
import asyncio
import datetime
import importlib.util
import os

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
VIEW = os.path.join(os.path.dirname(API), 'app', 'resources', 'views',
                    'capitalproject.blade.php')

# The router is loaded by the profile tests' loader (real capitalmoney/fmsid,
# a stub Postgres), so this file asserts against the real module, not a mock.
_spec = importlib.util.spec_from_file_location(
    'capital_profile_tests', os.path.join(os.path.dirname(__file__),
                                          'test_capital_project_profile.py'))
_prof = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_prof)
cap, _StubPG, _spine_row = _prof.cap, _prof._StubPG, _prof._spine_row

TODAY = datetime.date(2026, 10, 12)


def test_a_past_forecast_is_served_with_its_period_850bbj_q():
    row = _spine_row(fms_id='BBJ-Q', agency_key='850', dash_period='202605',
                     current_phase='Construction',
                     forecast_completion='02/18/2024')
    sp = cap._schedule_period(row, '202605', [], today=TODAY)
    assert sp['available'] is True
    assert sp['period'] == '202605' and sp['period_label'] == 'May 2026'
    assert sp['republished_in_latest'] is True
    assert sp['forecast_passed'] is True
    assert sp['forecast_before_period'] is True
    assert 'May 2026' in sp['note'] and 'already past' in sp['note']


def test_a_schedule_the_dashboard_stopped_republishing_says_so():
    row = _spine_row(dash_period='202405', current_phase='Construction',
                     forecast_completion='08/19/2024')
    sp = cap._schedule_period(row, '202605', [], today=TODAY)
    assert sp['republished_in_latest'] is False
    assert sp['forecast_passed'] is True and sp['forecast_before_period'] is False
    assert 'May 2024' in sp['note'] and 'not republished' in sp['note']
    assert 'May 2026' in sp['note']


def test_a_future_forecast_in_the_newest_period_carries_no_warning():
    row = _spine_row(dash_period='202605', current_phase='Design',
                     forecast_completion='12/08/2032')
    sp = cap._schedule_period(row, '202605', [], today=TODAY)
    assert sp['forecast_passed'] is False and sp['forecast_before_period'] is False
    assert sp['note'] == 'As published in the Capital Projects Dashboard for May 2026.'


def test_the_delay_reasons_period_is_served_beside_it():
    """The reason comes from the schedule HISTORY, whose newest row can be from
    a different period than the spine's phase and forecast."""
    hist = [{'source': 'dash_sched', 'period': '202405'}]
    sp = cap._schedule_period(_spine_row(current_phase='Construction'),
                              '202605', hist)
    assert sp['reason_period'] == '202405'
    assert sp['reason_period_label'] == 'May 2024'


def test_no_schedule_means_no_period():
    sp = cap._schedule_period(_spine_row(current_phase=None), '202605', [])
    assert sp['available'] is False


def test_the_project_payload_serves_one_schedule_period_in_both_places():
    """The header (key_facts) and the Schedule section read ONE dict."""
    _StubPG.seen = []
    _StubPG.queue = [
        [_spine_row(current_phase='Construction', forecast_completion='02/18/2024')],
        [], [], [], [], [], [], [], [], [],
    ]
    # ⚠ The newest-period read is the LAST query, so pad the queue up to it
    # whatever the number of panel queries before it.
    loop = asyncio.new_event_loop()
    orig = _StubPG.select_safe

    async def _select_safe(sql, params):
        if 'max(dash_period)' in sql:
            return [{'period': '202605'}]
        return await orig(sql, params)
    _StubPG.select_safe = staticmethod(_select_safe)
    try:
        out = loop.run_until_complete(cap.capital_project('826HED-545'))
    finally:
        _StubPG.select_safe = orig
    sp = out['schedule']['schedule_period']
    assert sp['available'] and sp['period_label'] == 'May 2026'
    assert sp['latest_period'] == '202605'
    assert out['key_facts']['schedule_period'] is sp


def test_the_page_prints_the_period_beside_the_forecast():
    with open(VIEW, encoding='utf-8') as fh:
        src = fh.read()
    assert "$sched['schedule_period']" in src
    head = src[src.index('Forecast completion <strong>{{ $forecastText }}</strong>'):]
    assert '$periodLine' in head[:400], (
        'the period must sit beside the forecast in the header')
    assert 'Published in</th>' in src
    assert "$schedPeriod['note']" in src
