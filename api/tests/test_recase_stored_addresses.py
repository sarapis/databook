"""The one-time recasing of addresses stored before #1622 (modules/follows.recase_addresses; build_follow_events.py
--recase-addresses). str.title() wrote "W 72Nd St" and "433 Mcguinness Boulevard" into building follow labels and
event sentences; the City's capitals are recoverable, so each becomes what #1622 writes for a new one. Only derived
text: never a label a person typed. The Postgres journey test (test_follow_journey.py) runs it against real tables.
"""
import asyncio
import importlib.util
import json
import os

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))


def _load(name, *p):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, 'api', *p))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


FL = _load('_follows_recase', 'modules', 'follows.py')


def test_a_stored_address_is_recased_once_and_a_right_one_is_left():
    assert FL.recased_address('1 W 72Nd St, Manhattan') == '1 W 72nd St, Manhattan'
    assert FL.recased_address('433 Mcguinness Boulevard, Brooklyn') == '433 McGuinness Boulevard, Brooklyn'
    assert FL.recased_address('1185 Avenue Of The Americas, Manhattan') == '1185 Avenue of the Americas, Manhattan'
    assert FL.recased_address('10 Avenue A, Manhattan') is None, 'already right'
    assert FL.recased_address('250 Broadway, Staten Island') is None
    assert FL.recased_address('Lot 1001260001') is None and FL.recased_address('') is None and FL.recased_address(None) is None


def test_a_re_run_repairs_what_the_first_run_cased_wrong():
    # Prod 12-04: the first run wrote "MC Kee" (a lone MC stayed upper) and DOB's "GAR" as "Gar".
    assert FL.recased_address('19 Garage MC Kee Avenue, Brooklyn') == '19 Garage Mc Kee Avenue, Brooklyn'
    assert FL.recased_address('774 Gar East 35 Street, Brooklyn') == '774 GAR East 35 Street, Brooklyn'
    assert FL.recased_address('19 Garage Mc Kee Avenue, Brooklyn') is None, 'already right'


def test_only_the_derived_address_in_a_sentence_changes():
    s = "1 W 72Nd St, Manhattan: an HPD violation, class C (immediately hazardous): Repair The Plaster (inspected 11/30/2026)."
    assert FL.recased_sentence('hpd_violation', s) == s.replace('72Nd', '72nd'), 'the rest of the line is the record'
    p = 'DOB issued the first permit for an alteration at 5 Mcdonald Avenue (11/30/2026; job B001).'
    assert FL.recased_sentence('dob_permit', p) == p.replace('Mcdonald', 'McDonald')
    assert FL.recased_sentence('dob_permit', 'DOB issued the first permit for a new building at a lot (11/30/2026; job B1).') is None
    assert FL.recased_sentence('vendor_contract_new', 'Mcdonald Inc: a contract was registered.') is None, 'another event'
    assert FL.recased_sentence('hpd_violation', 'no colon here') is None


def test_a_permit_line_is_read_in_the_old_and_the_new_date_form():
    """The one date format (owner, 2026-12-04) writes a new permit line's day as "November 30, 2026"; the rows stored
    before it say "11/30/2026" and are never rewritten for it. The parser reads both, and keeps the day as written."""
    for day in ('11/30/2026', 'November 30, 2026'):
        p = f'DOB issued the first permit for a new building at 5 Mcdonald Avenue, adding 24 homes ({day}; job B001).'
        assert FL.recased_sentence('dob_permit', p) == p.replace('Mcdonald', 'McDonald'), day
        a = f'DOB issued the first permit for an alteration at 1 W 72Nd St, Manhattan ({day}; job B2).'
        assert FL.recased_sentence('dob_permit', a) == a.replace('72Nd', '72nd'), day
    assert FL.recased_sentence('dob_permit', 'DOB issued the first permit for an alteration at 5 Mcdonald Avenue '
                                             '(soon; job B001).') is None, 'a day in neither form is not a permit line'


def test_a_new_permit_line_is_written_in_the_one_format_and_reads_back():
    r = {'job': 'B9', 'kind': 'nb', 'first_day': '2026-11-30', 'bbl': '1011250025', 'house_no': '5',
         'street_name': 'MCDONALD AVENUE', 'net': 2}
    line = FL.permit_event(r)['sentence']
    assert line.endswith(', adding 2 homes (November 30, 2026; job B9).'), line
    assert FL._PERMIT_LINE.match(line), 'the writer and the reader agree'


