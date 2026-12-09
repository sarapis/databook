"""Volunteers' corrections and notes on an upcoming solicitation
(docs/UPCOMING-SOLICITATIONS-PLAN.md PR 3b): modules/annotate.py with
target_kind='solicitation', routers/annotations.py, and the one moderation queue
(`contract-annotations`) both kinds wait in.

What must hold:
- a solicitation takes its own three fields, only while it is upcoming;
- a value is checked when it is SENT (the current contract must be registered);
- an accept lands on the SOLICITATION: its overlay row carries that kind and its
  category projects into solicitation_enrichment, never a contract's table;
- the brief's read serves only what a reviewer accepted;
- a reviewer sees the solicitation's own facts, linked to its brief.
"""
import asyncio
import datetime as dt
import importlib.util
import json
import os
import sys

import pytest

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, rel))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


rq = _load('reviewqueue', 'modules/reviewqueue.py')
_load('solicitationscope', 'modules/solicitationscope.py')
annotate = _load('annotate', 'modules/annotate.py')

EPIN = '83627Y0157'
PAST = '83626Y0001'
CONTRACT = 'CT1-836-20211111111'
SRC = {'source_url': 'https://a856-cityrecord.nyc.gov/RequestDetail/2026092501'}


def run(coro):
    return asyncio.run(coro)


class FakeConn:
    """Answers validate()'s two questions: is this solicitation upcoming, is this
    contract registered. Records every statement for the decide() tests."""

    def __init__(self, sub=None, before=None):
        self.sub, self.before, self.sql = sub, before, []

    async def fetchval(self, sql, *args):
        self.sql.append((sql, args))
        if 'FROM contracts' in sql:
            return 1 if args[0] == CONTRACT else None
        if 'x.epin = $2' in sql:
            assert "'Released'" in sql, 'the one definition of upcoming (solicitationscope)'
            return 1 if args[1] == EPIN else None
        return None

    async def fetchrow(self, sql, *args):
        self.sql.append((sql, args))
        if 'FROM annotation_submission' in sql:
            return self.sub
        if 'function_category, tech_relevant, curated' in sql:
            return self.before
        return None                                     # nothing to withdraw

    async def execute(self, sql, *args):
        self.sql.append((sql, args))
        return 'UPDATE 1'

    async def fetch(self, sql, *args):
        return []


def check(field, payload, target=EPIN):
    return run(annotate.validate(FakeConn(), target, field, payload, 'solicitation'))


# ── checked when sent ─────────────────────────────────────────────────────────

def test_a_solicitation_takes_its_own_three_fields_and_never_a_build_vs_buy_opinion():
    assert check('current_contract', {'value': CONTRACT.lower(), **SRC})['value'] == \
        {'contract_id': CONTRACT, 'new_purchase': False}
    assert check('current_contract', {'value': 'None', **SRC})['value'] == \
        {'contract_id': None, 'new_purchase': True}
    assert check('category', {'value': 'ERP/financials', **SRC})['value'] == \
        {'function_category': 'ERP/financials', 'tech_relevant': True}
    # the solicitation classifier's own word for "not technology"
    assert check('category', {'value': 'not-digital', **SRC})['value'] == \
        {'tech_relevant': False, 'function_category': 'Non-tech'}
    assert check('note', {'body': 'Finance announced a rebid at its board meeting.', **SRC})['kind'] == 'note'
    for field in ('build_vs_buy', 'successor'):
        with pytest.raises(annotate.Invalid, match='unknown field'):
            check(field, {'value': 'agree', **SRC})


@pytest.mark.parametrize('field, payload', [
    ('current_contract', {'value': 'CT1-999-00000000000', **SRC}),      # not registered
    ('current_contract', {'value': 'the old one', **SRC}),              # not an id
    ('current_contract', {'value': CONTRACT}),                          # no source
    ('category', {'value': 'Blockchain', **SRC}),
    ('note', {'body': 'too short', **SRC}),
])
def test_a_bad_solicitation_contribution_never_reaches_a_reviewer(field, payload):
    with pytest.raises(annotate.Invalid):
        check(field, payload)


