"""Answers and comments on project sites (modules/sitecomments.py; the
site-comments review queue; docs/PROJECT-SITES-PLAN.md phase 2).

The manifest below has the shape project-site/compile emits for
projects/digital-services (Q6 is its members-only question, the decisions' slugs
carry a slash), so the target rules are tested against what a live version holds.
"""
import asyncio
import datetime
import importlib.util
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


sc = _load('sitecomments', 'modules/sitecomments.py')
wp = _load('workspaceprojects', 'modules/workspaceprojects.py')
uid = _load('useridentity_for_sites', 'modules/useridentity.py')
_load('solicitationscope', 'modules/solicitationscope.py')
_load('taskanswers', 'modules/taskanswers.py')
rq = _load('reviewqueue', 'modules/reviewqueue.py')

DS = 'digital-services'
MANIFEST = {
    'project': {'id': DS, 'name': 'Digital Services'},
    'docs': [{'slug': 'start', 'title': 'Start here'},
             {'slug': 'reviewing-renewals', 'title': 'Reviewing renewals'},
             {'slug': 'decisions/2026-10-10-govoss-source', 'title': 'govoss is the source', 'type': 'decision'},
             {'slug': 'footer', 'partial': True}],
    'questions': [
        {'id': f'{DS}:evidence-of-need', 'slug': 'evidence-of-need', 'number': 5, 'audience': 'public',
         'doc': 'reviewing-renewals', 'hidden': False},
        {'id': f'{DS}:reviewer-names', 'slug': 'reviewer-names', 'number': 6, 'audience': 'members',
         'doc': 'reviewing-renewals', 'hidden': False},
        {'id': f'{DS}:retired-one', 'slug': 'retired-one', 'number': 7, 'audience': 'public',
         'doc': 'reviewing-renewals', 'hidden': True},
    ],
}


def run(coro):
    return asyncio.run(coro)


def _src(rel):
    with open(os.path.join(ROOT, rel), encoding='utf-8') as fh:
        return fh.read()


# ── what takes an answer or a comment ────────────────────────────────────────

def test_a_public_question_and_any_document_take_one():
    assert sc.check(MANIFEST, 'question', 'evidence-of-need', 'A renewal notice.')['target_id'] == 'evidence-of-need'
    assert sc.check(MANIFEST, 'document', 'reviewing-renewals', 'Useful.')['target_kind'] == 'document'
    assert sc.check(MANIFEST, 'document', 'decisions/2026-10-10-govoss-source', 'Agreed.')


@pytest.mark.parametrize('kind, target, why', [
    ('question', 'retired-one', 'no such question'),  # hidden
    ('question', 'nope', 'no such question'),
    ('document', 'footer', 'no such document'),       # a partial is not a page
    ('document', 'nope', 'no such document'),
    ('decision', 'start', 'unknown target'),
])
def test_a_target_that_takes_nothing_is_refused(kind, target, why):
    with pytest.raises(sc.Invalid, match=why):
        sc.check(MANIFEST, kind, target, 'Some words.')


def test_an_empty_answer_is_refused_and_text_is_cleaned_and_bounded():
    with pytest.raises(sc.Invalid):
        sc.check(MANIFEST, 'document', 'start', ' \x00 ')
    out = sc.check(MANIFEST, 'document', 'start', 'Fine\x07 words' + 'x' * 5000)
    assert '\x07' not in out['body'] and len(out['body']) == sc.MAX_BODY


def _view(member):
    import importlib.util
    spec = importlib.util.spec_from_file_location('projectsites_sc', os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), 'modules', 'projectsites.py'))
    ps = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ps)
    return ps.for_viewer(DS, MANIFEST, {}, member=member)['manifest']


def test_members_answer_a_members_question_and_no_one_else_can():
    """Phase 5 (2026-10-18). The router passes the VIEWER's manifest: a non-member's lacks
    the members-only question, so answering it is "no such question"; a member's has it."""
    members_qs = [q['slug'] for q in MANIFEST['questions'] if q['audience'] != 'public' and not q.get('hidden')]
    assert members_qs
    for slug in members_qs:
        assert sc.target_error(_view(False), 'question', slug) == 'no such question'
        assert sc.target_error(_view(True), 'question', slug) is None


