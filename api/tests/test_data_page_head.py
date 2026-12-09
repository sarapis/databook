"""Every page the left menu's Data section links to opens with ONE header pattern
(owner, 2026-10-30: "Every page in the Data section linked from the left side should follow a
pattern for its header (title, description) and breadcrumbs. It shouldn't take too much
height"): <x-db.page-head>, the trail (Data › section), the title, one short description.

Measured before (2026-10-30, signed out, header block only): 45-270px at 1440 wide and
45-390px at 390, in four different patterns; navy heroes were the tallest.
"""
import os
import re

ROOT = os.path.join(os.path.dirname(__file__), '..', '..')
VIEWS = os.path.join(ROOT, 'app', 'resources', 'views')

# The view behind each Data page (SiteNav::dataSections + sections(); Digital Services is its
# project site's, not Data's). A page added to the menu adds its view here.
DATA_PAGE_VIEWS = (
    'news', 'noticessection',
    'orgsOverview', 'orgsAgencies', 'orgsChart', 'orgsAll',
    'people',
    'titles_overview', 'jobs', 'titles', 'jobs_exams',
    'capital', 'projects', 'prjTypesA', 'categoriesA', 'budgetLinesA', 'prjCommitmentsA',
    'schools', 'districts',
    'finances/index', 'finances/budget', 'finances/revenue', 'finances/payroll',
    'procurement/index', 'procurement/solicitations', 'procurement/contracts',
    'procurement/vendors', 'procurement/transactions', 'procurement/agencies',
)


def _code(view):
    with open(os.path.join(VIEWS, view + '.blade.php'), encoding='utf-8') as fh:
        src = fh.read()
    return re.sub(r'\{\{--.*?--\}\}', '', src, flags=re.S)


def test_every_data_page_opens_with_the_one_page_head():
    for view in DATA_PAGE_VIEWS:
        src = _code(view)
        assert len(re.findall(r'<x-db\.page-head\b', src)) == 1, (
            '%s has no <x-db.page-head> (or two): every Data page uses the one header' % view)
        assert not re.search(r'<x-db\.hero\b|class="db-hero"', src), (
            '%s still draws a navy hero: the Data pages use the compact page head' % view)
        assert not re.search(r'<h1[\s>]', src), (
            '%s writes its own <h1>: the page head is the page\'s one title' % view)


def test_the_page_head_owns_the_trail_and_the_chrome_draws_no_second_one():
    comp = _code('components/db/page-head')
    assert 'SiteNav::dataTrail()' in comp
    assert 'ProjectReturn::project()' in comp, (
        'opened from a project site, the chrome\'s trail leads back: the head must not draw a second')
    # ⚠ A CSS rule, not a flag the component sets: a view's `menubar` section (the classic
    # header's trail) renders BEFORE its content, so a flag set by the head came too late
    # and both trails showed (measured on /procurement/vendors, 2026-10-30).
    with open(os.path.join(ROOT, 'app', 'public', 'css', 'databook-components.css'), encoding='utf-8') as fh:
        css = fh.read()
    assert 'body:has(.db-page-head) nav[data-page-crumbs]:not(.is-project-trail) { display: none; }' in css


def test_the_page_head_is_compact():
    with open(os.path.join(ROOT, 'app', 'public', 'css', 'databook-components.css'), encoding='utf-8') as fh:
        css = fh.read()
    rule = re.search(r'\.db-page-head h1\.db-page-head-title \{([^}]*)\}', css)
    assert rule and 'var(--db-text-xl)' in rule.group(1), 'the title is 24px on a desktop'
    # No measure cap since 2026-11-17 (owner: text stopped part way across the page); see
    # test_layout_measure.py.
    assert re.search(r'\.db-page-head p\.db-page-head-desc \{[^}]*max-width: none', css)


def test_no_data_page_paints_with_a_colour_off_the_palette():
    """Colours come from the tokens (var(--db-*)) or, in a chart, js/db-charts.js's DBChart
    (owner, 2026-10-30: "using the design system as much as practically possible"). Measured
    before: 52 hex literals across these views, mostly hand-picked chart and badge colours."""
    hexre = re.compile(r'(?<![&\w])#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b(?![\w-])')
    found = []
    for view in DATA_PAGE_VIEWS:
        src = re.sub(r'//[^\n]*', '', _code(view))       # a JS comment may cite an issue (#321)
        src = re.sub(r'<!--.*?-->', '', src, flags=re.S)
        # DBChart's own fallback when the script is missing is allowed: it IS the palette's navy.
        src = src.replace("['#162e51']", '')
        found += ['%s: %s' % (view, m.group(0)) for m in hexre.finditer(src)]
    assert not found, 'colours off the design system: %s' % ', '.join(found)


def test_data_pages_use_the_design_systems_buttons():
    bs = re.compile(r'class="[^"]*(?<![-\w])btn (?:btn-(?:sm|lg|primary|secondary|outline-\w+))')
    found = [view for view in DATA_PAGE_VIEWS if bs.search(_code(view))]
    assert not found, 'raw Bootstrap buttons (use db-btn / <x-db.button>): %s' % ', '.join(found)


def test_with_the_top_menu_the_head_keeps_no_room_for_the_trail_it_hides():
    # Owner, 2026-12-08: "less space between News page title and the submenu". With the top menu (≥992px)
    # the trail is hidden, so the head's top padding (and the actions' drop to a title below a trail) go too.
    css = open(os.path.join(ROOT, 'app', 'public', 'css', 'databook-components.css')).read()
    block = re.search(r'@media \(min-width: 992px\) \{\s*body:has\(\.db-topnav\) \.db-page-head \{ padding-top: 0; \}'
                      r'\s*body:has\(\.db-topnav\) \.db-page-head-actions \{ padding-top: 0; \}\s*\}', css)
    assert block, 'the top-menu page head has no top padding'
    # the classic header (signed out) and a phone keep theirs: the base rule is unchanged
    assert '.db-page-head { display: flex; align-items: flex-start; gap: var(--db-space-2); padding: var(--db-space-2) 0 var(--db-space-15); }' in css
