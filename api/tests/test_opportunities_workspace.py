"""The Digital Services Workspace consolidated (docs/OPPORTUNITIES-PLAN.md §4.4, §5 steps 6-7).

Four tasks became two: Opportunities (it replaced Renewal review and Upcoming
solicitations) and Open-source and AI-coding assessments (it replaced Open-source
alternatives and License replacements, and folds the data queues that judge a product
line or publisher). Pinned here, each SITE-WIDE and mutation-checked:

  - the project's task list, from the one data file the api and the app read;
  - EVERY OLD WORKSPACE ROUTE 301s to a live new route, through ONE map
    (App\\Custom\\WorkspaceMoves), and no GET route under an old task's prefix serves a
    page any more (a test over web.php; site_consistency checks the live site);
  - ONE READER PER STORE: the stores the old tasks kept (contract_review, review_evidence,
    solicitation_brief, solicitation_evidence, review_question_ai, annotation_*,
    review_decision) are read in SQL only by their owners, and the Workspace's app code
    reaches their endpoints only through App\\Custom\\OpportunityDossier;
  - THE LIST'S COUNTS ARE THE WORKSPACE'S: the task, /my's count and Do next all read the
    one list (routers/opportunities.entries, counted by opportunities.counts);
  - every AI value the Workspace prints carries its AI mark (with #942/#943's scans in
    test_assessment_units.py and test_opportunities_page.py, which cover these views too).
"""
import importlib.util
import io
import json
import os
import re
import datetime

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
API = os.path.join(ROOT, 'api')
APP = os.path.join(ROOT, 'app')
WEB = 'app/routes/web.php'
MOVES = 'app/app/Custom/WorkspaceMoves.php'
DOSSIER = 'app/app/Custom/OpportunityDossier.php'


def _read(rel):
    return io.open(os.path.join(ROOT, rel), encoding='utf-8').read()


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, rel))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


opp = _load('opps_ws_mod', 'modules/opportunities.py')
wp = _load('wp_ws_mod', 'modules/workspaceprojects.py')
md = _load('md_ws_mod', 'modules/mydashboard.py')


# ── 1. the task list ───────────────────────────────────────────────────────────

SUPERSEDED_TASKS = {'renewals', 'solicitations', 'open-source', 'queue:license-replacements',
                    'queue:ai-coding', 'queue:assessment-rehome'}
FOLDED = {'license-replacements', 'ai-coding', 'assessment-rehome'}


def _ds():
    data = json.loads(_read('api/seed/workspace_projects.json'))
    return next(p for p in data['projects'] if p['slug'] == 'digital-services')


def test_the_digital_services_project_has_two_tasks_beside_the_group_h_queues():
    ds = _ds()
    keys = [t['key'] for t in ds['tasks']]
    assert keys == ['opportunities', 'assessments', 'queue:tech-scope-cases', 'queue:publisher-cases', 'vendor-hq'], keys
    assert not SUPERSEDED_TASKS & set(keys)
    assert ds['first_task'] == 'opportunities'
    by = {t['key']: t for t in ds['tasks']}
    assert set(by['assessments']['governs']) == FOLDED
    # Every unit the two old tasks governed is the new task's: no grant loses its reach.
    assert set(by['opportunities']['governs']) == {
        'contract-reviews', 'contract-annotations#contract', 'opinions',
        'contract-annotations#solicitation', 'contract-annotations#opportunity'}
    for q in FOLDED:
        assert wp.project_of(q) == 'digital-services'


def test_a_folded_queue_is_its_tasks_in_the_api_and_the_app_alike():
    for q in FOLDED:
        assert wp.task_of(q) == 'assessments'
    assert wp.task_of('tech-scope-cases') == 'queue:tech-scope-cases'
    assert wp.task_of('org-names') == 'queue:org-names'
    php = _read('app/app/Custom/WorkspaceProjects.php')
    fn = php[php.index('public static function taskOf('):]
    fn = fn[:fn.index('\n    }\n')]
    assert "!str_starts_with($t['key'], 'queue:')" in fn and "in_array($queue, $t['governs'] ?? [], true)" in fn
    # The menu, the shell's active-task mark and /my all fold through it.
    assert 'WorkspaceProjects::taskOf($q[\'queue\'])' in _read('app/app/Custom/WorkspaceNav.php')
    assert 'WorkspaceProjects::taskOf($wsQueue)' in _read('app/resources/views/components/db/workspace.blade.php')
    assert "WorkspaceProjects::taskOf((string) ($q['queue'] ?? '')) !== 'assessments'" in \
        _read('app/app/Http/Controllers/MyDashboard.php')
    review = _read('api/routers/review.py')
    assert 'return wp.task_of(queue)' in review, "/my's activity must name the folded task"


