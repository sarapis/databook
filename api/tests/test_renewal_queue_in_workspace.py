"""The Renewal Review Queue and Data health are Workspace pages (owner, 2026-10-07):
signed in only, off the public site. A public page may show the queue's figures but
links into it only through App\\Custom\\RenewalQueue, which gives no link to a visitor
who is not signed in; nothing public links Data health."""
import glob
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
APP = os.path.join(ROOT, 'app')
VIEWS = os.path.join(APP, 'resources', 'views')


def _read(*p):
    return open(os.path.join(*p), encoding='utf-8').read()


# Workspace pages may link the queue directly: whoever sees them is signed in.
WORKSPACE_VIEWS = {'my/contributions.blade.php',
                   # the chat page, which renders only for a signed-in person (signed out,
                   # Ask returns ask.signed-out)
                   'ask/show.blade.php',
                   # one piece of evidence: included only by a renewal's Workspace dossier
                   # (review/opportunity.blade.php, Opportunities step 6)
                   'procurement/partials/review-evidence-item.blade.php'}


def _views():
    for path in glob.glob(os.path.join(VIEWS, '**', '*.blade.php'), recursive=True):
        yield os.path.relpath(path, VIEWS), _read(path)


def test_both_pages_are_gated_and_their_old_addresses_move_with_their_filters():
    # Since Opportunities step 6 the queue is the Workspace's Opportunities task: its page
    # and the renewal entries' CSV are gated; every old address 301s there through
    # App\\Custom\\WorkspaceMoves (test_opportunities_workspace.py checks each one).
    routes = _read(APP, 'routes', 'web.php')
    for path, name in (("'/review/opportunities'", 'review.opportunities'),
                       ("'/review/opportunities/export'", 'review.opportunities.export')):
        i = routes.index('Route::get(' + path)
        stmt = routes[i:routes.index(';', i)]
        assert f"->name('{name}')->middleware('workspace:person')" in stmt.replace('\n    ', ''), stmt
        # declared before the queue routes, or the name arrives as a {queue}
        assert i < routes.index("Route::get('/review/{queue}'")
    for old, new in (("'/sites/digital-services/contracts/review'", "WorkspaceMoves::renewals(request()->query()), 301)"),
                     ("'/sites/digital-services/contracts/review/export'", "WorkspaceMoves::export(request()->query()), 301)"),
                     ("'/about/data'", "route('maintenance.data-health', request()->query(), 301)")):
        i = routes.index('Route::get(' + old + ', function')
        assert new in routes[i:i + 200], old
    assert 'research.digital-reform.review' not in routes
    # Data health's Workspace address 301s to the Ops site's members-only page (owner, 2026-11-04)
    i = routes.index("Route::get('/review/data-health'")
    assert "redirect()->route('maintenance.data-health', request()->query(), 301)" in routes[i:i + 200]
    assert i < routes.index("Route::get('/review/{queue}'")


def test_no_public_page_links_the_queue_except_through_the_helper():
    offenders = []
    for name, src in _views():
        if name in WORKSPACE_VIEWS or name.startswith(('components/', 'review/', 'admin/', 'my/')):
            continue
        if re.search(r"route\('review\.renewals", src) or '/review/renewals' in src:
            offenders.append(name)
    assert not offenders, f'public pages linking the Workspace queue around RenewalQueue::href: {offenders}'
    helper = _read(APP, 'app', 'Custom', 'RenewalQueue.php')
    assert "request()->attributes->get('me')" in helper and 'return null;' in helper
    # every public page that used to link it still offers it, through the helper
    for name in ('procurement/digital-reform-expiring.blade.php', 'procurement/digital-reform-licenses.blade.php',
                 'procurement/digital-reform-license-family.blade.php', 'procurement/partials/contracts-book.blade.php',
                 'org_digital_services.blade.php'):
        assert 'RenewalQueue::' in _read(VIEWS, name), name


def test_nothing_public_links_data_health():
    for name, src in _views():
        if name.startswith(('components/', 'review/', 'admin/', 'my/')):
            continue
        assert "route('about.data')" not in src and "route('review.data-health')" not in src, name
    # Data health is never public (owner, 2026-10-07: our own gaps are fixed, not published): a
    # members-only page of the Databook Ops site (owner, 2026-11-04), gated in the app on Ops
    # membership whatever the site lists, and in no menu every viewer gets
    nav = _read(APP, 'app', 'Custom', 'SiteNav.php')
    about = nav[nav.index('private static function aboutChildren('):]
    about = about[:about.index('\n    }\n')]
    assert 'data-health' not in about
    routes = _read(APP, 'routes', 'web.php')
    assert "->name('maintenance.data-health')->middleware('project-member:ops');" in routes


def test_the_mcp_cites_the_public_contracts_page_not_the_workspace_queue():
    mcp = _read(ROOT, 'api', 'mcp_server.py')
    assert '/contracts/review' not in mcp and mcp.count('{DS_SITE}/contracts#renewals') == 4
