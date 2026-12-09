"""A configured org section with no menu entry is hidden: it 404s, never 500s.

`indicators` (OneNYC) has a config in OrgsDatasets but has been commented out of
the menu list since the first commit; the route still matched, and the breadcrumb
lookup `$ds->list[$section]` raised "Undefined array key" — a 500 on every
/o/{id}/indicators hit on prod, all day on 2026-09-29.
"""
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
CTRL = io.open(os.path.join(ROOT, 'app', 'app', 'Http', 'Controllers', 'Organizations.php'), encoding='utf-8').read()


def test_a_section_missing_from_the_menu_list_is_a_404():
    body = CTRL[CTRL.index('public function orgSection('):]
    body = body[:body.index('public function', 30)]
    guard = body.index('if ($details && !isset($ds->list[$section]))')
    assert 'return abort(404);' in body[guard:guard + 120]
    assert guard < body.index("$ds->list[$section])"), 'the 404 must come before the breadcrumb lookup'
