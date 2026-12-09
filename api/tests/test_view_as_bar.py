"""View as (owner, 2026-11-13; App\\Identity\\ViewAs): the bar that says whose view this is,
with its one-click exit, is drawn on EVERY page. Every page renders through a layout, so
every <body> in a layout must include it first thing; a new layout without it would show
the viewed person's pages with no sign that they are not the admin's own.
Rendered behaviour: app/tests/Feature/ViewAsTest.php."""
import os
import re

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
VIEWS = os.path.join(ROOT, "app", "resources", "views")


def _bodies():
    for base, _dirs, files in os.walk(VIEWS):
        if os.sep + "emails" in base:
            continue                     # mail is not a page
        for f in files:
            if not f.endswith(".blade.php"):
                continue
            path = os.path.join(base, f)
            src = open(path, encoding="utf-8").read()
            # A real tag, not one named in a comment
            src = re.sub(r"\{\{--.*?--\}\}", "", src, flags=re.S)
            for m in re.finditer(r"<body(?:\s[^>]*)?>", src):
                yield os.path.relpath(path, VIEWS), src, m.end()


def test_every_page_body_draws_the_view_as_bar_first():
    found = list(_bodies())
    assert len(found) >= 3, f"found only {len(found)} <body> tags; the scan is broken"
    for rel, src, at in found:
        nxt = src[at:].lstrip().split("\n", 1)[0]
        # A lean page under a strict CSP (layouts/shared) passes leanPage: it sets the class itself.
        assert nxt.startswith(("@include('sub.view-as-bar')", "@include('sub.view-as-bar', ['leanPage' => true])")), \
            f"{rel}: a <body> without the view-as bar first"


def test_the_bar_names_the_person_and_ends_the_view_in_one_click():
    bar = open(os.path.join(VIEWS, "sub", "view-as-bar.blade.php"), encoding="utf-8").read()
    assert "@if (!empty($me['viewing_as']))" in bar
    assert "Viewing as <strong>{{ $me['name'] }}</strong>" in bar
    assert "route('view-as.stop')" in bar and "@csrf" in bar and "Stop viewing" in bar


def test_ending_a_view_is_outside_admin_and_writable_while_viewing():
    """The admin gate closes every /admin route during a view (`me` is the viewed person),
    so the exit must live elsewhere, and be the read-only block's one exception."""
    routes = open(os.path.join(ROOT, "app", "routes", "web.php"), encoding="utf-8").read()
    assert re.search(r"Route::post\('/view-as/stop', \[\\App\\Http\\Controllers\\ViewAs::class, 'stop'\]\)"
                     r"->name\('view-as\.stop'\)", routes)
    for verb in ("get", "post"):
        assert re.search(rf"Route::{verb}\('/admin/view-as', [^;]*->middleware\('workspace:admin'\);", routes)
    mw = open(os.path.join(ROOT, "app", "app", "Http", "Middleware", "ViewAsReadOnly.php"), encoding="utf-8").read()
    assert "WRITABLE = ['view-as.stop', 'identity.signout']" in mw
    kernel = open(os.path.join(ROOT, "app", "app", "Http", "Kernel.php"), encoding="utf-8").read()
    i, j = kernel.index("LoadIdentity::class"), kernel.index("ViewAsReadOnly::class")
    assert i < j, "the read-only block must run after LoadIdentity decides whether a view is on"
