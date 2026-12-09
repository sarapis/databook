"""Volunteer annotations (modules/annotate.py, routers/annotations.py, the
contract-annotations review queue). docs/VOLUNTEER-ANNOTATION-PLAN.md §5.

What must hold for any client:
- a submission is checked when it is SENT, so a bad one never reaches a reviewer;
- nothing pending is ever public, and an opinion is public only as a count once
  enough people gave one;
- a contributor is credited by name only if they opted in;
- only a verified, approved person can contribute.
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
annotate = _load('annotate', 'modules/annotate.py')
ident = _load('useridentity_real', 'modules/useridentity.py')

KNOWN = {'CT1-260-20268804095', 'CT1-069-20228800288'}


class FakeConn:
    """Answers only what validate() asks: does this contract exist."""

    def __init__(self, rows=(), ops=()):
        self.rows, self.ops = list(rows), list(ops)

    async def fetchval(self, sql, *args):
        if 'FROM contracts' in sql:
            return 1 if args[0] in KNOWN else None
        return 0

    async def execute(self, sql, *args):
        return None

    async def fetch(self, sql, *args):
        if 'FROM annotation_overlay' in sql:
            return self.rows
        if 'FROM annotation_submission' in sql:
            return self.ops
        if 'FROM person' in sql:
            return [{'id': 7, 'display_name': 'Val Volunteer', 'public_attribution': True},
                    {'id': 8, 'display_name': 'Pat Private', 'public_attribution': False}]
        return []


def run(coro):
    return asyncio.get_event_loop().run_until_complete(coro) if False else asyncio.run(coro)


def check(field, payload, target='CT1-260-20268804095'):
    return run(annotate.validate(FakeConn(), target, field, payload))


SRC = {'source_url': 'https://a856-cityrecord.nyc.gov/RequestDetail/20251234567'}


# ── checked when sent ─────────────────────────────────────────────────────────

def test_each_field_accepts_a_good_value():
    assert check('successor', {'value': 'ct1-069-20228800288', **SRC})['value'] == \
        {'contract_id': 'CT1-069-20228800288'}
    assert check('category', {'value': 'GIS/mapping', **SRC})['value'] == \
        {'function_category': 'GIS/mapping', 'tech_relevant': True}
    assert check('category', {'value': 'not-digital', **SRC})['value'] == {'tech_relevant': False}
    note = check('note', {'body': 'The agency announced a rebid in its 2026 plan.', **SRC})
    assert note['kind'] == 'note' and note['value'] is None
    op = check('build_vs_buy', {'value': 'Disagree', 'body': 'it is commodity software'})
    assert op['kind'] == 'opinion' and op['value'] == {'opinion': 'disagree'}


@pytest.mark.parametrize('field, payload, why', [
    ('rating', {**SRC}, 'not a registered field'),
    ('successor', {'value': 'CT1-260-20268804095', **SRC}, 'a contract cannot succeed itself'),
    ('successor', {'value': 'CT1-999-00000000000', **SRC}, 'the successor must exist'),
    ('successor', {'value': 'CT1-069-20228800288'}, 'a correction needs a source'),
    ('successor', {'value': 'CT1-069-20228800288', 'source_url': 'javascript:alert(1)'},
     'only http(s) sources'),
    ('category', {'value': 'Blockchain', **SRC}, 'only the classifier vocabulary'),
    ('note', {'body': 'too short', **SRC}, 'a note must say something'),
    ('note', {'body': 'A long enough note about the renewal.'}, 'a note needs a source'),
    ('build_vs_buy', {'value': 'maybe'}, 'only agree/disagree/unsure'),
])
def test_a_bad_submission_never_reaches_a_reviewer(field, payload, why):
    with pytest.raises(annotate.Invalid):
        check(field, payload)
        pytest.fail(why)


def test_an_unknown_contract_is_refused():
    with pytest.raises(annotate.Invalid, match='no such contract'):
        check('note', {'body': 'A long enough note about the renewal.', **SRC},
              target='CT1-999-00000000000')


def test_control_characters_are_stripped_and_text_is_bounded():
    out = check('note', {'body': 'Rebid\x00 announced \x07in the plan.' + 'x' * 5000, **SRC})
    assert '\x00' not in out['body'] and '\x07' not in out['body']
    assert len(out['body']) == annotate.MAX_BODY


# ── nothing pending is public ────────────────────────────────────────────────

def test_the_public_read_serves_only_accepted_overlay_rows_and_counted_opinions():
    src = open(os.path.join(ROOT, 'modules', 'annotate.py')).read()
    start = src.index('async def for_contracts')
    body = src[start:src.index('\nasync def ', start + 1)]      # that function only
    assert 'FROM annotation_overlay' in body and 'superseded_at IS NULL' in body
    # The only read of submissions in the public path is the opinion tally.
    assert body.count('FROM annotation_submission') == 1
    assert "status = 'counted'" in body and "field = 'build_vs_buy'" in body
    assert "'pending'" not in body


def test_an_opinion_is_public_only_once_enough_people_gave_one():
    ops = [{'target_id': 'A', 'opinion': 'agree', 'n': 1},
           {'target_id': 'A', 'opinion': 'disagree', 'n': 1},
           {'target_id': 'B', 'opinion': 'agree', 'n': 2},
           {'target_id': 'B', 'opinion': 'unsure', 'n': 1}]
    out = run(annotate.for_contracts(FakeConn(ops=ops), ['A', 'B'], None))
    assert 'build_vs_buy' not in out.get('A', {}), 'two people must not be public'
    assert out['B']['build_vs_buy'] == {'raters': 3, 'agree': 2, 'disagree': 0, 'unsure': 1}


def test_a_contributor_is_named_only_if_they_opted_in():
    day = dt.datetime(2026, 10, 1, tzinfo=dt.timezone.utc)
    rows = [{'target_id': 'A', 'field': 'note', 'value': '{}', 'replaced_value': None,
             'contributed_by': who, 'decided_by': 'person:2', 'decided_at': day,
             'checked_at': None, 'source_url': 'https://x.test/',
             'body': 'b'} for who in (7, 8)]
    out = run(annotate.for_contracts(FakeConn(rows=rows), ['A'], FakeConn()))
    credits = [n['credit'] for n in out['A']['notes']]
    assert credits == ['Val Volunteer', annotate.ANONYMOUS_CREDIT]
    # No accounts database: everyone anonymous, never an id or an email.
    out = run(annotate.for_contracts(FakeConn(rows=rows), ['A'], None))
    assert {n['credit'] for n in out['A']['notes']} == {annotate.ANONYMOUS_CREDIT}


# ── the review queue ─────────────────────────────────────────────────────────

def test_the_queue_admits_the_public_only_because_it_is_safe_by_construction():
    q = rq.REGISTRY['contract-annotations']
    assert q.accepts_public and q.safe_by_construction
    assert rq.DISMISS in q.verbs, 'public input needs the spam verb'
    assert q.record_in_database and not q.seed_in_git


def test_a_decision_and_what_it_publishes_land_in_one_transaction():
    src = open(os.path.join(ROOT, 'routers', 'review.py')).read()
    body = src[src.index('async def record_decision'):src.index('def _refresh_digital_reform_soon')]
    tx = body.index('async with conn.transaction():')
    assert tx < body.index('await rq.record(') < body.index('await q.on_decision(')


def test_a_superseded_submission_cannot_be_published():
    """The contributor withdrew it by sending a newer one."""
    class Conn(FakeConn):
        async def fetchrow(self, sql, *args):
            return {'id': 1, 'status': 'superseded', 'target_id': 'A', 'field': 'note',
                    'value': None, 'person_id': 7, 'source_url': None, 'body': 'b'}
    with pytest.raises(annotate.Invalid, match='superseded'):
        run(annotate.decide(Conn(), 1, rq.ACCEPT, 'person:2'))


# ── who may contribute ───────────────────────────────────────────────────────

def test_contributing_needs_an_approved_person_and_reviewers_count():
    P = ident.Person
    assert P(1, 'e', 'n', [{'role': 'volunteer', 'scope': None}]).may('volunteer')
    assert P(1, 'e', 'n', [{'role': 'reviewer', 'scope': 'program-names'}]).may('volunteer')
    assert P(1, 'e', 'n', [{'role': 'admin', 'scope': None}]).may('volunteer')
    assert P(1, 'e', 'n', []).may('volunteer'), 'D10: contributing is open to everyone signed in'
    # ...and contributing does not make a volunteer a reviewer.
    assert not P(1, 'e', 'n', [{'role': 'volunteer', 'scope': None}]).may('reviewer')


def test_the_legacy_path_without_a_person_cannot_contribute():
    src = open(os.path.join(ROOT, 'routers', 'annotations.py')).read()
    body = src[src.index('async def _contributor'):src.index('@router.get("/fields")')]
    assert 'gate(request, "volunteer")' in body
    assert 'if person is None' in body and 'HTTPException(401' in body
    # both contribute endpoints go through the one _submit, which starts there
    for ep in ('async def _submit', 'async def my_contributions'):
        seg = src[src.index(ep):]
        seg = seg[:seg.index('\n@router') if '\n@router' in seg else len(seg)]
        assert '_contributor(request)' in seg, ep
    for ep in ('async def contribute(', 'async def contribute_solicitation('):
        seg = src[src.index(ep):]
        seg = seg[:seg.index('\n@router') if '\n@router' in seg else len(seg)]
        assert 'await _submit(request' in seg, ep


def test_reversing_an_accepted_category_puts_the_projection_back():
    """Measured on a real Postgres: without this, a reversed accept vanished from
    the public read while every Digital Services page kept the withdrawn category
    (it lives on in digital_contract_enrichment)."""
    src = open(os.path.join(ROOT, 'modules', 'annotate.py')).read()
    body = src[src.index('async def decide'):src.index('async def _materialize_category')]
    withdraw = body.index('RETURNING field, replaced_value')
    assert withdraw < body.index('_restore_category(') < body.index("if status != \"accepted\"")
    mat = src[src.index('async def _materialize_category'):src.index('async def _restore_category')]
    assert '"curated": bool(before["curated"])' in mat, \
        'the restore must know whether the old value was itself a hand curation'


# ── moderating opinions (§5.3) ───────────────────────────────────────────────

def test_moderation_only_moves_opinions_between_counted_and_voided():
    """A superseded opinion (the person changed their mind) must never come back,
    and nothing but build-vs-buy opinions may be touched."""
    calls = []

    class Conn(FakeConn):
        async def execute(self, sql, *args):
            calls.append((sql, args))
            return 'UPDATE 2'

    assert run(annotate.set_opinions_counted(Conn(), 7, False, 'person:2')) == 2
    sql, args = calls[-1]
    assert "field = 'build_vs_buy'" in sql and 'status = $2' in sql
    assert args[:3] == (7, 'counted', 'voided') and args[3] == 'person:2'
    run(annotate.set_opinions_counted(Conn(), 7, True, 'person:2', 'CT1-260-20268804095'))
    sql, args = calls[-1]
    assert args[1:3] == ('voided', 'counted') and 'target_id = $5' in sql
    assert args[4] == 'CT1-260-20268804095'


def test_a_moderation_is_always_attributed():
    with pytest.raises(annotate.Invalid):
        run(annotate.set_opinions_counted(FakeConn(), 7, False, '  '))


def test_only_reviewers_of_this_queue_moderate_or_read_reasons():
    src = open(os.path.join(ROOT, 'routers', 'annotations.py')).read()
    for ep in ('async def opinions', 'async def _moderate'):
        seg = src[src.index(ep):]
        seg = seg[:seg.index('\n\n\n') if '\n\n\n' in seg else len(seg)]
        assert '_opinion_moderator(request)' in seg, ep
    # The one check: content moderation (D1): a Moderator, or a Manager of the project that
    # governs opinions (test_project_grants.py runs it).
    seg = src[src.index('async def _opinion_moderator'):]
    seg = seg[:seg.index('\n\n\n')]
    assert 'person.may("moderator", project=wp.project_of(OPINIONS_UNIT))' in seg
    assert 'raise HTTPException(403' in seg
    for ep in ('async def void_opinions', 'async def restore_opinions'):
        seg = src[src.index(ep):src.index(ep) + 200]
        assert '_moderate(request' in seg, ep
