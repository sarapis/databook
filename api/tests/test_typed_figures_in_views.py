"""No view types a measured figure into its prose.

The 2026-10-20 audit found figures typed into page code that had drifted from the data
they described: the Story's "Dell $1.86B across 29,822 ids" ($1.875B / 29,871), "69
government bodies run QGIS, the highest count" (55, and fifth), the Products page's
"Only about 19% have Checkbook spend metadata", Call centers' "Safe Horizon 107
contracts, $441.3M" (118, $546.0M). "No figure is typed" was enforced only on project-site
documents (the figures gate, decision 50); nothing read Blade.

So every view under app/resources/views is scanned, prose only (tests/pageprose.py:
HTML text and the PHP/JS string literals a page echoes; comments are not prose), for a
money amount ($1.86B, $441.3M, $500,000), a percentage (19%), a thousands-grouped count
(29,822) or a counted noun ("69 government bodies", "107 contracts"). A figure a page
states must come from its payload; one the page does not need is removed.

The allowlist below is today's legitimate uses, each with its reason: constants
(statutory thresholds, a model's measured agreement rate stated with its sample),
design-system specimens, and two dated documents whose figures are cited with their
date and source. A new figure anywhere else fails; a new figure in a listed file fails
unless it is added here, in review, with a reason.
"""
import glob
import importlib.util
import io
import os
import re
from collections import Counter

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
VIEWS = os.path.join(ROOT, 'app', 'resources', 'views')

_spec = importlib.util.spec_from_file_location('pageprose', os.path.join(os.path.dirname(__file__), 'pageprose.py'))
pageprose = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pageprose)

_NOUNS = (r'(?:governments?|contracts?|agreements?|agencies|vendors?|ids|products?|families|orders?|masters?|'
          r'bodies|rows?|records?|entries|titles?|employees|people|schools|buildings|projects?|datasets?|'
          r'hosts?|organi[sz]ations|orgs|answers|reviews?|cases|seats|licen[cs]es|solicitations|notices|'
          r'payments|transactions|suppliers|names|spellings|matches|tools|adopters|cities|staff)')
FIGURE = re.compile(
    r'\$\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:bn|[KMB])\b|\s(?:million|billion)\b)?'      # $1.86B  $441.3M  $500,000
    r'|\b\d+(?:\.\d+)?\s?%|\b\d+(?:\.\d+)?\s?percent\b'                            # 19%  92 percent
    r'|\b\d{1,3}(?:,\d{3})+\b'                                                      # 29,822
    r'|(?<!Top )(?<!Law )(?<!Rule )(?<!in )(?<!FY)\b(?!(?:19|20)\d\d\b)\d{2,}\s+'    # 69 government bodies
    r'(?:of\s+(?:the\s+)?[\d,]+\s+)?(?:[a-z][a-z-]+\s+)?' + _NOUNS + r'\b', re.I)

# ---- Whole documents: figures cited with their date or source, beside it. Capped at
# today's count, so a new one is a choice made in review (raise the cap, say why).
DATED_DOCUMENTS = {
    # The procurement methods page (#866): a dated record of how each figure was measured,
    # every measurement stated with its date ("On 18 October 2026 …"). Serving them is its
    # own task; drifting here is drift of a dated statement, not a live claim.
    'procurement/data_sources.blade.php': 193,
    # The capital storyscroller: figures the endpoint cannot serve (Ten-Year Strategy totals,
    # the Comptroller's coverage figure, the cost survey), each beside the source it cites
    # (see the file's header). Everything the endpoint serves is read from it.
    'sub/capital-story.blade.php': 49,
    # Design-system specimens: sample rows and tiles that demonstrate a component.
    'styleguide.blade.php': 13,
    'styleguide-provenance.blade.php': 4,
    'components-demo.blade.php': 4,
}