# ── where it is, and the answers slot in a document ──────────────────────────

def test_anchors_and_labels():
    assert sc.anchor(MANIFEST, 'question', 'evidence-of-need') == '/questions#q5'
    assert sc.anchor(MANIFEST, 'document', 'start') == '/start#comments'
    assert sc.label(MANIFEST, 'question', 'evidence-of-need') == 'Q5'
    assert sc.label(MANIFEST, 'document', 'decisions/2026-10-10-govoss-source') == 'govoss is the source'
    assert sc.label({}, 'question', 'gone') == 'gone'


SLOT = f'<div class="q-answers" data-answers-for="{DS}:evidence-of-need"></div>'


def test_the_answers_slot_says_how_many_and_links_to_questions():
    out = sc.fill_answer_slots('<aside>' + SLOT + '</aside>', DS, {'evidence-of-need': 2}, {'evidence-of-need': 5})
    assert 'href="/sites/digital-services/questions#q5"' in out and '2 answers' in out
    assert 'No answers yet' in sc.fill_answer_slots(SLOT, DS, {}, {'evidence-of-need': 5})
    assert '1 answer ' in sc.fill_answer_slots(SLOT, DS, {'evidence-of-need': 1}, {'evidence-of-need': 5})


def test_a_slot_for_a_question_the_viewer_cannot_answer_stays_empty():
    members = f'<div class="q-answers" data-answers-for="{DS}:reviewer-names"></div>'
    assert sc.fill_answer_slots(members, DS, {}, {'evidence-of-need': 5}) == members


def test_the_live_payload_fills_slots_for_the_questions_this_viewer_sees():
    """Phase 5: every question in the VIEWER's manifest takes answers, members-only ones
    included for members; a non-member's manifest has none of those."""
    src = _src('routers/project_sites.py')
    body = src.split('async def live(', 1)[1].split('\n@router', 1)[0]
    assert 'for q in out["manifest"]["questions"]' in body and 'fill_answer_slots' in body
    assert 'q.get("audience") == ps.PUBLIC' not in body


# ── storing: suspension and the daily limit ──────────────────────────────────

class FakeConn:
    def __init__(self, suspended=False, recent=0):
        self.suspended, self.recent, self.inserted = suspended, recent, []

    async def execute(self, sql, *args):
        return 'UPDATE 1'

    async def fetchval(self, sql, *args):
        if 'project_site_suspension' in sql:
            return 1 if self.suspended else None
        if 'count(*)' in sql:
            return self.recent
        return None

    async def fetchrow(self, sql, *args):
        if sql.startswith('INSERT INTO project_site_comment'):
            self.inserted.append(args)
            return {'id': 41, 'created_at': datetime.datetime(2026, 10, 11, 12, 0)}
        return None


def _submit(conn, kind='question', target='evidence-of-need'):
    return run(sc.submit(conn, 7, DS, MANIFEST, 4, kind, target, 'A renewal notice in the City Record.'))


def test_an_answer_is_published_at_once():
    conn = FakeConn()
    out = _submit(conn)
    assert out['status'] == 'published' and out['id'] == 41
    assert conn.inserted[0][:4] == (DS, 'question', 'evidence-of-need', 7)
    assert conn.inserted[0][5] == 4, 'the version it was written against is kept'


def test_a_suspended_person_is_refused_on_that_project():
    conn = FakeConn(suspended=True)
    with pytest.raises(sc.Suspended):
        _submit(conn)
    assert conn.inserted == []


def test_the_daily_limit_holds():
    with pytest.raises(sc.RateLimited):
        _submit(FakeConn(recent=sc.DAILY_LIMIT))
    assert _submit(FakeConn(recent=sc.DAILY_LIMIT - 1))['status'] == 'published'


def test_a_bad_target_is_refused_before_anything_is_read():
    conn = FakeConn(suspended=True, recent=999)
    with pytest.raises(sc.Invalid):
        _submit(conn, target='nope')


def test_the_public_read_serves_only_published_ones():
    src = _src('modules/sitecomments.py')
    body = src.split('async def for_site(', 1)[1].split('\nasync def ', 1)[0]
    assert "status = 'published'" in body


