"""Settled masters are not asked again every month (2026-10-18).

The monthly run took 4h17m, about half of it asking Checkbook about all 1,166 masters
one at a time. A master that ended over two years ago, that Checkbook found before,
and on which nothing has been paid or ordered for two fiscal years is skipped, and is
asked again once its last check is 180 days old. The end date alone is never enough:
67 long-"ended" masters carry orders dated years after it (prod, 2026-10-18).
"""
import datetime
import importlib.util
import io
import os

_pin = importlib.util.spec_from_file_location('_mo_pin_tests', os.path.join(os.path.dirname(__file__), 'test_master_orders_pin.py'))
_pinmod = importlib.util.module_from_spec(_pin)
_pin.loader.exec_module(_pinmod)
_load_job = _pinmod._load_job

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
JOB = io.open(os.path.join(API, 'refresh_master_orders.py'), encoding='utf-8').read()
TODAY = datetime.date(2026, 10, 18)          # FY2027; quiet since FY2025


def _settled(**kw):
    job, _, _ = _load_job()
    m = {'contract_id': 'MA1-858-20161', 'end_date': kw.pop('end', '06/30/2019')}
    mid = job._norm(m['contract_id'])
    spent = {mid: kw.pop('spent', (True, 30))}
    paid = {mid: kw.pop('paid', {2018, 2019})}
    newest = {mid: kw.pop('order_fy', 2019)}
    assert not kw
    return {x.replace(mid, 'ID') for x in job.settled_masters([m], spent, paid, newest, TODAY)}


def test_a_long_ended_quiet_master_found_recently_is_skipped():
    assert _settled() == {'ID'}


def test_activity_keeps_a_master_asked_whatever_its_end_date_says():
    assert _settled(paid={2019, 2025}) == set(), 'a City payment in FY2025 keeps it live'
    assert _settled(order_fy=2026) == set(), 'an order dated FY2026 means the term was extended'


def test_recent_end_unfound_or_stale_masters_are_always_asked():
    assert _settled(end='11/30/2024') == set(), 'ended under two years ago'
    assert _settled(end='') == set(), 'no end date'
    assert _settled(spent=(False, 30)) == set(), 'Checkbook did not find it last time'
    assert _settled(spent=(True, 180)) == set(), 'its last check is 180 days old: ask again'


def test_a_skipped_master_keeps_its_links_and_totals_and_can_be_forced():
    main = JOB[JOB.index('async def main():'):]
    assert 'settled = set() if args.all_masters else await _settled(ms_all)' in main
    # totals still read every link of every traced master, settled ones included
    assert 'ids = sorted({_norm(m.get("normalized_contract_id") or m.get("contract_id")) for m in ms_all})' in main
    # a failure to read the history skips nothing
    helper = JOB[JOB.index('async def _settled('):JOB.index('async def main():')]
    assert 'return set()' in helper


# --- Untraced masters (2026-10-18): 119 masters carry $1,079.5M of Checkbook spending and
# no order found; a sample of their 40 largest candidates found 7 orders ($190.6M paid).

def test_untraced_masters_are_those_with_spending_and_no_order_found():
    job, _, _ = _load_job()
    ms = [{'contract_id': 'MMA1-858-1'}, {'contract_id': 'MMA1-858-2'}, {'contract_id': 'MMA1-858-3'}]
    ids = [job._norm(m['contract_id']) for m in ms]
    got = job.untraced_masters(ms, linked={ids[0]}, spent={ids[0]: 5.0, ids[1]: 9.0, ids[2]: 0.0})
    assert [job._norm(m['contract_id']) for m in got] == [ids[1]], 'linked or unspent masters are not untraced'


def test_the_untraced_stage_asks_new_orders_largest_first_within_its_cap():
    main = JOB[JOB.index('async def main():'):]
    stage = main[main.index('# ⚠⚠ UNTRACED MASTERS'):main.index('# ⚠⚠ PER-MASTER TOTALS')]
    assert 'asked = set(known) | set(todo) | set(by_pin)' in stage, 'an order already asked (found or not) is never asked again here'
    assert 'sorted(cands, key=lambda kp: -kp[1])' in stage and 'k not in asked' in stage
    assert 'utodo[:args.untraced_lookups] if args.apply else utodo[:args.sample]' in stage
    assert 'if args.untraced_lookups > 0:' in stage, '0 turns it off'
