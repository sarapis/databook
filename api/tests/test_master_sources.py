"""No page or endpoint reads a superseded source, and every batch figure says how old it is.

⚠⚠ THE DEFECT CLASS: NEW DATA, OLD READERS (audit 2026-10-20, M1/M4/M9/M3). Order tracing
(#832-#861) added `checkbook_master_spent` and the `master_paid_*` totals, yet the Master
agreements list kept reading `checkbook_contract_meta` and the one-off 09-30
`checkbook_masters` snapshot: "986 of 1,167, $7,431.8M" against Checkbook's 1,155 / $14.53B,
and the Dell ELA renewal's $372.5M as "not tracked here". The order totals were printed with
no date, and an agreement still in approval was counted as "registered" (and as ended).

Four rules, each scanning the whole of the code that serves or renders pages
(api/routers, api/modules, api/mcp_server.py, app/app, app/resources/views):

1. No SQL reads a superseded column (`modules/masterfigures.SUPERSEDED`): checkbook_masters'
   amount and spent columns, checkbook_contract_meta.spent_to_date.
2. Every endpoint whose code reads a batch table (`masterfigures.BATCH_TABLES`) returns
   `as_of`, except the commented KNOWN_GAPS below (which may only shrink).
3. Every controller method that reads such an endpoint renders views that print it
   (`App\\Custom\\MasterFigures`), declared in CONSUMERS; an undeclared reader fails.
4. A view that labels a master-agreement COUNT "registered" is fed by an endpoint that
   filters on PASSPort's status (`masterfigures.sql_registered`).
"""
import ast
import io
import os
import re

import pytest

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
API = os.path.join(ROOT, 'api')
VIEWS = os.path.join(ROOT, 'app', 'resources', 'views')


def _read(*parts):
    with io.open(os.path.join(ROOT, *parts), encoding='utf-8') as fh:
        return fh.read()


def _masterfigures():
    """The module's constants, read by AST (conftest replaces the `modules` package)."""
    tree = ast.parse(_read('api', 'modules', 'masterfigures.py'))
    out = {}
    for n in tree.body:
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name):
            try:
                out[n.targets[0].id] = ast.literal_eval(n.value)
            except ValueError:
                pass
    return out


MF = _masterfigures()


def _source_files():
    """Every file that serves or renders a page, as (relative path, text)."""
    roots = [('api', 'routers'), ('api', 'modules'), ('app', 'app'), ('app', 'resources', 'views')]
    for r in roots:
        base = os.path.join(ROOT, *r)
        for d, _dirs, files in os.walk(base):
            for f in files:
                if f.endswith(('.py', '.php')):
                    p = os.path.join(d, f)
                    yield os.path.relpath(p, ROOT), io.open(p, encoding='utf-8').read()
    yield 'api/mcp_server.py', _read('api', 'mcp_server.py')


# ---------------------------------------------------------------- 1. superseded columns

# (file, the exact text of the column reference) -> why it is allowed. Keep it short.
SUPERSEDED_ALLOWED = {
    # The registered amount of a Checkbook-only master Checkbook NO LONGER FINDS (3 of 964 on
    # 2026-10-18): the snapshot's figure, so the agreement is not dropped from the list.
    # Spent is never taken from the snapshot.
    ('api/routers/oce.py', 'ELSE m.current_amount'): 'fallback only where checkbook_master_spent.found is false',
    ('api/routers/licenses.py', 'ELSE m.current_amount'): 'the same fallback, on the Products page',
    ('api/routers/licenses.py', 'ELSE m.original_amount'): 'the same fallback, on the Products page',
}


def _statements(text, table):
    """(start offset, statement text, alias) for each FROM/JOIN of `table`: the statement
    runs from the nearest SELECT before it to 400 characters after."""
    for m in re.finditer(r'\b(?:FROM|JOIN)\s+' + table + r'\b(?:\s+(?:AS\s+)?(?!WHERE|ON|JOIN|LEFT|WHERE|GROUP|ORDER|LIMIT)([a-z_]\w*))?',
                         text, flags=re.I):
        start = text.rfind('SELECT', max(0, m.start() - 2500), m.start())
        if start < 0:
            start = text.rfind('select', max(0, m.start() - 2500), m.start())
        if start < 0:
            continue
        yield start, text[start:m.end() + 400], (m.group(1) or '')


def _superseded_reads():
    found = []
    for rel, text in _source_files():
        for table, cols in MF['SUPERSEDED'].items():
            if table not in text:
                continue
            for start, stmt, alias in _statements(text, table):
                quals = [re.escape(table)] + ([re.escape(alias)] if alias else [])
                for col in cols:
                    # unqualified, or qualified with this table or its alias; never cb_<col>
                    # (checkbook_master_spent's columns) or another alias's column.
                    rx = r'(?:(?<![\w.])|(?:' + '|'.join(quals) + r')\.)' + col + r'\b'
                    for c in re.finditer(rx, stmt):
                        lo = max(0, c.start() - 30)
                        snippet = stmt[lo:c.end()]
                        if any(f == rel and s in snippet for (f, s) in SUPERSEDED_ALLOWED):
                            continue
                        found.append((rel, table, col, snippet.strip()))
    return found