# ── 2. every old Workspace route 301s to a live new route ─────────────────────

_ROUTE = re.compile(r"Route::(get|post)\('([^']+)',(.*?);\n", re.S)
# The old tasks' prefixes. Any GET route under one is a move, never a page.
OLD_PREFIXES = ('/review/renewals', '/review/solicitations', '/review/open-source')


def _moves(src=None):
    src = src if src is not None else _read(MOVES)
    body = src[src.index('public const MAP = ['):]
    body = body[:body.index('];')]
    return dict(re.findall(r"'([^']+)'\s*=>\s*\['([a-z.\-]+)'", body))


def _routes(web=None):
    web = web if web is not None else _read(WEB)
    out = []
    for m in _ROUTE.finditer(web):
        verb, path, stmt = m.groups()
        name = re.search(r"->name\('([^']+)'\)", stmt)
        # the action: the statement before its first chained call
        action = re.split(r"\)\s*->(?:name|where|middleware)\(", stmt, maxsplit=1)[0]
        out.append({'verb': verb, 'path': path, 'action': action, 'chain': stmt,
                    'name': name.group(1) if name else None})
    return out


def _old_route_problems(web=None, moves=None):
    moves = moves if moves is not None else _moves()
    routes = _routes(web)
    gets = {r['path']: r for r in routes if r['verb'] == 'get'}
    named = {r['name']: r for r in routes if r['name']}
    bad = []
    for old, target in moves.items():
        r = gets.get(old)
        if r is None:
            bad.append(f'{old}: no GET route (an old address must keep answering, with a 301)')
            continue
        if 'WorkspaceMoves::' not in r['action'] or ', 301)' not in r['action']:
            bad.append(f'{old}: does not 301 through WorkspaceMoves')
        t = named.get(target)
        if t is None:
            bad.append(f'{old}: its target route {target} is not declared')
        elif 'redirect' in t['action'] or '::class' not in t['action']:
            bad.append(f'{old}: its target {target} is not a live page (a controller action)')
        elif old.startswith(OLD_PREFIXES) and 'workspace:person' not in t['chain']:
            # an old TASK goes to a Workspace page; the one menu's moves (Resources, the
            # review glossary) go to About's public pages, docs/ONE-MENU-PLAN.md §3
            bad.append(f'{old}: its target {target} is not a Workspace page')
    for path, r in gets.items():
        if path.startswith(OLD_PREFIXES) and path not in moves:
            bad.append(f'{path}: a GET route under an old task that is not in WorkspaceMoves::MAP')
    return bad


def test_every_old_workspace_route_301s_to_a_live_new_route():
    assert not _old_route_problems(), _old_route_problems()
    moves = _moves()
    assert {'/review/renewals', '/review/renewals/{contract}', '/review/renewals/export', '/review/solicitations',
            '/review/solicitations/{epin}', '/review/open-source'} <= set(moves), 'non-vacuity'


def test_the_scan_catches_an_old_page_that_still_renders_and_a_dead_target():
    web = _read(WEB)
    old = "Route::get('/review/open-source', fn () => redirect(\\App\\Custom\\WorkspaceMoves::assessments(), 301))"
    assert old in web
    mutated = web.replace(old, "Route::get('/review/open-source', [ProcurementController::class, 'openSourceWorkspace'])")
    assert any('/review/open-source: does not 301' in b for b in _old_route_problems(mutated))
    sneaked = web + "\nRoute::get('/review/renewals/new-page', [X::class, 'y'])->name('x');\n"
    assert any('new-page' in b for b in _old_route_problems(sneaked))
    moves = dict(_moves(), **{'/review/renewals': 'review.gone'})
    assert any('review.gone is not declared' in b for b in _old_route_problems(None, moves))


def test_the_item_and_the_filters_are_carried():
    src = _read(MOVES)
    assert "route('review.opportunity', ['kind' => 'renewal', 'id' => $contract])" in src
    assert "route('review.opportunity', ['kind' => 'upcoming', 'id' => $epin])" in src
    # The old queue's filters each have a twin the api's list understands.
    filters = dict(re.findall(r"'(expiring_\w+)' => '(\w+)'", src))
    assert filters == {'expiring_flag': 'flag', 'expiring_year': 'year', 'expiring_agency': 'agency',
                       'expiring_product': 'product', 'expiring_license': 'license'}
    ctl = _read('app/app/Http/Controllers/OpportunitiesWorkspace.php')
    for page_name, api_name in (('flag', 'flag'), ('year', 'year'), ('agency', 'agency'),
                                ('product', 'product'), ('license', 'license_only')):
        assert f"'{page_name}' => '{api_name}'" in ctl
    router = _read('api/routers/opportunities.py')
    assert 'flag: str = ""' in router and 'license_only: str = ""' in router


