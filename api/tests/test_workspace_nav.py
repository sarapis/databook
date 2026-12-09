"""Guards for the logged-in workspace's shared navigation.

Before this, /review and /admin/orgs had no way to reach each other: each page
carried its own ad-hoc back-links, and an unrouted Bootstrap "admin dashboard"
(`Admin::index`) linked route names that did not exist. One component now owns
the workspace shell: <x-db.workspace> (the navy band and the grouped sidebar,
owner 2026-10-02), its links and counts built by App\\Custom\\WorkspaceNav. It
replaced the tab partial (partials/workspace-nav), which stays deleted. Since
phase A of the Workspace redesign (2026-10-06) it is full width: an app bar and
a left menu, on its own layout (layouts/workspace), never the public header.
"""
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
VIEWS = os.path.join(ROOT, 'app', 'resources', 'views')
COMPONENT = os.path.join(VIEWS, 'components', 'db', 'workspace.blade.php')
ACCOUNT_MENU = os.path.join(os.path.dirname(COMPONENT), 'account-menu.blade.php')
NAV = os.path.join(ROOT, 'app', 'app', 'Custom', 'WorkspaceNav.php')
SITENAV = os.path.join(ROOT, 'app', 'app', 'Custom', 'SiteNav.php')
OLD_PARTIAL = os.path.join(VIEWS, 'partials', 'workspace-nav.blade.php')
NOT_WORKSPACE = {'data_health.blade.php', 'datatables.blade.php', 'ingestion_log.blade.php',
                 'vendor-hq-item.blade.php', 'signed-out.blade.php', 'signin-failed.blade.php',
                 '_referred.blade.php'}
ROUTES = os.path.join(ROOT, 'app', 'routes', 'web.php')


def _read(p):
    with io.open(p, encoding='utf-8') as fh:
        return fh.read()


def _workspace_views():
    # (the org register's views left the Workspace for the Ops site, maintenance/org-register, 2026-11-24)
    for sub in ('review', 'admin', 'workspace', 'my'):
        d = os.path.join(VIEWS, sub)
        for fn in sorted(os.listdir(d)):
            # Not workspace pages: admin/{data_health,datatables,ingestion_log} are
            # the PUBLIC /about/{data,tables,log}; admin/vendor-hq-item is a partial
            # of the Vendor HQ page; my/{signed-out,signin-failed} are reached signed out;
            # my/_referred is a partial of Tasks (/my/tasks?show=referred).
            if fn.endswith('.blade.php') and fn not in NOT_WORKSPACE:
                yield os.path.join(sub, fn), _read(os.path.join(d, fn))


def test_every_workspace_page_carries_the_shared_shell():
    views = list(_workspace_views())
    assert len(views) >= 13, f'scanned only {len(views)} workspace views'
    missing = [name for name, src in views
               if not re.search(r"<x-db\.workspace[ >]", src) or '</x-db.workspace>' not in src]
    assert not missing, f'workspace pages without the shared shell: {missing}'


def test_the_tab_partial_stays_deleted():
    assert not os.path.exists(OLD_PARTIAL)
    hits = [name for name, src in _workspace_views() if 'partials.workspace-nav' in src]
    assert not hits, f'still including the deleted tab partial: {hits}'


def test_the_nav_links_only_routes_that_exist():
    """⚠ The deleted dashboard linked `admin.dataTables` and friends, which were
    never defined — it would have 500ed had anything routed to it."""
    src = _read(NAV) + _read(SITENAV) + _read(COMPONENT) + _read(ACCOUNT_MENU)
    named = set(re.findall(r"->name\('([^']+)'\)", _read(ROUTES)))
    # route('x' ...) links a named route; request()->route('queue') reads the URL
    used = set(re.findall(r"(?<!->)\broute\('([^']+)'", src))
    assert used, 'the nav links nothing'
    assert used <= named, f'the nav links undefined routes: {sorted(used - named)}'
    for expected in ('review', 'review.queue', 'maintenance.org-register', 'admin.people',
                     'admin.access', 'admin.vendor-hq', 'identity.account', 'my.contributions', 'my.ai-tools',
                     'my.project', 'my.tasks', 'my.dashboard'):
        assert expected in used, f'the workspace nav no longer reaches {expected}'
    # Manage site left the left menu (owner, 2026-11-04): a manager reaches it from the
    # project's Your work page and the site's own Tools
    for view in ('workspace/project.blade.php', 'project-site/_frame.blade.php'):
        assert "route('my.project.site.home'" in _read(os.path.join(VIEWS, view)), view