def test_no_page_or_endpoint_reads_a_superseded_master_source():
    """checkbook_masters' amount/spent columns were written once (2026-09-30) and never
    refreshed; checkbook_contract_meta holds few masters. checkbook_master_spent replaces both."""
    assert _superseded_reads() == []


def test_the_superseded_scan_sees_the_old_readers():
    """Positive control: the scan finds both readers this audit removed, in their old form."""
    old_meta = ("SELECT c.contract_id, k.spent_to_date FROM contracts c LEFT JOIN LATERAL ("
                "SELECT spent_to_date FROM checkbook_contract_meta WHERE normalized_contract_id = x LIMIT 1) k ON true")
    old_snap = ("SELECT m.contract_id, m.current_amount, m.spent_to_date FROM checkbook_masters m "
                "JOIN checkbook_master_enrichment ce ON ce.contract_id = m.contract_id")
    new_ok = ("SELECT m.contract_id, s.cb_current_amount, s.cb_spent_to_date FROM checkbook_masters m "
              "LEFT JOIN checkbook_master_spent s ON s.master_id = m.contract_id")
    hits = lambda text, table: [col for _s, stmt, alias in _statements(text, table)
                                for col in MF['SUPERSEDED'][table]
                                if re.search(r'(?:(?<![\w.])|(?:' + re.escape(table) + ('|' + alias if alias else '')
                                             + r')\.)' + col + r'\b', stmt)]
    assert hits(old_meta, 'checkbook_contract_meta') == ['spent_to_date']
    assert sorted(hits(old_snap, 'checkbook_masters')) == ['current_amount', 'spent_to_date']
    assert hits(new_ok, 'checkbook_masters') == []


# ---------------------------------------------------------------- 2. endpoints return as_of

# Endpoints whose code reads a batch table but returns no `as_of` today. ⚠ KNOWN GAPS, not
# legitimate uses; the list may only SHRINK (test_the_known_gaps_are_still_gaps). Emptied
# 2026-10-20: the five Products endpoints return `as_of` (licenses._master_as_of) and the
# contract CSV carries a `checkbook_as_of` column.
KNOWN_GAPS = set()

# Endpoints that reach a batch table only through the shared loader and serve NO figure from
# it, each with the reason. Checked: test_an_endpoint_without_a_batch_figure_serves_no_master_money.
NO_BATCH_FIGURE = {
    # Committed per function: a master's committed `value` is 0, its registered amount and its
    # orders' payments are not in the file.
    ('licenses.py', 'capabilities_export'): 'committed only, and a master commits $0',
}


def _router_prefix(tree):
    for n in tree.body:
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) and getattr(n.value.func, 'id', '') == 'APIRouter':
            for kw in n.value.keywords:
                if kw.arg == 'prefix':
                    return ast.literal_eval(kw.value)
    return ''


def _batch_endpoints():
    """{(file, function): (route path, sorted batch tables, returns as_of)} over api/routers."""
    batch = re.compile(r'\b(' + '|'.join(MF['BATCH_TABLES']) + r')\b')
    out = {}
    rdir = os.path.join(API, 'routers')
    for fn in sorted(os.listdir(rdir)):
        if not fn.endswith('.py'):
            continue
        tree = ast.parse(_read('api', 'routers', fn))
        prefix = _router_prefix(tree)
        funcs = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}

        def strings(node):
            return [n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)
                    and not (n.value.lstrip().startswith(('⚠', 'The ', 'One ', 'WHAT')) and len(n.value) > 200)]

        def closure(name):
            seen, todo = set(), [name]
            while todo:
                x = todo.pop()
                if x in seen or x not in funcs:
                    continue
                seen.add(x)
                todo += [c.func.id for c in ast.walk(funcs[x]) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)]
            return seen

        for name, node in funcs.items():
            route = [d for d in node.decorator_list if isinstance(d, ast.Call)
                     and isinstance(d.func, ast.Attribute) and getattr(d.func.value, 'id', '') == 'router']
            if not route:
                continue
            hits = {m.group(1) for f in closure(name) for s in strings(funcs[f]) for m in batch.finditer(s)}
            if hits:
                path = prefix + (ast.literal_eval(route[0].args[0]) if route[0].args else '')
                own = strings(node)
                # A CSV dates its rows in a column named `…_as_of`; JSON returns `as_of`.
                has = 'as_of' in own or ('text/csv' in own and any(x.endswith('_as_of') for x in own))
                out[(fn, name)] = (path, sorted(hits), has)
    return out