def test_the_carried_filters_select_what_the_old_queue_selected():
    today = datetime.date(2026, 10, 21)
    rows = [_entry('renewal', 'CT1-1', 3, flags=['non_competitive'], end='2027-01-15', line='AutoCAD', pub='Autodesk',
                   lic=True),
            _entry('renewal', 'CT1-2', 9, flags=[], end='2027-07-01', line='Office', pub='Microsoft'),
            _entry('upcoming', 'E1', 2)]
    del today
    got = lambda **kw: [e['id'] for e in opp.select(rows, **kw)[0]]
    assert got(flag='non_competitive') == ['CT1-1']
    assert got(year=2027) == ['CT1-1', 'CT1-2']
    assert got(product='Autodesk') == ['CT1-1'] and got(product='Office') == ['CT1-2']
    assert got(license_only=True) == ['CT1-1']


# ── 3. one reader per store ────────────────────────────────────────────────────

# The stores the four old tasks kept, and EVERY file that reads each in SQL today. A new
# reader fails here: read the store through its owner's function or endpoint instead.
READERS = {
    'contract_review': {
        'api/routers/contract_review.py',      # the owner (and reviews_of, for /my's activity)
        'api/modules/reviewqueue.py',          # the contract-reviews moderation queue
        'api/sign_typed_records.py',           # signs accepted reviews as Typed Standards records
        'api/modules/contractreviews.py',      # the table's own DDL module: counts duplicate live
                                               # reviews before the one-live-review index (L24)
    },
    'review_evidence': {
        'api/routers/contract_review.py',      # the owner
        'api/routers/ask.py',                  # saving an Ask answer as evidence checks it is not already saved
        'api/modules/reviewqueue.py',          # the moderation queue shows a review's evidence
        'api/sign_typed_records.py',
    },
    'solicitation_evidence': {
        'api/routers/solicitation_briefs.py',  # the owner (and evidence_of, for /my's activity)
        'api/routers/ask.py',
    },
    'solicitation_brief': {
        'api/routers/solicitation_briefs.py',  # the owner
        'api/routers/opportunities.py',        # the entry's public brief, marked AI (step 3)
        'api/draft_opportunity_briefs.py',     # drafts ahead (step 3; dry run unless --apply)
    },
    'review_question_ai': {
        'api/routers/contract_review.py',      # the owner
        'api/routers/opportunities.py',        # a renewal entry's public brief, marked AI (step 3)
        'api/draft_opportunity_briefs.py',
        'api/sign_typed_records.py',
    },
    'annotation_submission': {
        'api/modules/annotate.py',             # the owner
        'api/modules/taskanswers.py', 'api/modules/reviewqueue.py',   # moderation and spot checks
        'api/sign_typed_records.py',
        'api/site_consistency.py',             # checks no pending words reach a public page (read only)
    },
    'annotation_overlay': {
        'api/modules/annotate.py',             # the owner
        'api/build_opportunity_links.py',      # an accepted current-contract correction becomes a reviewed link
        'api/routers/review_priority.py',
    },
    'review_decision': {
        'api/modules/reviewqueue.py',          # the owner
        'api/modules/taskanswers.py', 'api/modules/classificationcases.py', 'api/modules/assessmentunit.py',
        'api/routers/review.py',               # /my's activity: a decision against the item's current one
    },
}
_SKIP_DIRS = {'tests', '__pycache__', 'seed', 'extractors'}


def _sql_readers(read=None):
    read = read or (lambda p: io.open(p, encoding='utf-8').read())
    found = {t: set() for t in READERS}
    for base, dirs, files in os.walk(API):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
        for f in files:
            if not f.endswith('.py'):
                continue
            path = os.path.join(base, f)
            rel = os.path.relpath(path, ROOT)
            src = read(path)
            for t in READERS:
                if re.search(rf"\b(?:FROM|JOIN)\s+{t}\b", src):
                    found[t].add(rel)
    return found


def test_nothing_reads_a_superseded_store_around_its_owner():
    found = _sql_readers()
    extra = {t: sorted(found[t] - READERS[t]) for t in READERS if found[t] - READERS[t]}
    assert not extra, f'a new direct reader of a store the old tasks kept: {extra}'
    assert found['contract_review'] and found['solicitation_evidence'], 'non-vacuity'
    # /my's dashboard reads them through their owners now.
    review = _read('api/routers/review.py')
    assert 'contract_review.reviews_of(conn' in review and 'solicitation_briefs.evidence_of(conn' in review


