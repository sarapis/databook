"""One counted build-vs-buy opinion per person, target and field (modules/annotate.py;
Alix's full review 2026-11-10, M18).

What broke: a re-submit superseded only pending/counted rows, so a VOIDED opinion stayed
voided beside the new one; a moderator's restore then brought back every voided row (its
docstring said only the current one), and the public tally was count(*), so that person
counted twice. Parallel submits from one person could also each supersede nothing and
insert, reaching MIN_RATERS alone.

These run the module's own SQL (its schema statements, submit, the moderator's restore and
the public tally) on SQLite, which speaks enough of it (correlated NOT EXISTS, partial
unique indexes, ->>, RETURNING) to measure the outcome rather than the statement text.
"""
import asyncio
import importlib.util
import json
import os
import re
import sqlite3
import sys

import pytest

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, rel))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


_load('reviewqueue', 'modules/reviewqueue.py')
_load('solicitationscope', 'modules/solicitationscope.py')
_load('taskanswers', 'modules/taskanswers.py')
annotate = _load('annotate', 'modules/annotate.py')

C = 'CT1-260-20268804095'
MOD = 'person:2'

TABLE = """CREATE TABLE annotation_submission (
    id INTEGER PRIMARY KEY, target_kind TEXT NOT NULL, target_id TEXT NOT NULL,
    field TEXT NOT NULL, kind TEXT NOT NULL, value TEXT, body TEXT, source_url TEXT,
    person_id INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP, decided_at TEXT, decided_by TEXT,
    trusted INTEGER NOT NULL DEFAULT 0, spot_check INTEGER NOT NULL DEFAULT 0,
    check_result TEXT, checked_by TEXT, checked_at TEXT)"""