def test_a_solicitation_no_longer_upcoming_takes_no_contribution():
    """It leaves the task when its due date passes (plan PR 3), and so does
    every way of contributing to it."""
    with pytest.raises(annotate.Invalid, match='no such upcoming solicitation'):
        check('note', {'body': 'A long enough note about the rebid.', **SRC}, target=PAST)
    with pytest.raises(annotate.Invalid, match='no such upcoming solicitation'):
        check('note', {'body': 'A long enough note about the rebid.', **SRC}, target="1' OR '1'='1")


def test_an_unknown_target_kind_is_refused():
    with pytest.raises(annotate.Invalid, match='unknown target'):
        run(annotate.validate(FakeConn(), EPIN, 'note', {}, 'vendor'))


# ── an accept lands on the solicitation ───────────────────────────────────────

def _sub(field, value):
    return {'id': 41, 'target_kind': 'solicitation', 'target_id': EPIN, 'field': field,
            'value': json.dumps(value), 'status': 'pending', 'person_id': 7,
            'source_url': SRC['source_url'], 'body': None}


def test_an_accepted_category_projects_into_solicitation_enrichment_and_never_a_contracts():
    conn = FakeConn(sub=_sub('category', {'function_category': 'ERP/financials', 'tech_relevant': True}),
                    before={'function_category': 'Case management', 'tech_relevant': True,
                            'curated': False, 'curated_note': None})
    out = run(annotate.decide(conn, 41, rq.ACCEPT, 'person:2'))
    assert out == {'target_kind': 'solicitation', 'target_id': EPIN, 'field': 'category', 'accepted': True}
    text = '\n'.join(s for s, _ in conn.sql)
    assert 'digital_contract_enrichment' not in text
    update = next((s, a) for s, a in conn.sql if s.strip().startswith('UPDATE solicitation_enrichment'))
    assert 'WHERE epin = $1' in update[0] and update[1][0] == EPIN and 'curated = true' in update[0]
    insert = next(a for s, a in conn.sql if 'INSERT INTO annotation_overlay' in s)
    assert insert[0] == EPIN and insert[-1] == 'solicitation', 'the overlay row names its own kind'
    assert json.loads(insert[3]) == {'function_category': 'Case management', 'tech_relevant': True,
                                     'curated': False, 'curated_note': None}, 'what the AI said is kept'
    for s, a in conn.sql:
        if 'annotation_overlay' in s and 'target_kind' in s and not s.lstrip().startswith('CREATE'):
            assert 'solicitation' in a, f'every overlay statement is scoped to the kind: {s}'


def test_no_write_or_read_of_a_submission_hardwires_the_contract_kind():
    """The bug this PR removed: submit() and decide() wrote and superseded every row
    as a 'contract', so a solicitation's correction would have landed on a contract
    with the same id, or superseded one."""
    src = open(os.path.join(ROOT, 'modules', 'annotate.py')).read()
    for fn in ('async def submit', 'async def decide', 'async def _materialize_category',
               'async def _restore_category', 'async def for_solicitation'):
        start = src.index(fn)
        body = src[start:src.index('\nasync def ', start + 1)]
        assert "target_kind = 'contract'" not in body and "VALUES ('contract'" not in body, fn
        for sql in ('FROM digital_contract_enrichment', 'UPDATE digital_contract_enrichment'):
            assert sql not in body, fn                  # the table comes from ENRICHMENT[kind]


def test_the_brief_reads_only_what_a_reviewer_accepted():
    src = open(os.path.join(ROOT, 'modules', 'annotate.py')).read()
    start = src.index('async def for_solicitation')
    body = src[start:src.index('\n# ──', start)]
    assert 'FROM annotation_overlay' in body and 'superseded_at IS NULL' in body
    assert "target_kind = 'solicitation'" in body
    assert 'annotation_submission' not in body and "'pending'" not in body