def test_public_credit_is_annotates_rule():
    rows = [{'id': 1, 'target_kind': 'question', 'target_id': 'evidence-of-need', 'person_id': 7,
             'body': 'x', 'created_at': datetime.datetime(2026, 10, 11)},
            {'id': 2, 'target_kind': 'document', 'target_id': 'start', 'person_id': 8,
             'body': 'y', 'created_at': datetime.datetime(2026, 10, 11)}]

    class C(FakeConn):
        async def fetch(self, sql, *args):
            return rows

    async def credits(acc, ids):
        return {7: 'Val Volunteer'}

    out = run(sc.for_site(C(), DS, None, credits))
    assert out['questions']['evidence-of-need'][0]['credit'] == 'Val Volunteer'
    assert out['documents']['start'][0]['credit'] == sc.ANONYMOUS_CREDIT


# ── moderation: the queue, its project, and its verbs ────────────────────────

def test_the_queue_is_registered_and_declares_what_it_is():
    q = rq.REGISTRY['site-comments']
    assert q.kind == 'moderation' and q.record_in_database and not q.seed_in_git
    # Published before anyone looks (decision 16): honestly NOT safe by construction,
    # so it cannot claim to admit the public on that ground.
    assert q.safe_by_construction is False and q.accepts_public is False


def test_a_sites_answers_are_in_that_sites_project_and_no_other():
    assert wp.project_of(f'site-comments#{DS}') == DS
    assert wp.project_of('site-comments#ops') == 'ops'
    assert wp.project_of('site-comments#not-a-project') is None
    assert wp.project_of('site-comments') is None, 'the bare queue is in no one project'
    assert wp.is_item_scoped('site-comments')
    assert set(wp.projects_touching('site-comments')) == set(wp.projects())


def _person(*grants):
    return uid.Person(id=9, email='r@example.org', name='R',
                      grants=[{'role': r, 'scope': s} for r, s in grants])


def test_a_projects_manager_moderates_its_site_only_and_a_moderator_every_site():
    ds_man = _person(('manager', f'project:{DS}'))
    assert ds_man.may('reviewer', 'site-comments', project=wp.project_of(f'site-comments#{DS}'))
    assert not ds_man.may('reviewer', 'site-comments', project=wp.project_of('site-comments#ops'))
    assert not _person(('member', f'project:{DS}')).may('reviewer', 'site-comments', project=DS)
    assert not _person(('volunteer', None)).may('reviewer', 'site-comments', project=DS)
    mod = _person(('moderator', None))
    assert mod.may('moderator', project=DS) and mod.may('moderator', project='ops'), 'D1: every site'
    assert not mod.may('reviewer', 'program-names'), 'D1: content only, no data queue'


class QueueConn:
    def __init__(self):
        self.updates = []

    async def execute(self, sql, *args):
        return None

    async def fetchrow(self, sql, *args):
        self.updates.append(args)
        return {'id': args[0], 'project': DS, 'status': args[1]}


@pytest.mark.parametrize('verb, status', [('accept', 'published'), ('reject', 'hidden'), ('dismiss', 'hidden')])
def test_keep_and_hide(verb, status):
    conn = QueueConn()
    out = run(rq.REGISTRY['site-comments'].on_decision(conn, rq.Decision(item_id='41', verb=verb, actor='person:9')))
    assert out['status'] == status and conn.updates[0][:3] == (41, status, 'person:9')


def test_nobody_moderates_their_own_answer():
    """The review router refuses a decision by the person submitted_by names."""
    src = _src('modules/reviewqueue.py')
    body = src.split('class SiteCommentsQueue', 1)[1].split('\nclass ', 1)[0]
    assert 'async def submitted_by' in body and 'SELECT person_id FROM project_site_comment' in body


def test_hiding_takes_it_off_the_public_read():
    """Hidden = not 'published', which is all the public read serves."""
    assert sc.STATUSES == ('published', 'hidden')


# ── the doors ────────────────────────────────────────────────────────────────

def _endpoint(fn):
    src = _src('routers/project_sites.py')
    return src.split(f'async def {fn}(', 1)[1].split('\n@router', 1)[0]


def test_answering_needs_a_signed_in_person_and_refuses_the_legacy_path():
    body = _endpoint('comment')
    assert 'await gate(request, "person")' in body and 'if person is None' in body
    # the target is checked against the LIVE manifest, never the request alone
    assert 'await _live(project, access["member"])' in body


