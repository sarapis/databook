"""Checkbook-only masters are re-checked against PASSPort on every contracts load.

2026-10-05: `in_passport` was stored at discovery, while `contracts` was frozen at
February. Once PASSPort went live, 163 masters were counted twice ($7,943.9M of
ceilings, CDW's $3.0B and SHI's $1.5B among them)."""
import asyncio
import os
import re

import data_scheduler as s

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def test_the_flag_is_re_derived_every_time_contracts_load():
    assert s.refresh_checkbook_masters_in_passport_hook in s.POST_INGEST_HOOKS["contracts"]


def test_it_uses_the_discovery_jobs_own_normalization():
    disc = open(os.path.join(API, "discover_checkbook_masters.py"), encoding="utf-8").read()
    norm = "upper(regexp_replace(contract_id, '[^A-Za-z0-9]', '', 'g'))"
    assert norm in disc and norm in s.CHECKBOOK_MASTERS_IN_PASSPORT_SQL
    assert "IS DISTINCT FROM" in s.CHECKBOOK_MASTERS_IN_PASSPORT_SQL, "both directions: a master can also leave"


class Conn:
    def __init__(self, exists):
        self.exists, self.ran = exists, []

    async def fetchval(self, sql):
        return self.exists

    async def execute(self, sql):
        self.ran.append(sql)
        return "UPDATE 163"


def test_it_runs_when_the_table_exists_and_skips_a_database_without_it():
    c = Conn(True)
    asyncio.run(s.refresh_checkbook_masters_in_passport_hook(c))
    assert c.ran == [s.CHECKBOOK_MASTERS_IN_PASSPORT_SQL]
    c = Conn(False)
    asyncio.run(s.refresh_checkbook_masters_in_passport_hook(c))
    assert c.ran == []