class Lite:
    """asyncpg's surface over SQLite, translating the few Postgres spellings annotate uses.
    Records every statement in `log`."""

    def __init__(self):
        self.db = sqlite3.connect(':memory:', isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.create_function('now', 0, lambda: '2026-11-10 12:00:00')
        self.db.create_function('hashtext', 1, lambda s: hash(s) & 0x7fffffff)
        for fn in ('pg_advisory_lock', 'pg_advisory_unlock', 'pg_advisory_xact_lock'):
            self.db.create_function(fn, -1, lambda *a: None)
        self.db.execute(TABLE)
        self.log = []

    def transaction(self):
        class _T:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False
        return _T()

    def _run(self, sql, args):
        self.log.append(re.sub(r'\s+', ' ', sql).strip())
        sql = re.sub(r'::(jsonb|text\[\]|bigint\[\])', '', sql)
        sql = re.sub(r'= ANY\(\$(\d+)\)', r'IN (SELECT value FROM json_each($\1))', sql)
        sql = re.sub(r'\$(\d+)', r'?\1', sql)
        args = [json.dumps(a) if isinstance(a, (list, tuple)) else a for a in args]
        return self.db.execute(sql, args)

    async def execute(self, sql, *args):
        s = sql.strip()
        # The schema: the table is made above; the overlay's statements are not under test.
        if s.startswith(('CREATE TABLE', 'ALTER')) or 'annotation_overlay' in s:
            return 'OK'
        cur = self._run(sql, args)
        return f'UPDATE {cur.rowcount}'

    async def fetchval(self, sql, *args):
        if 'FROM contracts' in sql:
            return 1
        if "interval '1 hour'" in sql:
            return 0                                      # under the hourly limit
        row = self._run(sql, args).fetchone()
        return None if row is None else row[0]

    async def fetch(self, sql, *args):
        if 'annotation_overlay' in sql:
            return []
        return [dict(r) for r in self._run(sql, args).fetchall()]

    def rows(self, where='1=1'):
        return [dict(r) for r in self.db.execute(
            f'SELECT id, person_id, target_id, value, status FROM annotation_submission WHERE {where} ORDER BY id')]

    def put(self, person, opinion, status, target=C):
        self.db.execute(
            "INSERT INTO annotation_submission (target_kind, target_id, field, kind, value, person_id, status) "
            "VALUES ('contract', ?, 'build_vs_buy', 'opinion', ?, ?, ?)",
            (target, json.dumps({'opinion': opinion}), person, status))


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _fresh_schema(monkeypatch):
    monkeypatch.setattr(annotate, '_schema_ready', False)


def opine(db, person, opinion):
    return run(annotate.submit(db, person, C, 'build_vs_buy', {'value': opinion}))


def counted(db, person):
    return [json.loads(r['value'])['opinion'] for r in db.rows(f"person_id = {person} AND status = 'counted'")]


def test_a_resubmit_after_a_void_then_a_restore_leaves_only_the_new_opinion_counted():
    db = Lite()
    opine(db, 7, 'agree')
    assert run(annotate.set_opinions_counted(db, 7, False, MOD)) == 1          # voided
    opine(db, 7, 'disagree')                                                  # changed their mind
    run(annotate.set_opinions_counted(db, 7, True, MOD))                      # restored
    assert counted(db, 7) == ['disagree']


def test_a_restore_brings_back_only_the_newest_row_on_each_contract():
    """Rows left by the old code: two voided opinions from one person on one contract."""
    db = Lite()
    db.put(7, 'agree', 'voided')
    db.put(7, 'disagree', 'voided')
    db.put(7, 'unsure', 'voided', target='CT1-069-20228800288')
    assert run(annotate.set_opinions_counted(db, 7, True, MOD)) == 2
    assert counted(db, 7) == ['disagree', 'unsure']
    assert [r['status'] for r in db.rows("person_id = 7")] == ['voided', 'counted', 'counted']


def test_the_public_tally_counts_people_not_rows(monkeypatch):
    """Doubled rows from before the unique index (parallel submits): one person, three rows,
    is one rater, short of MIN_RATERS, so no tally is shown."""
    db = Lite()
    for _ in range(annotate.MIN_RATERS):
        db.put(7, 'agree', 'counted')
    monkeypatch.setattr(annotate, '_schema_ready', True)                      # before its clean-up ran
    assert 'build_vs_buy' not in run(annotate.for_contracts(db, [C])).get(C, {})
    db.put(8, 'agree', 'counted')
    db.put(9, 'disagree', 'counted')
    tally = run(annotate.for_contracts(db, [C]))[C]['build_vs_buy']
    assert tally == {'raters': 3, 'agree': 2, 'disagree': 1, 'unsure': 0}


def test_the_schema_keeps_the_newest_counted_row_per_key_then_enforces_one():
    db = Lite()
    db.put(7, 'agree', 'counted')
    db.put(7, 'disagree', 'counted')
    db.put(7, 'unsure', 'counted')
    db.put(8, 'agree', 'counted')
    run(annotate.ensure_schema(db))
    assert [(r['id'], r['status']) for r in db.rows()] == \
        [(1, 'superseded'), (2, 'superseded'), (3, 'counted'), (4, 'counted')]
    with pytest.raises(sqlite3.IntegrityError):
        db.put(7, 'agree', 'counted')


def test_parallel_submits_from_one_person_are_serialized_before_the_supersede():
    """The per-(person, target, field) lock is the first statement of submit's transaction,
    so the second submit's supersede sees the first one's row instead of both inserting."""
    db = Lite()
    run(annotate.ensure_schema(db))
    db.log.clear()
    opine(db, 7, 'agree')
    lock = next(i for i, s in enumerate(db.log) if s.startswith('SELECT pg_advisory_xact_lock'))
    sup = next(i for i, s in enumerate(db.log) if s.startswith("UPDATE annotation_submission SET status = 'superseded'"))
    assert lock < sup
    assert opine(db, 7, 'disagree')['status'] == 'counted'
    assert counted(db, 7) == ['disagree']