# ---- Single figures that are constants, not measurements of the data.
CONSTANTS = {
    'about/project.blade.php': {
        '3,000',                     # "over 3,000 datasets" on NYC Open Data: About page boilerplate, a floor
    },
    'people.blade.php': {
        '300,000', '160 different organizations',   # intro boilerplate, stated as floors ("over")
    },
    'jobs.blade.php': {'$250K'},                     # the salary slider's own end label
    'procurement/partials/opportunity-rating-explainer.blade.php': {
        '$10M', '$1M', '$100K',      # the rating's fixed size bands, a rule (test_provenance_mark_panels pins them to SIZE_BANDS)
        '90%',                       # AUTO_FACTOR, the weight of an unreviewed signal (pinned by the same test)
    },
    'procurement/digital-reform-agreements.blade.php': {
        '$1,000',                    # the nominal-amount threshold the page states as its rule
    },
    'procurement/digital-reform-licenses.blade.php': {
        '$1.5M', '$500,000',         # PPB Rule 3-08's M/WBE limit and its 2020 predecessor (statute)
        '92%',                       # the licence detector's measured model agreement, with its sample size
        '6%',                        # amendment-join inflation stated as a method note
        '18 agencies',               # a worked threshold example ("2 products across 18 agencies")
    },
    'procurement/digital-reform-license-family.blade.php': {
        '64 of 435 product', '75%', '98%', '92%',   # classifier evaluation, stated as the method's measurement
    },
    'sub/digital-scope-note.blade.php': {
        '200 names', '85.2%', '2.9%', '95.8%', '97.5%', '100%',   # the scope rule's dated evaluation (method note)
    },
    'procurement/partials/web-estate-panel.blade.php': {
        '49 of the 243 hosts',       # method note on the scanner's reach (monthly inventory)
    },
    'procurement/vendor_profile.blade.php': {'10%'},              # "a 10%+ stake": Doing Business's own threshold
    'review/partials/evals-release.blade.php': {'90%'},           # the release bar (0 wrong, 90% right): policy
}


def _figures(path, src):
    for n, text in pageprose.file_prose(path, src):
        for m in FIGURE.finditer(text):
            fig = m.group(0).strip()
            if fig == '$0':
                continue    # a rule word on these pages ("never $0", "PASSPort lists $0"), not a measurement
            yield n, fig, text.strip()


def _scan():
    views = sorted(glob.glob(os.path.join(VIEWS, '**', '*.blade.php'), recursive=True))
    found = {}
    for p in views:
        rel = os.path.relpath(p, VIEWS)
        hits = list(_figures(p, io.open(p, encoding='utf-8').read()))
        if hits:
            found[rel] = hits
    return views, found


def test_no_view_types_a_measured_figure():
    views, found = _scan()
    assert len(views) > 100, f'only {len(views)} views scanned — the guard is not looking'
    offenders = []
    for rel, hits in found.items():
        if rel in DATED_DOCUMENTS:
            continue
        allowed = CONSTANTS.get(rel, set())
        for n, fig, text in hits:
            if fig not in allowed:
                offenders.append(f'{rel}:{n}: {fig!r} in {text[:110]!r}')
    assert not offenders, ('a figure typed into page prose drifts from the data; serve it from the payload, '
                           'or drop it (a constant goes in CONSTANTS with its reason):\n  ' + '\n  '.join(offenders))


def test_a_dated_document_gains_no_figure_unreviewed():
    _, found = _scan()
    grew = {rel: (len(found.get(rel, [])), cap) for rel, cap in DATED_DOCUMENTS.items()
            if len(found.get(rel, [])) > cap}
    assert not grew, f'figures added to a dated document (count, cap): {grew}'


def test_the_allowlist_holds_nothing_stale():
    """An entry nothing uses any more is a hole a future figure could walk through."""
    _, found = _scan()
    stale = []
    for rel, allowed in CONSTANTS.items():
        used = {fig for _, fig, _ in found.get(rel, [])}
        stale += [f'{rel}: {a!r}' for a in sorted(allowed - used)]
    stale += [rel for rel in DATED_DOCUMENTS if rel not in found]
    assert not stale, 'remove from the allowlist:\n  ' + '\n  '.join(stale)


def test_the_guard_catches_each_shape_the_audit_found():
    planted = ('<p>Dell $1.86B across 29,822 ids. 69 government bodies already run QGIS. '
               'Only about 19% have metadata. Safe Horizon holds 107 contracts worth $441.3M.</p>'
               "@php $x = 'Only ' . '22 of 186 master agreements show any payment'; @endphp")
    figs = Counter(f for _, f, _ in _figures('x.blade.php', planted))
    for want in ('$1.86B', '29,822', '69 government bodies', '19%', '107 contracts', '$441.3M',
                 '22 of 186 master agreements'):
        assert figs[want], (want, figs)


def test_the_guard_leaves_code_years_and_served_figures_alone():
    ok = ("<p>{{ number_format($n) }} contracts since 2018, in FY2026, Top 10 Vendors.</p>"
          "{{-- 29,822 in a comment --}}<style>.x{width:100%}</style>"
          "@php // $1.86B in a comment\n $k = $r['ceiling_2024']; @endphp")
    assert list(_figures('x.blade.php', ok)) == []