def test_every_endpoint_serving_a_batch_figure_returns_its_as_of():
    missing = sorted(k for k, (_p, _t, has) in _batch_endpoints().items()
                     if not has and k not in KNOWN_GAPS and k not in NO_BATCH_FIGURE)
    assert missing == [], f'these endpoints serve a batch figure with no `as_of`: {missing}'


def test_the_known_gaps_are_still_gaps():
    """A gap that was fixed must leave the list, so the list stays a true inventory."""
    eps = _batch_endpoints()
    stale = sorted(k for k in KNOWN_GAPS if k not in eps or eps[k][2])
    assert stale == [], f'remove these from KNOWN_GAPS: {stale}'


def test_an_endpoint_without_a_batch_figure_serves_no_master_money():
    """NO_BATCH_FIGURE stays true: such an endpoint returns no as-of, and its code names no
    registered amount, Checkbook figure or master-order payment."""
    eps = _batch_endpoints()
    for key in NO_BATCH_FIGURE:
        assert key in eps and not eps[key][2], f'{key} now dates its figures: move it out of NO_BATCH_FIGURE'
        src = _fn_source(key[0], key[1])
        for word in ('authorized_limit', '_lim(', 'paid', 'cb_', '_MASTER_ORDERS', 'amount'):
            assert word not in src, f'{key} serves {word!r}: it needs an as-of, not an exemption'


def test_the_four_master_endpoints_are_seen_by_the_scan():
    """Positive control: the scan reaches through helpers (_load_master_totals) to the tables."""
    paths = {p for p, _t, _h in _batch_endpoints().values()}
    for p in ('/oce/digital-reform/masters', '/oce/licenses/reconcile', '/oce/licenses/master-orders',
              '/oce/licenses/requirements-estimates'):
        assert p in paths, p


# ---------------------------------------------------------------- 3. pages print the as-of

# (controller file, method, endpoint) -> views (under resources/views) that print the as-of.
# A method that reads a batch endpoint and renders no batch figure says why, with ().
CONSUMERS = {
    # Home and the story: the Agreements band (agreements-book) and the story's Checkbook line.
    ('ProcurementController.php', '_overviewViewData', '/oce/digital-reform/masters'):
        ('procurement/partials/agreements-book.blade.php',
         'procurement/partials/digital-services-storyboard.blade.php'),
    ('ProcurementController.php', 'digitalReformMasterAgreements', '/oce/digital-reform/masters'):
        ('procurement/digital-reform-agreements.blade.php', 'procurement/partials/agreements-book.blade.php'),
    ('ProcurementController.php', 'digitalReformMasterAgreements', '/oce/licenses/requirements-estimates'):
        ('procurement/digital-reform-agreements.blade.php',),
    ('ProcurementController.php', 'digitalReformMasterAgreement', '/oce/licenses/master-orders'):
        ('procurement/digital-reform-master-agreement.blade.php',),
    ('ProcurementController.php', 'digitalReformMasterAgreement', '/oce/digital-reform/masters'):
        ('procurement/digital-reform-master-agreement.blade.php',),
    ('ProcurementController.php', 'digitalReformReconcile', '/oce/licenses/reconcile'):
        ('procurement/digital-reform-reconcile.blade.php',),
    # The org Digital tab renders the Agreements book, sliced.
    ('Organizations.php', 'orgDigitalServices', '/oce/digital-reform/masters'):
        ('procurement/partials/agreements-book.blade.php',),
    # The Products endpoints (2026-10-20, the KNOWN_GAPS emptied): "Paid" and the registered
    # amount include master agreements' orders and Checkbook's own figures.
    ('ProcurementController.php', '_overviewViewData', '/oce/licenses'):
        ('procurement/partials/products-book.blade.php',
         'procurement/partials/digital-services-storyboard.blade.php'),
    ('ProcurementController.php', '_overviewViewData', '/oce/licenses/data'):
        ('procurement/partials/data-book.blade.php',),
    ('ProcurementController.php', 'digitalReformData', '/oce/licenses/data'):
        ('procurement/partials/data-book.blade.php',),
    ('ProcurementController.php', 'digitalReformLicenses', '/oce/licenses'):
        ('procurement/digital-reform-licenses.blade.php', 'procurement/partials/products-book.blade.php'),
    ('ProcurementController.php', 'digitalReformLicenseCapability', '/oce/licenses/capability/'):
        ('procurement/digital-reform-license-capability.blade.php',),
    ('ProcurementController.php', 'digitalReformLicenseFamily', '/oce/licenses/family/'):
        ('procurement/digital-reform-license-family.blade.php',),
    ('ProcurementController.php', '_licensesBy', '/oce/licenses'):
        ('procurement/partials/licenses-by.blade.php',),
    ('Organizations.php', 'orgDigitalServices', '/oce/licenses'):
        ('procurement/partials/products-book.blade.php',),
    ('Organizations.php', 'orgDigitalServices', '/oce/licenses/data'):
        ('procurement/partials/data-book.blade.php',),
    # The Workspace's assessments task: open-source candidates and committed totals, no master figure.
    ('AssessmentsWorkspace.php', 'index', '/oce/licenses'): (),
}