def test_describe_says_what_a_solicitation_correction_proposes():
    assert annotate.describe('current_contract', {'contract_id': CONTRACT}) == f'Replaces contract {CONTRACT}'
    assert annotate.describe('current_contract', {'new_purchase': True}).startswith('A new purchase')
    assert annotate.describe('category', {'tech_relevant': False, 'function_category': 'Non-tech'}) == \
        'Not a technology purchase'
    assert annotate.describe('category', {'tech_relevant': False}) == 'Not a digital contract'


# ── the reviewer sees the solicitation ────────────────────────────────────────

class QueueConn:
    def __init__(self, tables=True):
        self.tables = tables
        self.sql = []

    async def execute(self, sql, *args):
        return None

    async def fetchval(self, sql, *args):
        return self.tables                              # to_regclass(...) IS NOT NULL

    async def fetch(self, sql, *args):
        self.sql.append(sql)
        row = {'id': 41, 'target_kind': 'solicitation', 'target_id': EPIN, 'field': 'current_contract',
               'value': json.dumps({'contract_id': CONTRACT, 'new_purchase': False}),
               'body': 'The notice names it.', 'source_url': SRC['source_url'], 'person_id': 7,
               'status': 'pending', 'created_at': dt.datetime(2026, 10, 8, 5, 0),
               'ctr_id': None, 'vendor_name': None, 'agency': None, 'title': None,
               'ai_category': None, 'ai_tech': None, 'build_vs_buy': None, 'curated': None,
               'sol_name': '83627Y0157-SAP Secure Enterprise Maintenance', 'sol_agency': 'DEPARTMENT OF FINANCE',
               'sol_due': '10/9/2026 2:00:00 PM', 'sol_category': 'ERP/financials', 'sol_tech': True,
               'sol_curated': False}
        return [row]


def test_the_moderation_queue_shows_a_solicitation_with_its_brief_and_its_proposal():
    conn = QueueConn()
    items = run(rq.ContractAnnotationQueue().fetch(conn))
    assert len(items) == 1
    it = items[0]
    assert it.subject.startswith(f'Solicitation {EPIN}') and 'SAP Secure Enterprise' in it.subject
    assert it.proposal == f'Replaces contract {CONTRACT}'
    ev = {e.label: e for e in it.evidence}
    assert ev['Solicitation'].href == f'/review/opportunities/upcoming/{EPIN}'
    assert ev['Proposed current contract'].href == f'/procurement/contract/{CONTRACT}'
    assert ev['Agency'].value == 'DEPARTMENT OF FINANCE' and 'Vendor' not in ev
    # A contract's facts join for a contract or for context on the public review list
    # (both are contract ids), never for a solicitation.
    assert "s.target_kind IN ('contract', 'review') AND contract_id = s.target_id" in conn.sql[0], \
        'a solicitation id never borrows a contract that shares it'


def test_the_queue_still_lists_on_a_database_with_no_solicitation_tables():
    """CI's empty stack, or a box before the classifier ever ran."""
    conn = QueueConn(tables=False)
    run(rq.ContractAnnotationQueue().fetch(conn))
    assert 'FROM solicitations' not in conn.sql[0] and 'solicitation_enrichment' not in conn.sql[0]


def test_only_a_verified_volunteer_can_contribute_to_a_solicitation():
    src = open(os.path.join(ROOT, 'routers', 'annotations.py')).read()
    seg = src[src.index('async def contribute_solicitation'):]
    seg = seg[:seg.index('\n@router')]
    assert 'await _submit(request' in seg and 'target_kind="solicitation"' in seg
    helper = src[src.index('async def _submit'):src.index('def _refresh_digital_reform_soon')]
    assert '_contributor(request)' in helper
