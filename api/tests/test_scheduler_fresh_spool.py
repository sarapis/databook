"""A manual reload must not make the daily cycle skip the day's fresh PASSPort spool.

2026-10-07: a manual reload at 00:45 UTC re-loaded the 10-06 spool and stamped
last_ingested_at "today"; the 04:00 cycle said "already ingested today" and skipped
the 03:30 spool (62,802 contracts), leaving the table a day stale (62,776). The guard
now also asks: is the spooled fetch newer than the file this table last loaded?"""
import asyncio
import json

import pytest
from datetime import datetime, timezone

import data_scheduler as s
from extractors import passport_mocs

T0 = datetime(2026, 10, 6, 3, 30, 5, tzinfo=timezone.utc)
T1 = datetime(2026, 10, 7, 3, 30, 6, tzinfo=timezone.utc)


class Conn:
    def __init__(self, loaded=T0, boom=False):
        self.loaded, self.boom, self.asked = loaded, boom, []

    async def fetchval(self, sql, *args):
        self.asked.append((sql, args))
        if self.boom:
            raise ConnectionError('db down')
        return self.loaded


def _spool(tmp_path, when):
    ds = next(d for d in passport_mocs.DATASETS if d['name'] == 'PASSPort Contracts')
    (tmp_path / f'{passport_mocs._key(ds)}.json').write_text(json.dumps({'name': ds['name'], 'fetched_at': when.isoformat()}))
    return ds


def test_a_spool_newer_than_the_last_load_is_loaded_and_the_same_one_is_not(tmp_path, monkeypatch):
    monkeypatch.setenv('PASSPORT_SPOOL', str(tmp_path))
    _spool(tmp_path, T1)
    c = Conn(loaded=T0)
    assert asyncio.run(s._fresher_spool_waiting(c, 'contracts')) is True
    assert "source_provenance" in c.asked[0][0] and c.asked[0][1] == ('contracts',)
    assert asyncio.run(s._fresher_spool_waiting(Conn(loaded=T1), 'contracts')) is False, 'already loaded: no loop'
    assert asyncio.run(s._fresher_spool_waiting(Conn(loaded=None), 'contracts')) is True, 'never recorded: load'


def test_when_it_cannot_tell_the_guard_holds_as_before(tmp_path, monkeypatch):
    monkeypatch.setenv('PASSPORT_SPOOL', str(tmp_path))
    _spool(tmp_path, T1)
    assert asyncio.run(s._fresher_spool_waiting(Conn(boom=True), 'contracts')) is False
    assert asyncio.run(s._fresher_spool_waiting(Conn(), 'crol')) is False, 'only the spooled PASSPort tables'
    assert asyncio.run(s._fresher_spool_waiting(Conn(), 'vendors')) is False, 'nothing spooled for vendors here'
    monkeypatch.setenv('PASSPORT_SPOOL', '')
    assert asyncio.run(s._fresher_spool_waiting(Conn(), 'contracts')) is False, 'no spool (local, CI)'


def test_the_spool_time_is_read_from_the_manifest_alone(tmp_path):
    ds = _spool(tmp_path, T1)
    assert passport_mocs.spool_fetched_at(str(tmp_path), ds) == T1
    (tmp_path / f'{passport_mocs._key(ds)}.json').write_text('{not json')
    assert passport_mocs.spool_fetched_at(str(tmp_path), ds) is None
    assert passport_mocs.spool_fetched_at(str(tmp_path / 'missing'), ds) is None


class _FrozenDatetime(datetime):
    """The scheduler's `datetime`, with now() fixed: "today" is a UTC calendar day, so a
    test reading the wall clock fails near midnight (it did, 00:02 UTC on 2026-10-08)."""
    frozen = None

    @classmethod
    def now(cls, tz=None):
        return cls.frozen if tz is None else cls.frozen.astimezone(tz)


@pytest.mark.parametrize('clock', [
    datetime(2026, 10, 8, 0, 2, tzinfo=timezone.utc),     # just after midnight: where it flaked
    datetime(2026, 10, 8, 4, 0, tzinfo=timezone.utc),     # the daily cycle
    datetime(2026, 10, 8, 23, 59, 59, tzinfo=timezone.utc),
])
def test_the_daily_cycle_loads_a_fresher_spool_on_a_day_it_already_loaded(monkeypatch, clock):
    loaded = []

    async def passport_import(conn, table):
        loaded.append(table)
        return {'status': 'success', 'rows': 62802, 'source': {'url': 'u'}}

    async def nothing(*a, **k):
        return None
    for name in ('log_ingestion', 'update_registry', '_after_extractor_load'):
        monkeypatch.setattr(s, name, nothing)
    monkeypatch.setattr(s.provenance, 'record', nothing)
    monkeypatch.setattr(s, '_passport_import', passport_import)
    monkeypatch.setattr(_FrozenDatetime, 'frozen', clock)
    monkeypatch.setattr(s, 'datetime', _FrozenDatetime)
    # Ingested earlier on the SAME UTC day as the cycle, whatever time the suite runs.
    today = clock.replace(hour=0, minute=0, second=0, microsecond=0)
    ds = {'id': 1, 'table_name': 'contracts', 'last_ingested_at': today}

    async def fresher(conn, table):
        return True
    monkeypatch.setattr(s, '_fresher_spool_waiting', fresher)
    asyncio.run(s.process_extractor_dataset(None, ds, None))
    assert loaded == ['contracts']

    async def same(conn, table):
        return False
    monkeypatch.setattr(s, '_fresher_spool_waiting', same)
    asyncio.run(s.process_extractor_dataset(None, ds, None))
    assert loaded == ['contracts'], 'the same spool is not loaded twice in a day'
