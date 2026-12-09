"""A slice's capital money note compares the SLICE's own measures, never the city's.

⚠⚠ THE DEFECT (MCP audit 2026-12-02, #1583). The not-a-funnel note carries a
CITYWIDE measurement ("adopted funding is more than twice planned commitments and
committed is a third of spent"). Served under an agency or a district it read as
that slice's own (Parks: 1.6 times). #1583 fixed the MCP; this pins the ONE owner
for every surface: `/get/capital/stats/{scope}/{id}` serves
`capitalmoney.scoped_note(values)` for every scope but `program`, and the org
capital tab and the district capital panel print that served note, never typing
or computing a figure. The citywide pages (`/get/capital/overview`, the programme
row) keep the citywide sentence: it is about the city.
"""
import ast
import importlib.util
import os
import re

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
ROOT = os.path.dirname(API)
ROUTER = os.path.join(API, 'routers', 'capital.py')
VIEWS = os.path.join(ROOT, 'app', 'resources', 'views')


def _read(p):
    with open(p, encoding='utf-8') as fh:
        return fh.read()


def _money():
    # By path: conftest.py replaces the `modules` package with a MagicMock.
    spec = importlib.util.spec_from_file_location(
        '_capitalmoney_scoped_under_test', os.path.join(API, 'modules', 'capitalmoney.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert isinstance(mod.NOT_A_FUNNEL_NOTE, str), 'capitalmoney did not load for real'
    return mod


def _router_money_block(cm):
    """The router's own `_money_block` and `_MONEY_COLUMNS`, executed against the
    real capitalmoney (the router itself needs asyncpg and FastAPI to import)."""
    tree = ast.parse(_read(ROUTER))
    keep = [n for n in tree.body
            if (isinstance(n, ast.FunctionDef) and n.name == '_money_block')
            or (isinstance(n, ast.Assign)
                and any(getattr(t, 'id', None) == '_MONEY_COLUMNS' for t in n.targets))]
    assert len(keep) == 2, '_money_block or _MONEY_COLUMNS is gone from routers/capital.py'
    ns = {'capitalmoney': cm}
    exec(compile(ast.Module(body=keep, type_ignores=[]), ROUTER, 'exec'), ns)
    return ns['_money_block']


# Parks-shaped slice: adopted 1.6x planned, committed 25% of spent.
ROW = {'planned_usd': 1_000_000_000, 'planned_n': 900,
       'adopt_usd': 1_600_000_000, 'adopt_n': 1000,
       'allocate_usd': 800_000_000, 'allocate_n': 950,
       'committed_usd': 250_000_000, 'committed_n': 500,
       'spent_usd': 1_000_000_000, 'spent_n': 700,
       'checkbook_usd': 900_000_000, 'checkbook_n': 650}


def test_a_slice_payload_carries_its_own_comparison_never_the_citywide_one():
    cm = _money()
    note = _router_money_block(cm)(ROW, 'slice')['note']
    assert 'more than twice' not in note and 'Citywide,' not in note
    assert 'Here, adopted funding is 1.6 times planned commitments and committed is 25% of spent.' in note
    assert note == cm.scoped_note({k: float(v) for k, v in ROW.items() if k.endswith('_usd')}), (
        'the served note must be scoped_note\'s, the function the MCP uses: one owner')


def test_the_programme_row_keeps_the_citywide_sentence():
    cm = _money()
    block = _router_money_block(cm)
    assert block(ROW)['note'] == cm.NOT_A_FUNNEL_NOTE
    assert block(ROW, 'program')['note'] == cm.NOT_A_FUNNEL_NOTE
    assert cm.payload()['note'] == cm.NOT_A_FUNNEL_NOTE


def test_a_slice_too_thin_to_compare_drops_the_comparison_not_the_note():
    """scoped_note's own rule: a ratio it cannot support is left out — and the
    citywide sentence never stands in for it."""
    cm = _money()
    thin = {k: None for k in ROW}
    note = _router_money_block(cm)(thin, 'slice')['note']
    assert 'Here,' not in note and 'Citywide,' not in note and 'more than twice' not in note
    assert 'not stages of one pot' in note and 'Subtracting one from another' in note
    # One side only: the comparison that has both sides survives.
    half = dict(thin, committed_usd=250_000_000, spent_usd=1_000_000_000)
    note = _router_money_block(cm)(half, 'slice')['note']
    assert 'Here, committed is 25% of spent.' in note and 'adopted funding is' not in note


def test_the_stats_endpoint_serves_the_slice_note_for_every_scope_but_the_programme():
    src = _read(ROUTER)
    stats = re.search(r'async def capital_scope_stats\(.*?(?=\n@router)', src, re.S).group(0)
    assert '_money_block(row, "program" if scope_type == "program" else "slice")' in stats, (
        '/get/capital/stats must serve a slice its own note (capitalmoney.scoped_note)')
    overview = re.search(r'async def capital_overview\(.*?(?=\n@router)', src, re.S).group(0)
    assert '"slice"' not in overview, 'the citywide overview keeps the citywide sentence'


def test_the_org_tab_and_district_panel_print_the_served_panel_note():
    for view, var in (('orgprojectsection.blade.php', '$oCap'),
                      ('distprojectsection.blade.php', '$dCap')):
        src = _read(os.path.join(VIEWS, view))
        assert "{{ " + var + "['money']['panel_note'] }}" in src, (
            f'{view} must print the two-measure note the api serves for its tiles')
        assert "['money']['note']" not in src, (
            f'{view} shows two measures: the six-measure note describes figures it does not show')
        assert "@if (" + var + "Ok && !empty(" + var + "['money']['panel_note']))" in src, (
            f'{view}: no note without the figures it describes (no empty panel)')
        for typed in ('more than twice', 'third of spent', 'times planned', 'Citywide, adopted'):
            assert typed not in src, f'{view} types the comparison itself: print the payload'


def test_the_panel_note_names_only_the_two_measures_the_panels_show():
    cm = _money()
    block = _router_money_block(cm)
    note = block(ROW, 'slice')['panel_note']
    assert note == cm.PANEL_NOTE
    assert 'Planned commitments' in note and 'spent' in note
    for other in ('six', 'adopted', 'Adopted', 'allocated', 'committed is', 'Checkbook', 'shown beside'):
        assert other not in note, other
    # Only a slice carries it; the programme and a project keep their own notes alone.
    assert 'panel_note' not in block(ROW, 'program') and 'panel_note' not in cm.payload(scope='project')