def test_each_page_marks_a_section_the_nav_knows():
    known = set(re.findall(r"self::link\('([\w-]+)'", _read(NAV)))
    assert {'review', 'orgs', 'people', 'dashboard', 'chat'} <= known, known
    # the one left menu's own keys (SiteNav::menu), About's Glossary among them, and the
    # account menu's pages (Contributions, Your AI tool), which mark the account menu
    sitenav = _read(SITENAV)
    known |= set(re.findall(r"self::link\('([\w-]+)'", sitenav))
    assert "=== 'Glossary' ? 'glossary'" in sitenav
    known.add('glossary')
    known |= set(re.findall(r"\$active === '([\w-]+)'", _read(ACCOUNT_MENU)))
    # ...and the Workspace row's own (owner, 2026-11-09: Where I Live has its own place, `place`)
    row = _read(os.path.join(os.path.dirname(ACCOUNT_MENU), 'workspace-row.blade.php'))
    known |= set(re.findall(r"\['([\w-]+)', '[A-Z]", row))
    assert 'place' in known, 'the row lists Where I Live'
    assert {'ai-tools', 'contributions'} <= known, known
    # Account is the app bar's account menu, not a menu link (the approved mock); one
    # component, shared with the public header (owner, 2026-10-07)
    assert "$active === 'account'" in _read(ACCOUNT_MENU)
    # The Workspace draws the site's one app bar (<x-db.appbar>, owner 2026-10-23), which
    # hands the section on to its tools and the account menu.
    assert '<x-db.appbar :me="$wsMe" :account-active="$wsActive" :workspace="true" :menu="$wsMenu" />' in _read(COMPONENT)
    assert '<x-db.account-menu :me="$me" :active="$accountActive" :bar="$abBar" />' in _read(
        os.path.join(os.path.dirname(COMPONENT), 'appbar.blade.php'))
    known.add('account')
    # The welcome step is a signup step, before the workspace: it marks itself so the row is skipped
    # (components/db/workspace.blade.php), not a tab (design review 2026-12-03, m17).
    known.add('welcome')
    for name, src in _workspace_views():
        if name.startswith('workspace'):
            continue                        # shared pages: the CALLER names it
        m = re.search(r'<x-db\.workspace section="([\w-]+)"', src)
        assert m and m.group(1) in known, f'{name} marks no known section'
    ctrls = os.path.join(ROOT, 'app', 'app', 'Http', 'Controllers')
    for ctrl in ('Review.php', 'OrgAdmin.php'):
        src = _read(os.path.join(ctrls, ctrl))
        for m in re.finditer(r"view\('workspace\.unavailable', \[(.*?)\n\s*\]", src, re.S):
            sec = re.search(r"'section'\s*=>\s*'(\w+)'", m.group(1))
            assert sec and sec.group(1) in known, \
                f'{ctrl} renders the shared error page without a known section'


def test_a_review_failure_does_not_claim_the_org_register_is_broken():
    """⚠ /review borrowed the org register's error page, so a review-queue
    failure said "The register could not be read" and linked back to it."""
    src = _read(os.path.join(ROOT, 'app', 'app', 'Http', 'Controllers', 'Review.php'))
    fn = src[src.index('private function unavailable'):]
    fn = fn[:fn.index('}')]
    assert "'section'   => 'review'" in fn
    assert 'register' not in fn.lower(), 'the review error page talks about the register'


def test_the_unrouted_admin_dashboard_stays_deleted():
    assert not os.path.exists(os.path.join(VIEWS, 'admin', 'index.blade.php'))
    ctrl = _read(os.path.join(ROOT, 'app', 'app', 'Http', 'Controllers', 'Admin.php'))
    assert "view('admin.index'" not in ctrl


