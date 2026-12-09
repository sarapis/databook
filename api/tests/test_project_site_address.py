"""ONE owner of a project site's address: every project, Databook Ops included, lives at
/sites/<slug> (Ops ran About, at /about, from 2026-10-29 until the owner separated them on
10-30: docs/ONE-MENU-PLAN.md §4). The app's owner is App\\Custom\\ProjectSites::url, the
api's projectsites.site_root: one place to change if a site ever moves again, as Ops did twice.
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'api', 'modules'))

import projectsites as ps  # noqa: E402


def _read(*p):
    with open(os.path.join(ROOT, *p), encoding='utf-8') as f:
        return f.read()


def _files(top, exts):
    for d, _, names in os.walk(os.path.join(ROOT, top)):
        for n in names:
            if n.endswith(exts):
                yield os.path.relpath(os.path.join(d, n), ROOT)


# A PHP string that starts a site path and is concatenated, NOT handed straight to url():
# '/sites/' . $slug.
APP_HAND_BUILT = re.compile(r"(?<!url\()['\"]/sites/['\"]\s*\.")
# A Python string building a site path for a variable project: f"/sites/{p}", "/sites/" + p.
API_HAND_BUILT = re.compile(r"""f["']/sites/\{|["']/sites/["']\s*\+|\{base\}/sites/\{""")


def test_the_app_builds_no_site_path_by_hand():
    bad = []
    for f in [*_files('app/app', ('.php',)), *_files('app/resources/views', ('.blade.php',))]:
        if f.endswith('Custom/ProjectSites.php'):
            continue
        for i, line in enumerate(_read(f).split('\n'), 1):
            if APP_HAND_BUILT.search(line):
                bad.append(f'{f}:{i}')
    assert not bad, f'a site path built by hand (use App\\Custom\\ProjectSites::url or url()): {bad}'


def test_the_api_builds_no_site_path_by_hand():
    bad = []
    for f in [*_files('api/modules', ('.py',)), *_files('api/routers', ('.py',)), *_files('agent', ('.py',))]:
        if f.endswith(('modules/projectsites.py', 'agent/scope.py')):
            continue
        for i, line in enumerate(_read(f).split('\n'), 1):
            # the connector keeps /sites/<slug>/mcp for every project, Ops included
            if API_HAND_BUILT.search(line) and '/mcp' not in line and 'well-known' not in line:
                bad.append(f'{f}:{i}')
    assert not bad, f'a site path built by hand (use projectsites.site_root): {bad}'


def test_the_guards_find_what_they_forbid():
    assert APP_HAND_BUILT.search("$x = '/sites/' . $slug;")
    assert not APP_HAND_BUILT.search("url('/sites/' . $project . '/about')")
    assert API_HAND_BUILT.search('href = f"/sites/{project}/questions"')
    assert API_HAND_BUILT.search('f"{base}/sites/{project}"')


def test_every_project_ops_included_is_under_sites():
    assert ps.site_root('ops') == '/sites/ops'
    assert ps.site_root('digital-services') == '/sites/digital-services'
    assert ps.rewrite_links('<a href="/questions/#q2">', 'ops') == '<a href="/sites/ops/questions#q2">'
    assert ps.rewrite_links('<a href="/">', 'civil-service-reform') == '<a href="/sites/civil-service-reform">'
    # the agent container's copy of the rule says the same
    assert 'return f"/sites/{slug}"' in _read('agent', 'scope.py')
    php = _read('app', 'app', 'Custom', 'ProjectSites.php')
    assert "public const OPS = '" + ps.OPS + "';" in php and "return '/sites/' . $slug" in php
    # no generated path is rewritten any more: Ops' /about/… addresses of 10-29/30 are 301s instead
    assert 'formatPathUsing' not in _read('app', 'app', 'Providers', 'AppServiceProvider.php')
    web = _read('app', 'routes', 'web.php')
    assert "Route::get('/sites/ops', [\\App\\Http\\Controllers\\PublicEvals::class, 'home'])->name('maintenance.home');" in web
    # the catch-all 301 for Ops' old /about/… pages comes after every one of About's own
    catch = web.index("Route::get('/about/{rest}'")
    for page in ('', '/data', '/privacy', '/terms', '/methods', '/tables', '/log'):
        assert web.index(f"Route::get('/about{page}'") < catch, page


def _manifest(project, slugs):
    return {'project': {'id': project}, 'audiences': {v: {} for v in ps.VISIBILITIES},
            'docs': [{'slug': s} for s in slugs]}


def test_any_project_may_name_a_document_like_an_about_page():
    for project in ('ops', 'digital-services'):
        errors = ps.validate(project, _manifest(project, ['methods']), {'methods': 'x'}, {})
        assert not any('methods' in e for e in errors), errors


def test_setting_a_sites_home_keeps_the_config_order_and_is_a_dry_run_by_default():
    src = _read('api', 'set_site_home.py')
    assert 'ap.add_argument("--apply", action="store_true"' in src and 'if not apply:' in src
    assert src.index('if not apply:') < src.index('UPDATE project_site_content')
    # the pure part, without the module's imports (asyncpg, modules)
    ns = {}
    exec(src[src.index('def with_home'):src.index('async def run')], ns)
    config, old = ns['with_home']({'project': {'id': 'ops', 'name': 'Databook Ops', 'home': 'about', 'tools': 'open'}}, 'maintenance.home')
    assert old == 'about'
    assert list(config['project']) == ['id', 'name', 'home', 'tools'] and config['project']['home'] == 'maintenance.home'


def test_the_rename_moves_every_project_table_in_one_transaction_and_is_a_dry_run_by_default():
    src = _read('api', 'rename_site_project.py')
    assert 'async with conn.transaction():' in src
    assert 'ap.add_argument("--apply", action="store_true"' in src and 'if not apply:' in src
    # the parent's new row first, the children moved, then the old row: no ON UPDATE CASCADE
    assert src.index('INSERT INTO {PARENT}') < src.index('UPDATE {t} SET project') < src.index('DELETE FROM {PARENT}')
    # every table the api creates with a `project` column is in its lists
    created = set()
    for f in [*_files('api/modules', ('.py',)), *_files('api/routers', ('.py',))]:
        for m in re.finditer(r'CREATE TABLE IF NOT EXISTS (\w+) \((.*?)\n\)', _read(f), re.S):
            if re.search(r'^\s*project\s+text', m.group(2), re.M):
                created.add(m.group(1))
    assert created, 'the scan found no tables'
    listed = set(re.findall(r'"(\w+)"', src[src.index('CHILDREN = ('):src.index('async def exists')]))
    assert created - {'project_site_content'} <= listed, sorted(created - listed)
    mig = _read('app', 'database', 'migrations', '2026_10_29_000000_rename_ops_project.php')
    assert "private const OLD = 'databook-maintenance';" in mig and "private const NEW = 'ops';" in mig