def test_the_scan_catches_a_new_direct_reader():
    target = os.path.join(API, 'routers', 'review.py')
    real = io.open(target, encoding='utf-8').read()
    fake = lambda p: (real + '\nX = "SELECT * FROM contract_review"\n') if p == target else io.open(p, encoding='utf-8').read()
    assert 'api/routers/review.py' in _sql_readers(fake)['contract_review']


# The app: the endpoints that own those stores. A Workspace page READS them only through
# OpportunityDossier; the only other callers are POST actions (save or remove evidence from
# Ask or the dossier, "not useful" feedback), which write through the same owners.
STORE_ENDPOINTS = ('/contract-review/', '/solicitation-briefs', '/oce/digital-reform/review/')
POST_ONLY = {'app/app/Http/Controllers/ProcurementController.php', 'app/app/Http/Controllers/SolicitationBriefs.php'}
# ALLOWLIST: the PUBLIC contract page's "Community review" block reads the reviews that
# count (accepted only, the api's /community reader), never the Workspace's.
PUBLIC_READS = {('app/app/Http/Controllers/ProcurementController.php', '/community')}


def _app_store_calls(read=_read):
    bad = []
    for base, _dirs, files in os.walk(os.path.join(APP, 'app')):
        for f in files:
            if not f.endswith('.php'):
                continue
            rel = os.path.relpath(os.path.join(base, f), ROOT)
            src = read(rel)
            for m in re.finditer(r"DatabookAPI::(\w+)\(([^;]*?)\);", src, re.S):
                call, args = m.groups()
                if not any(ep in args for ep in STORE_ENDPOINTS):
                    continue
                if rel == DOSSIER:
                    continue
                if rel in POST_ONLY and call == 'adminReq' and "'post'" in args:
                    continue
                if any(rel == f and tail in args for f, tail in PUBLIC_READS):
                    continue
                bad.append(f'{rel}: {call}({args.strip()[:70]})')
    return bad


def test_the_workspace_reaches_those_stores_only_through_the_dossier_reader():
    assert not _app_store_calls(), _app_store_calls()
    d = _read(DOSSIER)
    for ep in STORE_ENDPOINTS:
        assert ep in d, f'non-vacuity: the dossier reads {ep}'


def test_the_scan_catches_a_second_app_reader():
    rel = 'app/app/Http/Controllers/OpportunitiesWorkspace.php'
    fake = lambda r: (_read(r) + "\nDatabookAPI::adminReq('/solicitation-briefs/' . $x, 'get', null, 5);\n") \
        if r == rel else _read(r)
    assert any(rel in b for b in _app_store_calls(fake))


def test_the_workspace_task_reads_the_one_list():
    src = _read('app/app/Http/Controllers/OpportunitiesWorkspace.php')
    reads = re.findall(r"DatabookAPI::reqOCE\w*\('([^'?]+)", src)
    assert reads and all(r.startswith('/oce/opportunities') for r in reads), reads
    assert set(re.findall(r"DatabookAPI::(\w+)\(", src)) == {'reqOCE'}
    assert "'sort' => 'workspace'" in src
    assert 'OpportunityDossier::records(' in src


# ── 4. the list's counts are the Workspace's ───────────────────────────────────

def _entry(kind, eid, months, flags=(), end=None, line=None, pub=None, lic=False):
    date = end or (datetime.date(2026, 10, 21) + datetime.timedelta(days=int(months * 30.4375))).isoformat()
    return {'kind': kind, 'id': eid, 'title': eid, 'agency': {'name': 'A', 'published_as': 'A', 'org_id': 1, 'group': 'g'},
            'vendor': {'name': 'V'}, 'value': {'amount': 1.0, 'kind': 'committed'}, 'purchase_kind': '',
            'decision': {'date': date, 'months_away': months, 'basis': 'contract end date' if kind == 'renewal'
                         else 'responses due', 'end_date': date if kind == 'renewal' else None},
            'oss': {'has_candidate': False, 'candidates': []}, 'ai_coding': None, 'flags': list(flags),
            'product': {'product_line': line, 'publisher': pub, 'status': 'line' if line else 'none'},
            'is_license': lic, 'rating': None}