def test_every_workspace_page_is_on_the_full_width_layout():
    """Phase A (owner, 2026-10-06): the Workspace has its own app bar and menu.
    A page left on the public layout renders the public header ABOVE the app
    bar: two headers, and the menu inside a centred column."""
    stray = [name for name, src in _workspace_views()
             if not src.startswith("@extends('layouts.workspace')") or 'sub.menubar' in src]
    assert not stray, f'workspace pages not on layouts/workspace: {stray}'
    layout = _read(os.path.join(VIEWS, 'layouts', 'workspace.blade.php'))
    assert "@include('sub.head')" in layout, 'the one shared <head>'
    assert 'sub.menubar' not in layout and 'db-footer' not in layout
    public = _read(os.path.join(VIEWS, 'layout.blade.php'))
    assert "@include('sub.head')" in public, 'the public layout shares the same <head>'


def _nav_func(name):
    src = _read(NAV)
    start = re.search(rf'(private|public) static function {name}\(', src).start()
    end = src.index('\n    }\n', start)
    return src[start:end]


def test_every_project_site_is_listed_even_without_tasks():
    """Owner, 2026-10-19: "All project sites should appear in the Workspace list even
    if they don't have tasks." Before, a project needed a task open to the person:
    civil-service-reform (a site with no project in the data file) was in nobody's list,
    and a volunteer saw only Digital Services of prod's three sites. Run against the
    real code 10-19: a volunteer now lists all three, two of them site-only."""
    projects = _nav_func('projects')
    assert 'if (!$rows && !$hasSite)' in projects, 'a project with no open task is dropped even when it has a site'
    assert "$defs[$slug] = [$site['name'], 'window', $site['tagline'], []];" in projects, \
        'a site with no project in the data file is never listed'
    assert "'site_only' => !$rows" in projects
    assert 'self::projects($tasks, self::projectSites($me, $quiet),' in _read(NAV)


def test_the_site_list_is_the_public_one_plus_the_persons_own_private_sites():
    sites = _nav_func('projectSites')
    # The shared cache holds only the PUBLIC list (GET /project-sites never names a
    # private site); a private site is read as the person, from their scoped grant.
    assert "DatabookAPI::reqOCE('/project-sites', 2)" in sites
    assert "Cache::put('workspace-nav:sites', $public" in sites
    assert 'WorkspaceProjects::scopeProject(' in sites and 'DatabookAPI::siteReq(' in sites
    assert "Cache::put('workspace-nav:sites', $out" not in sites, 'a member\'s private sites must never enter the shared cache'


def test_a_site_only_project_page_offers_no_task_filter():
    view = _read(os.path.join(VIEWS, 'workspace', 'project.blade.php'))
    assert "@if (!empty($project['site_only']))" in view
    i = view.index("@if (!empty($project['site_only']))")
    assert view.index('Filter work queues by status') > i, 'the task filter must sit in the @else branch'


def test_the_top_level_menu_is_city_government_projects_maps_about():
    """Owner, 2026-11-13: "Data" named the format, not what it holds; Map is Maps; this order."""
    import re
    src = open(os.path.join(ROOT, 'app', 'app', 'Custom', 'SiteNav.php'), encoding='utf-8').read()
    body = src[src.index('public static function menu('):]
    body = body[:body.index("$key = $active !== null")]
    top = re.findall(r"\$items\[\] = self::link\('(\w+)', ([^,]+),", body)
    assert [k for k, _ in top] == ['data', 'projects', 'map', 'about'], top
    labels = dict(top)
    assert labels['data'] == 'self::DATA_LABEL' and "DATA_LABEL = 'City Government'" in src
    assert labels['map'] == "'Maps'" and labels['projects'] == "'Projects'" and labels['about'] == "'About'"
    # the trail above a page's title says the same name, never the old one
    trail = src[src.index('public static function dataTrail'):]
    trail = trail[:trail.index('\n    }\n')]
    assert 'self::DATA_LABEL' in trail and "'Data'" not in trail