def test_suspending_needs_the_projects_manager():
    """Owner, 2026-10-30: a project's MANAGERS moderate its site (test_project_access.py),
    no longer any reviewer of the site-comments queue."""
    src = _src('routers/project_sites.py')
    mod = src.split('async def _moderator(', 1)[1].split('\n@router', 1)[0]
    assert 'ps.project_access(person, project)["manager"]' in mod
    for fn in ('suspensions', 'suspend', 'lift'):
        assert 'await _moderator(request, project)' in _endpoint(fn), fn


def test_nothing_here_is_under_the_edge_cached_prefix():
    assert 'prefix="/project-sites"' in _src('routers/project_sites.py')


# ── decision 22: comments on an artifact ─────────────────────────────────────

WITH_ARTIFACTS = {**MANIFEST, 'project': {**MANIFEST['project'], 'home': 'research.digital-reform',
    'artifacts': [{'slug': 'contracts', 'title': 'Contracts', 'route': 'research.digital-reform.contracts'},
                  {'slug': 'master-agreements', 'title': 'Master agreements', 'route': 'research.digital-reform.agreements'}]}}


def test_an_artifact_and_home_take_a_comment():
    assert sc.check(WITH_ARTIFACTS, 'artifact', 'contracts', 'The queue is useful.')['target_kind'] == 'artifact'
    assert sc.check(WITH_ARTIFACTS, 'artifact', 'home', 'Clear.')['target_id'] == 'home'


@pytest.mark.parametrize('manifest, target', [
    (WITH_ARTIFACTS, 'reviewing-renewals'),   # a document is not an artifact
    (WITH_ARTIFACTS, 'nope'),
    (MANIFEST, 'home'),                       # no Databook page serves this project's Home
    (MANIFEST, 'contracts'),                  # lists no artifacts at all
])
def test_a_page_the_project_does_not_list_takes_no_comment(manifest, target):
    with pytest.raises(sc.Invalid, match='no such page'):
        sc.check(manifest, 'artifact', target, 'Some words.')


def test_an_artifacts_anchor_and_label():
    assert sc.anchor(WITH_ARTIFACTS, 'artifact', 'master-agreements') == '/master-agreements#comments'
    assert sc.anchor(WITH_ARTIFACTS, 'artifact', 'home') == '#comments'
    assert sc.label(WITH_ARTIFACTS, 'artifact', 'master-agreements') == 'Master agreements'
    assert sc.label(WITH_ARTIFACTS, 'artifact', 'home') == 'Home'


def test_the_public_read_files_artifact_comments_apart():
    rows = [{'id': 1, 'target_kind': 'artifact', 'target_id': 'contracts', 'person_id': 7,
             'body': 'x', 'created_at': datetime.datetime(2026, 10, 12)},
            {'id': 2, 'target_kind': 'document', 'target_id': 'start', 'person_id': 7,
             'body': 'y', 'created_at': datetime.datetime(2026, 10, 12)}]

    class C(FakeConn):
        async def fetch(self, sql, *args):
            return rows

    out = run(sc.for_site(C(), DS))
    assert list(out['artifacts']) == ['contracts'] and list(out['documents']) == ['start']


def test_the_existing_table_learns_the_artifact_kind_once():
    """CREATE TABLE IF NOT EXISTS leaves prod's table and its CHECK as they were, so
    the constraint is replaced by a MIGRATION, which does nothing once applied (no
    lock on every restart) and is one statement (ensure_schema splits DDL on `;`)."""
    assert "CHECK (target_kind IN ('question', 'document', 'artifact'))" in sc.DDL
    via, _private, _team, mig = sc.MIGRATIONS   # how an answer arrived (§10.2), a private answer (R2) twice, then the kind
    assert via == "ALTER TABLE project_site_comment ADD COLUMN IF NOT EXISTS via text"
    assert "NOT LIKE '%artifact%'" in mig and 'DROP CONSTRAINT project_site_comment_target_kind_check' in mig
    assert "CHECK (target_kind IN ('question', 'document', 'artifact'))" in mig
    src = _src('modules/sitecomments.py')
    assert 'DDL.split(";") if s.strip()] + MIGRATIONS' in src