def test_the_workspace_order_puts_the_planning_window_first_and_loses_no_entry():
    rows = [_entry('renewal', 'R1', 2), _entry('renewal', 'R2', 8), _entry('upcoming', 'U1', 0.5),
            _entry('upcoming', 'U2', 11), _entry('renewal', 'R3', 20), _entry('renewal', 'R4', 6)]
    got, applied = opp.select(rows, sort='workspace')
    assert [e['id'] for e in got] == ['R4', 'R2', 'U2', 'U1', 'R1', 'R3']
    assert applied['sort'] == 'workspace'
    assert sorted(e['id'] for e in got) == sorted(e['id'] for e in opp.select(rows)[0])
    head = [e for e in got if opp.in_planning_window(e)]
    assert got[:len(head)] == head and len(head) == opp.counts(rows)['planning_window'] == 3


def test_the_dashboard_counts_and_ranks_the_one_list():
    src = _read('api/routers/review.py')
    part = src[src.index('async def _opportunities():'):src.index('def _in_window(')]
    assert 'ropp.entries' in part and 'opp.counts(entries)' in part
    dash = src[src.index('async def dashboard('):src.index('async def _settle(')]
    assert 'tasks["opportunities"] = {"count": opps["counts"]["total"]' in dash
    assert 'md.opportunity_items(entries, today, skip=worked, planning=_in_window)' in dash
    assert '_renewal_queue' not in src and '_upcoming_solicitations' not in src, 'a second count of the task'
    # The menu's count for the assessments task is its folded queues' sum, never a guess.
    nav = _read('app/app/Custom/WorkspaceNav.php')
    assert "in_array(null, $folded['assessments'], true)" in nav


def test_do_next_takes_the_planning_window_first_then_the_soonest():
    today = datetime.date(2026, 10, 21)
    rows = [_entry('renewal', 'R1', 1), _entry('renewal', 'R2', 7), _entry('upcoming', 'U1', 0.2),
            _entry('renewal', 'R0', -1), _entry('renewal', 'R9', 9)]
    items = md.opportunity_items(rows, today, skip={('renewal', 'R9')}, planning=opp.in_planning_window)
    assert [i['id'] for i in items] == ['R1', 'R2', 'U1'], 'an ended entry and a worked one are left out'
    assert all(i['task'] == 'opportunities' and i['kind'] == 'opportunity' for i in items)
    assert [i['id'] for i in md.do_next(items, [])] == ['R2', 'U1', 'R1']
    assert {i['id']: i['deadline_kind'] for i in items} == {'R1': 'ends', 'R2': 'ends', 'U1': 'due'}


# ── 5. every AI value the Workspace prints carries its mark ────────────────────

WORKSPACE_VIEWS = ('app/resources/views/review/opportunities.blade.php',
                   'app/resources/views/review/opportunity.blade.php',
                   'app/resources/views/review/assessments.blade.php')
# An AI value printed in a view: a brief or draft's words, a build-vs-buy rating, an
# AI-sourced question. Each needs `tier="ai"` on its own line or the two before it.
_AI_VALUE = re.compile(r"\{\{\s*\$(?:brief|draft)\['summary'\]|\{\{\s*\$c\['build_vs_buy'\]|\(\$q\['source'\] \?\? ''\) === 'ai'")


def _unmarked_ai(read=_read):
    bad = []
    for base, _dirs, files in os.walk(os.path.join(APP, 'resources', 'views')):
        for f in files:
            if not f.endswith('.blade.php'):
                continue
            rel = os.path.relpath(os.path.join(base, f), ROOT)
            lines = read(rel).split('\n')
            for k, line in enumerate(lines):
                if _AI_VALUE.search(line) and 'tier="ai"' not in '\n'.join(lines[max(0, k - 6):k + 1]):
                    bad.append(f'{rel}:{k + 1}')
    return bad


def test_every_ai_value_in_a_view_carries_the_ai_mark():
    assert not _unmarked_ai(), _unmarked_ai()
    dossier = _read(WORKSPACE_VIEWS[1])
    assert _AI_VALUE.search(dossier), 'non-vacuity'
    for v in WORKSPACE_VIEWS[:2]:
        assert "@include('procurement.partials.ai-coding-assessment'" in _read(v)
        assert "@include('sub.analysis-tag'" in _read(v)


def test_the_scan_catches_an_unmarked_brief():
    fake = {WORKSPACE_VIEWS[0]: "<p>x</p>\n<p>y</p>\n<p>z</p>\n<p>w</p>\n<p>v</p>\n<p>u</p>\n<p>{{ $draft['summary'] }}</p>"}
    assert _unmarked_ai(lambda r: fake.get(r) or _read(r)) == [f'{WORKSPACE_VIEWS[0]}:7']
