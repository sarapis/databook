"""Guards for the review app's decision HISTORY.

`review_decision` holds one CURRENT answer per item, and re-deciding used to
overwrite it with nothing kept — so who said what before, and when, was lost the
moment anyone changed their mind. `review_decision_event` is the append-only
record; these tests pin that it is written on every decision, in the same
transaction as the current row, and never rewritten.

The contract module is loaded BY PATH: `conftest.py` replaces the `modules`
package with a MagicMock, which would satisfy any assertion made through it.
"""
import asyncio
import importlib.util
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
MOD = os.path.join(ROOT, 'modules', 'reviewqueue.py')

_spec = importlib.util.spec_from_file_location('_rq_history', MOD)
rq = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rq)


class _Txn:
    def __init__(self, conn):
        self.conn = conn

    async def __aenter__(self):
        self.conn.log.append(('BEGIN',))

    async def __aexit__(self, exc_type, exc, tb):
        self.conn.log.append(('ROLLBACK',) if exc_type else ('COMMIT',))
        return False


class FakeConn:
    """Records every statement, and whether it ran inside a transaction."""

    def __init__(self, rows=()):
        self.log, self.rows = [], list(rows)

    def transaction(self):
        return _Txn(self)

    async def execute(self, sql, *args):
        self.log.append(('SQL', ' '.join(sql.split()), args))

    async def fetch(self, sql, *args):
        return self.rows

    async def fetchval(self, sql, *args):
        return 2                                # ensure_schema: the export columns exist


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _decide(conn, verb='accept', actor='reviewer-one'):
    _run(rq.record(conn, 'program-names',
                   rq.Decision(item_id='item-1', verb=verb, actor=actor)))


def test_every_decision_appends_an_event_and_updates_the_current_row_atomically():
    conn = FakeConn()
    _decide(conn)
    tail = conn.log[conn.log.index(('BEGIN',)):]
    kinds = [e[0] for e in tail]
    assert kinds == ['BEGIN', 'SQL', 'SQL', 'COMMIT'], tail
    assert tail[1][1].startswith('INSERT INTO review_decision_event'), \
        'the history row is not written first, inside the transaction'
    assert tail[2][1].startswith('INSERT INTO review_decision ') \
        and 'ON CONFLICT' in tail[2][1], 'the current row is no longer upserted'
    assert tail[1][2] == tail[2][2], \
        'the event and the current row were written from different values'


def test_a_re_decide_appends_rather_than_replacing_history():
    conn = FakeConn()
    _decide(conn, verb='accept', actor='reviewer-one')
    _decide(conn, verb='reject', actor='reviewer-two')
    events = [e for e in conn.log
              if e[0] == 'SQL' and e[1].startswith('INSERT INTO review_decision_event')
              and 'VALUES' in e[1]]
    assert [(e[2][2], e[2][5]) for e in events] == \
        [('accept', 'reviewer-one'), ('reject', 'reviewer-two')]


def test_decisions_made_before_the_history_existed_are_backfilled_once():
    """An item decided before this table existed must not show an empty history."""
    schema = ' '.join(rq.SCHEMA.split())
    assert 'INSERT INTO review_decision_event' in schema
    backfill = schema[schema.index('INSERT INTO review_decision_event'):]
    assert 'FROM review_decision d' in backfill and 'NOT EXISTS' in backfill, \
        'the backfill is not idempotent — it would duplicate on every request'


def test_history_is_served_newest_first_per_item():
    class Row(dict):
        pass
    from datetime import datetime, timezone
    rows = [Row(item_id='a', verb='reject', value=None, note='', actor='two',
                decided_at=datetime(2026, 9, 25, 12, tzinfo=timezone.utc)),
            Row(item_id='a', verb='accept', value=None, note='', actor='one',
                decided_at=datetime(2026, 9, 24, 12, tzinfo=timezone.utc))]
    out = _run(rq.history_for(FakeConn(rows), 'program-names'))
    assert [h['actor'] for h in out['a']] == ['two', 'one']
    src = io.open(MOD, encoding='utf-8').read()
    fn = src[src.index('async def history_for'):src.index('async def decisions_for')]
    assert 'decided_at DESC' in fn, 'history is no longer ordered newest first'


def test_nothing_rewrites_or_deletes_the_history():
    """⚠ Append-only is a property of the whole codebase, not of one function:
    a later cleanup script that UPDATEs or DELETEs events would silently turn
    the history back into a mutable record."""
    pat = re.compile(r'(UPDATE|DELETE\s+FROM|TRUNCATE)\s+review_decision_event', re.I)
    offenders = []
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in ('tests', '__pycache__', '.venv')]
        for fn in files:
            if fn.endswith(('.py', '.sql', '.sh')):
                p = os.path.join(base, fn)
                if pat.search(io.open(p, encoding='utf-8', errors='ignore').read()):
                    offenders.append(os.path.relpath(p, ROOT))
    assert not offenders, f'these rewrite the append-only history: {offenders}'


def test_the_items_payload_carries_the_history_and_the_view_renders_it():
    router = io.open(os.path.join(ROOT, 'routers', 'review.py'), encoding='utf-8').read()
    assert 'rq.history_for(conn, q.name)' in router
    assert '"history": history.get(i.item_id, [])' in router
    view = io.open(os.path.join(ROOT, '..', 'app', 'resources', 'views', 'review',
                                'item.blade.php'), encoding='utf-8').read()
    assert "$item['history']" in view, 'the item page no longer shows the history'
