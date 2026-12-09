"""Every reusable <x-db.*> component is shown in the living reference (owner, 2026-10-30:
"make sure the design system is up to date"): /styleguide, /styleguide/components or
/styleguide/provenance. A component added without a demo fails here until it has one, or is
named below as site chrome with its reason.
"""
import os
import re

VIEWS = os.path.join(os.path.dirname(__file__), '..', '..', 'app', 'resources', 'views')
REFERENCE = ('styleguide', 'components-demo', 'styleguide-provenance')

# Site chrome: drawn once by the layout on every page, so every page is its demo.
CHROME = {
    'account-menu': 'the account menu in the app bar',
    'appbar': 'the app bar on every signed-in page (and in <x-db.workspace>\'s demo)',
    'left-menu': 'the phone drawer (SiteNav::menu); retired as a laptop rail (owner, 2026-11-13)',
    'top-menu': 'the top menu in the app bar of every shell and Workspace page (SiteShell::topMenu)',
    'workspace-row': 'the Workspace row on every Workspace page (<x-db.workspace>)',
    'shell-script': 'the shell\'s inline script',
    'site-footer': 'the footer on every page',
    'site-shell': 'the signed-in layout itself (layout.blade.php)',
    'workspace-link': 'one link inside <x-db.workspace>, which /styleguide/components shows',
    'map-shell': 'a whole-page frame (it fills the viewport under the menu): /maps/capital-planning is its demo',
    'map-layer': "a layer group on the map frame's left card, only inside <x-db.map-shell>: every /maps page is its demo",
    'map-open': "a button ON a page's own small map, to the Maps section (signed in only): the building page is its demo",
    'data-provenance': 'the datasets accordion: needs a page\'s live dataset rows; every profile page shows it',
}


def _components():
    d = os.path.join(VIEWS, 'components', 'db')
    return sorted(f[:-len('.blade.php')] for f in os.listdir(d) if f.endswith('.blade.php'))


def test_every_component_is_in_the_living_reference_or_named_as_chrome():
    ref = ''
    for v in REFERENCE:
        with open(os.path.join(VIEWS, v + '.blade.php'), encoding='utf-8') as fh:
            ref += fh.read()
    comps = _components()
    assert len(comps) >= 30, 'the component directory moved: the check would be vacuous'
    missing = [c for c in comps if c not in CHROME and not re.search(r'<x-db\.%s\b' % re.escape(c), ref)]
    assert not missing, ('components with no demo in /styleguide(/components|/provenance): %s'
                         % ', '.join(missing))
    stale = [c for c in CHROME if c not in comps]
    assert not stale, 'named as chrome but gone: %s' % ', '.join(stale)