def test_the_menus_top_level_pages_lead_the_same_way():
    """Owner, 2026-11-13: "standardize" the pages the menu's top level opens. Projects, Map and About
    lead with the one page header; the home page keeps its hero (owner) and, like About, heads each
    band with the one section head, never a hand-styled h2."""
    views = os.path.join(ROOT, 'app', 'resources', 'views')
    read = lambda *p: open(os.path.join(views, *p), encoding='utf-8').read()
    for page in (('sites.blade.php',), ('map.blade.php',), ('about', 'project.blade.php')):
        src = read(*page)
        # a map's head is its map shell's card (docs/MAPS-DESIGN.md, owner 2026-11-18): the map is the page
        assert '<x-db.page-head' in src or '<x-db.map-shell' in src, page
        assert '<h1' not in src, f'{page}: a second, hand-made title'
    home = read('root.blade.php')
    assert home.count('<x-db.section-head') >= 4 and 'briefing-header' not in home
    assert '<x-db.section-head' in read('about', 'project.blade.php')


def test_the_left_menu_is_retired_at_laptop_width():
    """Owner, 2026-11-13: "we should deprecate the left side menu". The top menu needs no opt-in
    (SiteShell::topMenu reads no cookie), the Workspace draws it for any signed-in person, and the
    bar keeps a search at every laptop width (the icon where the header's box is hidden)."""
    shell = open(os.path.join(ROOT, 'app', 'app', 'Custom', 'SiteShell.php'), encoding='utf-8').read()
    body = shell[shell.index('public static function topMenu('):]
    body = body[:body.index('\n    }\n')]
    assert 'NAV_COOKIE' not in body and 'cookie(' not in body, 'the top menu is no longer opt-in'
    ws = open(os.path.join(ROOT, 'app', 'resources', 'views', 'components', 'db', 'workspace.blade.php'), encoding='utf-8').read()
    assert 'SiteShell::topMenu($wsMe, null, true)' in ws
    css = open(os.path.join(ROOT, 'app', 'public', 'css', 'databook-components.css'), encoding='utf-8').read()
    assert '.db-appbar.is-topnav .db-appbar-phone-search { display: inline-flex;' in css


def test_a_profile_pages_header_takes_the_shell_columns_width_like_its_body():
    """Owner, 2026-11-19 ("the margins aren't correct" on buildings): in the signed-in shell a profile header's
    container (.db-profile-header > .inner_container > .container) is one level deeper than the old rule reached,
    so it kept the public 1,320px centring and sat 225px in from the cards under it (building, owner, district)."""
    css = open(os.path.join(ROOT, 'app', 'public', 'css', 'databook-components.css')).read()
    assert '.db-site-content .inner_container { max-width: none; }' in css
    assert '.db-site-content .inner_container > .container { max-width: none; padding-left: 0; padding-right: 0; }' in css
    assert '.db-site-content .container > .row > [class*="col"].p-0 {' in css, \
        "a p-0 column in a row whose container has no padding started 12px left of the column (district pages)"


def test_only_the_menu_rows_use_the_subnav_class_a_page_hides_below_992px():
    # `.db-subnav` is the site's menu rows; below 992px every one but the workspace row is display:none
    # (databook-components.css). /my/tasks used it for its own filters, so a phone saw no filters (2026-12-03).
    # A page's own tabs are <x-db.tabs>.
    css = _read(os.path.join(ROOT, 'app', 'public', 'css', 'databook-components.css'))
    assert '.db-subnav:not(.db-wsrow) { display: none; }' in css, 'the rule this guards against moved: re-check'
    owners = {os.path.join('components', 'db', 'top-menu.blade.php'), os.path.join('components', 'db', 'workspace-row.blade.php'),
              os.path.join('partials', 'top-menu-row.blade.php')}
    bad = []
    for d, _, files in os.walk(VIEWS):
        for f in files:
            rel = os.path.relpath(os.path.join(d, f), VIEWS)
            if f.endswith('.blade.php') and rel not in owners and re.search(r'class="[^"]*\bdb-subnav\b', _read(os.path.join(d, f))):
                bad.append(rel)
    assert not bad, f'a page uses the menu-row class, hidden on phones; use <x-db.tabs>: {bad}'
