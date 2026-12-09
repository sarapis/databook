"""Private projects (PROJECT-SITES-PLAN phase 5, owner 2026-10-18).

`project.read: private` in site.config.yml used to mean the site was served to NO ONE.
It now means the project's members (and admins) read it, at every door, through the one
read rule (projectsites.project_access), and everyone else gets exactly "no site". A private
project may not publish a public question or frame a public Databook page, and must be in
the Workspace registry, where membership is granted.
"""
import importlib.util
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
APP = os.path.join(os.path.dirname(ROOT), 'app')


def _read(*p):
    return io.open(os.path.join(*p), encoding='utf-8').read()


def _ps():
    spec = importlib.util.spec_from_file_location('projectsites_private', os.path.join(ROOT, 'modules', 'projectsites.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _manifest(read='private', questions=(), artifacts=None, home=None):
    proj = {'id': 'comms', 'read': read}
    if artifacts is not None:
        proj['artifacts'] = artifacts
    if home:
        proj['home'] = home
    return {'project': proj, 'docs': [], 'questions': list(questions)}


def test_a_private_project_publishes_only_members_only_questions_and_no_app_pages():
    ps = _ps()
    assert ps.private_errors(_manifest(questions=[{'id': 'q1', 'audience': 'members'}])) == []
    errs = ps.private_errors(_manifest(questions=[{'id': 'q1', 'audience': 'members'},
                                                  {'id': 'q2', 'audience': 'public'}]))
    assert len(errs) == 1 and 'q2' in errs[0] and 'members-only' in errs[0]
    errs = ps.private_errors(_manifest(artifacts=[{'slug': 'dash', 'title': 'D', 'route': 'research.x'},
                                                  {'slug': 'page', 'title': 'P', 'file': {'sha256': 'a' * 64}}]))
    assert len(errs) == 1 and errs[0].endswith('which are public: dash'), 'a standalone file is the site\'s own'
    assert 'home' in ps.private_errors(_manifest(home='research.digital-reform'))[0]
    assert ps.private_errors(_manifest(read='public', questions=[{'id': 'q', 'audience': 'public'}])) == []
    assert 'must be public or private' in ps.private_errors(_manifest(read='members'))[0]


def test_validate_runs_the_private_rules():
    src = _read(ROOT, 'modules', 'projectsites.py')
    v = src[src.index('def validate('):src.index('\ndef ', src.index('def validate(') + 1)]
    assert 'errors += private_errors(manifest)' in v


def test_every_door_reads_the_site_through_the_viewers_membership():
    """A bare `_live(project)` is the PUBLIC view: on a private site it would 404 a
    member, and a door that skipped the gate would serve everyone."""
    for name in ('project_sites.py', 'site_connector.py'):
        src = _read(ROOT, 'routers', name)
        calls = re.findall(r'_live\(([^)]*)\)', src)
        calls = [c for c in calls if c.strip() and not c.startswith('project: str')]
        assert calls, name
        assert all(',' in c for c in calls), f'{name}: a door reads the site without the viewer\'s membership: {calls}'
    ps_router = _read(ROOT, 'routers', 'project_sites.py')
    live = ps_router[ps_router.index('async def _live('):ps_router.index('def _payload(')]
    assert 'if not _served(manifest, member):' in live and 'raise HTTPException(404, "this project has no published version")' in live, \
        'a non-member is told exactly what a project with no site is told'


def test_the_public_listing_never_names_a_private_site():
    src = _read(ROOT, 'routers', 'project_sites.py')
    listing = src[src.index('async def projects():'):src.index('async def _access(')]
    assert 'if proj.get("read", "public") != "public":' in listing and 'continue' in listing


def test_reminders_list_what_each_person_may_see_and_a_private_site_reminds_members_only():
    rem = _read(ROOT, 'routers', 'site_reminders.py')
    due = rem[rem.index('async def reminders_due('):rem.index('@router.post("/_reminders/sent"')]
    assert 'member = await _is_member(people.get(email), project)' in due
    assert 'if private and not member:' in due and 'continue' in due
    assert 'seen = member_view if member else view' in due
    assert 'siteaddress.waiting(seen, keys, answered)' in due and 'sitereminders.listed(seen, waiting,' in due
    helper = rem[rem.index('async def _is_member('):rem.index('@router.get("/_reminders"')]
    assert 'if person_id is None:\n        return False' in helper and 'return False' in helper.split('except', 1)[1], \
        'no account, or one that cannot be read, is not a member: fail closed'


def test_invitations_carry_public_questions_only_and_say_so_on_a_private_site():
    ctl = _read(APP, 'app', 'Http', 'Controllers', 'ProjectSiteAdmin.php')
    w = ctl[ctl.index('public static function waitingOn('):]
    assert "($q['audience'] ?? '') !== 'public'" in w[:600], 'an invitation reaches anyone listed: public questions only'
    inv = ctl[ctl.index('public function inviteAddressee('):ctl.index('public static function waitingOn(')]
    assert 'This site is private, so its questions are for members only and are never put in an invitation' in inv


def test_members_read_the_machine_copies_of_a_private_site_never_cached():
    ctl = _read(APP, 'app', 'Http', 'Controllers', 'ProjectSite.php')
    md = ctl[ctl.index('public function markdown('):ctl.index('private function machineCopy(')]
    assert "'X-Databook-User: ' . $token" in md and 'return self::membersOnly(response($body, 200)' in md
    assert md.index("abort_unless($token, 404)") < md.index("'X-Databook-User: ' . $token"), 'signed out: 404, as for no site'
    mo = ctl[ctl.index('private static function membersOnly('):ctl.index('public function manifest(')]
    assert "'private, no-store')->header('X-Robots-Tag', 'noindex, nofollow')" in mo


def test_only_a_project_admin_makes_a_site_public_or_private_and_the_private_rules_still_apply():
    # J1 (owner, 2026-11-02): a Project admin switches it either way; a manager cannot.
    src = _read(ROOT, 'routers', 'project_sites.py')
    r = src[src.index('async def set_read('):src.index('@router.post("/{project}/content/questions"')]
    assert 'person = await _project_admin(request, project)' in r and '_editor(' not in r
    assert 'if read not in ps.READS:' in r and 'workspaceprojects.is_project(project)' in r
    assert 'return await _change(project, apply)' in r, 'saved like every edit: publish runs validate, so private_errors refuse'
    # Settings › General (docs/MANAGE-SITE-REDESIGN-PLAN.md), a Project admin's page
    hub = _read(APP, 'resources', 'views', 'workspace', 'site', 'settings.blade.php')
    assert "route('my.project.site.read'" in hub, 'the switch is in Settings'
    ctl = _read(APP, 'app', 'Http', 'Controllers', 'ProjectSiteAdmin.php')
    settings = ctl[ctl.index('public function settings('):ctl.index('public function saveSettings(')]
    assert 'abort_unless(\\App\\Custom\\WorkspaceProjects::projectAdmin(' in settings, 'offered to Project admins only'
    web = _read(APP, 'routes', 'web.php')
    assert "Route::post('read', [$c, 'setRead'])->name('my.project.site.read');" in web


def test_members_text_is_marked_and_a_non_member_reviewer_neither_lists_nor_decides_it():
    ps = _ps()
    pub = {'project': {'read': 'public'}, 'docs': [{'slug': 'plan'}, {'slug': 'notes', 'status': 'members'}],
           'questions': [{'slug': 'open-q', 'audience': 'public', 'doc': 'plan'},
                         {'slug': 'mem-q', 'audience': 'members', 'doc': 'plan'},
                         {'slug': 'in-mem-doc', 'audience': 'public', 'doc': 'notes'}]}
    assert not ps.members_only_target(pub, 'question', 'open-q')
    assert ps.members_only_target(pub, 'question', 'mem-q')
    assert ps.members_only_target(pub, 'question', 'in-mem-doc'), 'a question in a members-only document is'
    assert ps.members_only_target(pub, 'document', 'notes') and not ps.members_only_target(pub, 'document', 'plan')
    assert ps.members_only_target(pub, 'question', 'gone'), 'unknown: fail closed'
    assert ps.members_only_target({**pub, 'project': {'read': 'private'}}, 'question', 'open-q'), 'all of a private site'
    arts = {**pub, 'project': {'read': 'public', 'home': '/x', 'artifacts': [
        {'slug': 'open-page'}, {'slug': 'arch', 'status': 'archived'},
        {'slug': 'mem-page', 'status': 'members'}, {'slug': 'wip', 'status': 'draft'}]}}
    assert not ps.members_only_target(arts, 'artifact', 'open-page') and not ps.members_only_target(arts, 'artifact', 'arch')
    assert not ps.members_only_target(arts, 'artifact', 'home'), 'a Databook-served Home is public'
    assert ps.members_only_target(arts, 'artifact', 'mem-page'), 'a members-only page'
    assert ps.members_only_target(arts, 'artifact', 'wip'), 'a draft page'
    assert ps.members_only_target(arts, 'artifact', 'gone'), 'unknown artifact: fail closed'
    assert ps.members_only_target(pub, 'artifact', 'home'), 'no Home on this site: unknown'
    rv =_read(ROOT, 'routers', 'review.py')
    assert rv.count('_reviews(scope, q, i) and _members_may_see(person, i)') == 2, 'both listing paths'
    dec = rv[rv.index('async def _require_decider('):rv.index('def _gate_role(')]
    assert 'members_only_of_id' in dec and 'project_access(person, project)["member"]' in dec
    q = _read(ROOT, 'modules', 'reviewqueue.py')
    assert '"members_only": bool(r["private"])\n                                or self._ps().members_only_target(manifest, r["target_kind"], r["target_id"])' in q


def test_a_private_project_must_be_in_the_registry_where_membership_is_granted():
    src = _read(ROOT, 'routers', 'project_sites.py')
    store = src[src.index('async def store_version('):src.index('LIVE_SQL')]
    assert 'if ps.is_private(body.manifest) and not workspaceprojects.is_project(project):' in store


def test_a_private_sites_pages_are_never_cached_or_indexed_and_the_app_reads_as_the_member():
    ctl = _read(APP, 'app', 'Http', 'Controllers', 'ProjectSite.php')
    assert "$site['private'] = ($site['manifest']['project']['read'] ?? 'public') !== 'public';" in ctl
    page = ctl[ctl.index('protected function page('):ctl.index('public static function documents(')]
    assert "if (!empty($site['private']))" in page
    assert "->header('Cache-Control', 'private, no-store')->header('X-Robots-Tag', 'noindex, nofollow')" in page
    assert "(DatabookAPI::userToken() || !empty($body['private'])) ? 'private, no-store'" in ctl
    layout = _read(APP, 'resources', 'views', 'project-site', 'layout.blade.php')
    assert "|| !empty($site['private']))<meta name=\"robots\" content=\"noindex, nofollow\" />" in layout
    assert "@if(empty($site['private']))<link rel=\"alternate\" type=\"application/json\"" in layout
    for f in ('WorkspaceHub.php', 'SiteConnect.php'):
        src = _read(APP, 'app', 'Http', 'Controllers', f)
        assert "DatabookAPI::siteReq('/project-sites/' . rawurlencode(" in src, f'{f} never reads a private site as the member'
    hub = _read(APP, 'app', 'Http', 'Controllers', 'WorkspaceHub.php')
    fn = hub[hub.index('public static function projectSite('):hub.index('public static function projectSiteStatus(')]
    assert fn.index('Cache::put($key, $live, 60)') < fn.index('DatabookAPI::siteReq('), \
        "a member's view is never put in the shared cache"