def _consumer_calls():
    """{(controller, enclosing method, endpoint path)} for every reqOCE of a batch endpoint."""
    # A templated route (/family/{slug}) is called as a prefix: '/oce/licenses/family/' . $slug.
    eps = {re.sub(r'\{[^}]*\}$', '', p) for k, (p, _t, _h) in _batch_endpoints().items()
           if k not in KNOWN_GAPS and k not in NO_BATCH_FIGURE}
    out = set()
    cdir = os.path.join(ROOT, 'app', 'app', 'Http', 'Controllers')
    for d, _dirs, files in os.walk(cdir):
        for f in files:
            if not f.endswith('.php'):
                continue
            text = io.open(os.path.join(d, f), encoding='utf-8').read()
            for m in re.finditer(r"reqOCE\(\s*['\"](/oce/[a-z0-9/_-]+)", text):
                path = m.group(1)
                if path not in eps:
                    continue
                fns = list(re.finditer(r'function\s+(\w+)\s*\(', text[:m.start()]))
                out.add((f, fns[-1].group(1) if fns else '', path))
    return out


def test_every_page_reading_a_batch_endpoint_is_declared():
    undeclared = sorted(_consumer_calls() - set(CONSUMERS))
    assert undeclared == [], f'a page reads a batch endpoint without a declared as-of print: {undeclared}'


@pytest.mark.parametrize('key', sorted(CONSUMERS))
def test_the_declared_views_print_the_as_of(key):
    for view in CONSUMERS[key]:
        src = io.open(os.path.join(VIEWS, view), encoding='utf-8').read()
        code = re.sub(r'\{\{--.*?--\}\}', '', src, flags=re.S)
        assert 'MasterFigures::' in code, f'{view} renders {key[2]} without its as-of date'


def test_the_as_of_sentence_has_one_owner():
    php = _read('app', 'app', 'Custom', 'MasterFigures.php')
    assert "'checkbook_from'" in php and "'orders_lake'" in php
    py = _read('api', 'modules', 'masterfigures.py')
    assert '"checkbook_from"' in py and '"orders_lake"' in py


# ---------------------------------------------------------------- 4. "registered" counts

REGISTERED_LABEL = re.compile(r'registered\s+(?:technology\s+)?(?:master\s+)?agreements', re.I)
# view -> the endpoint function whose payload its "registered … agreements" count comes from.
REGISTERED_VIEWS = {
    'procurement/digital-reform-agreements.blade.php': ('oce.py', 'get_digital_reform_masters'),
    'procurement/partials/agreements-book.blade.php': ('oce.py', 'get_digital_reform_masters'),
    'procurement/partials/digital-services-storyboard.blade.php': ('oce.py', 'get_digital_reform_masters'),
    'procurement/digital-reform-reconcile.blade.php': ('oce.py', 'get_digital_reform_masters'),
}


def _fn_source(fname, func):
    src = _read('api', 'routers', fname)
    i = src.index(f'async def {func}(')
    j = src.find('\n@router.', i)
    return src[i:j if j > 0 else None]


def test_a_count_labelled_registered_filters_on_passports_status():
    """M3: 10 "registered" masters were In Progress / Pending. Every view that labels a
    master-agreement count "registered" is declared, and its endpoint filters the status."""
    labelled = set()
    for d, _dirs, files in os.walk(VIEWS):
        for f in files:
            if f.endswith('.php'):
                p = os.path.join(d, f)
                code = re.sub(r'\{\{--.*?--\}\}', '', io.open(p, encoding='utf-8').read(), flags=re.S)
                if REGISTERED_LABEL.search(code):
                    labelled.add(os.path.relpath(p, VIEWS))
    assert labelled - set(REGISTERED_VIEWS) == set(), 'a view labels a count "registered" with no declared source'
    for view, (fname, func) in REGISTERED_VIEWS.items():
        code = "\n".join(l for l in _fn_source(fname, func).split("\n") if not l.strip().startswith('#'))
        assert 'masterfigures.sql_registered(' in code, f'{view}: {func} does not filter on status'
    # The listed rows themselves (not only the in-approval count) carry the filter.
    rows_sql = _fn_source('oce.py', 'get_digital_reform_masters')
    assert "WHERE {sc.where('c')} AND {is_master} AND {registered}" in rows_sql, \
        'the master list is no longer filtered to registered rows'
    assert MF['REGISTERED'] == 'Registered'
