"""A share's numerator and denominator come from the same UNFOLDED set (audit
2026-10-20, H12).

The Data band printed "55% carries no identified kind": the view summed the
abstention rows out of the pie's `values` AFTER `_slices` had folded everything past
fifth into "N others", and "Not yet tagged" was in that fold. The true share was 57%.
`ProcurementController::_slices` now counts `grey_value` / `grey_share` over the
unfolded rows (behaviour: app/tests/Unit/SliceSharesTest.php), and this guard stops a
view from computing a share from a folded payload again, anywhere on the site.
"""
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
VIEWS = os.path.join(ROOT, 'app', 'resources', 'views')
CONTROLLER = 'app/app/Http/Controllers/ProcurementController.php'

# Arithmetic over a chart payload's drawn values: a sum of them, or a per-index read.
PATTERNS = [
    re.compile(r"array_sum\(\s*\$[^)]*\[['\"](?:values|items)['\"]\]"),
    re.compile(r"\[['\"]values['\"]\]\[\$\w+\]"),
    re.compile(r"\+=\s*\$\w+\[['\"](?:kind|agency|functions|route|status)['\"]\]\[['\"]values['\"]\]"),
]

# relpath -> (count, why it is not a share computed from a folded set).
ALLOWLIST = {
    'app/resources/views/procurement/partials/contracts-book.blade.php':
        (2, "labels one bar of the UNFOLDED expiring-by-year series with its own value (link and plain-text "
            "branches of one line); no share"),
}


def _read(rel):
    with io.open(os.path.join(ROOT, rel), encoding='utf-8') as fh:
        return fh.read()


def _scan():
    found = {}
    for base, _dirs, names in os.walk(VIEWS):
        for n in names:
            if not n.endswith('.php'):
                continue
            rel = os.path.relpath(os.path.join(base, n), ROOT)
            text = _read(rel)
            hits = [m.group(0) for p in PATTERNS for m in p.finditer(text)]
            if hits:
                found[rel] = hits
    return found


def test_no_view_computes_a_share_from_a_folded_chart_payload():
    found = _scan()
    bad = {r: h for r, h in found.items() if r not in ALLOWLIST or len(h) != ALLOWLIST[r][0]}
    assert not bad, ("a view does arithmetic on a chart payload's drawn values (folded to top 5 + "
                     "'N others'); serve the share from the helper over the unfolded rows "
                     f"(`_slices` grey_share): {bad}")
    stale = [r for r in ALLOWLIST if r not in found]
    assert not stale, f'allowlisted but gone, remove: {stale}'


def test_the_scan_catches_the_shape_that_shipped():
    shipped = ("$kindTot = array_sum($db['kind']['values'] ?? []);\n"
               "$kindUnk += $db['kind']['values'][$ki] ?? 0;")
    assert sum(1 for p in PATTERNS for _ in p.finditer(shipped)) >= 2


def test_the_helper_counts_the_abstention_before_the_fold():
    src = _read(CONTROLLER)
    body = src[src.index('private static function _slices('):]
    body = body[:body.index('\n    }\n') + 6]
    fold = body.index('array_slice($clean, 0, 5)')
    grey = body.index('$greyValue += $c[\'value\']')
    assert grey < fold, 'grey_value must be summed over the unfolded rows, before the top-5 fold'
    assert "'grey_share'  => $total > 0 ? 100 * $greyValue / $total" in body
    view = _read('app/resources/views/procurement/partials/data-book.blade.php')
    assert "$db['kind']['grey_value']" in view and "$db['kind']['total']" in view, 'the note reads the helper'