def test_shown_writes_an_old_stored_date_in_the_one_format():
    """Hand-out (fl.shown: the Feed, Following, digest and welcome emails, the public readers) rewrites a stored
    "11/30/2026" or "2026-11-30" as "November 30, 2026"; the stored row keeps what it was written with."""
    old = 'DOB issued the first permit for an alteration at 5 Mcdonald Avenue (11/30/2026; job B001).'
    assert FL.shown(old) == 'DOB issued the first permit for an alteration at 5 Mcdonald Avenue (November 30, 2026; job B001).'
    assert FL.shown('Week of 2026-11-30 in BX 07: 3 new.') == 'Week of November 30, 2026 in BX 07: 3 new.'
    assert FL.shown('Cloud: job B-2026-11-30 and contract 20261130 stay.') == 'Cloud: job B-2026-11-30 and contract 20261130 stay.'
    assert FL.shown(None) is None


class _Conn:
    """A stand-in connection: the two reads answer these rows; every write is recorded."""

    def __init__(self, follows, events, updated='UPDATE 1'):
        self.follows, self.events, self.updated, self.writes = follows, events, updated, []

    async def fetch(self, sql, *args):
        return self.follows if sql == FL.RECASE_FOLLOWS_SQL else self.events

    async def execute(self, sql, *args):
        self.writes.append((sql, args))
        return self.updated


FOLLOWS = [{'id': 1, 'label': '1 W 72Nd St, Manhattan'}, {'id': 2, 'label': '250 Broadway, Manhattan'}]
EVENTS = [{'id': 9, 'event': 'hpd_litigation', 'sentence': '1 W 72Nd St, Manhattan: HPD opened a housing court case on 11/30/2026.',
           'facts': json.dumps({'bbl': '1011250025'})}]


def test_a_dry_run_writes_nothing_and_prints_counts_and_samples():
    conn = _Conn(FOLLOWS, EVENTS)
    res = asyncio.run(FL.recase_addresses(conn, apply=False))
    assert conn.writes == [], 'a dry run writes nothing'
    assert (res['status'], res['follows_read'], res['follow_labels'], res['event_sentences']) == ('dry-run', 2, 1, 1)
    assert res['samples'] == ["follow 1: '1 W 72Nd St, Manhattan' -> '1 W 72nd St, Manhattan'",
                              "event 9: '1 W 72Nd St, Manhattan: HPD opened a housing court case on 11/30/2026.' -> "
                              "'1 W 72nd St, Manhattan: HPD opened a housing court case on 11/30/2026.'"]
    assert FL.RECASE_SAMPLES == 20


def test_apply_writes_only_the_place_building_rows_that_change():
    conn = _Conn(FOLLOWS, EVENTS)
    res = asyncio.run(FL.recase_addresses(conn, apply=True))
    assert (res['status'], res['rows_written']) == ('ok', 2) and len(conn.writes) == 2
    assert "kind = 'place_building'" in conn.writes[0][0], 'a follow write is fenced to building follows'
    assert conn.writes[1][1][1].startswith('1 W 72nd St, Manhattan:') and conn.writes[1][1][2] is None, 'facts untouched'


def test_an_apply_that_found_candidates_and_changed_none_fails():
    res = asyncio.run(FL.recase_addresses(_Conn(FOLLOWS, EVENTS, updated='UPDATE 0'), apply=True))
    assert res['status'] == 'fail' and 'changed none' in res['error']
    assert asyncio.run(FL.recase_addresses(_Conn([], []), apply=True))['status'] == 'ok', 'nothing to do is not a failure'


def test_the_reads_never_reach_a_typed_label():
    assert FL.RECASE_FOLLOWS_SQL.endswith("WHERE kind = 'place_building'"), 'a near follow carries the place name a person typed'
    src = open(os.path.join(ROOT, 'api', 'build_follow_events.py'), encoding='utf-8').read()
    assert '--recase-addresses' in src and 'fl.recase_addresses(conn, apply=apply)' in src
    assert 'sys.exit(1)' in src, 'a failed run exits non-zero'
