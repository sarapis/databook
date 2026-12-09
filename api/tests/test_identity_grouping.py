"""No figure groups or counts agencies, vendors or procurement routes by their SPELLING.

⚠⚠ THE CLASS (Digital Services audit, 2026-10-20). One organisation, supplier or route
published under two strings was shown as two: DoITT, DCAS, OEM and OCJ twice each in
"Licenses by agency" (C6); DCAS twice under a master's "Who ordered under it" (M10);
"Sole Source" beside "SOLE SOURCE" and "Renewal" beside "RENEWAL OF CONTRACT" in the
route table (P5); "43 agencies" over 39 organisations (P11); a Contracts filter that
listed 340 of DCAS's 399 contracts (C12). Each identity rule had an owner, and each
owner was pinned on the function that once had the bug; new aggregations bypassed them.

⭐ THE RULE, SITE-WIDE: in `api/routers/` and `api/modules/`, a SQL `GROUP BY` or
`count(DISTINCT …)` over a raw agency / vendor / method column, and a Python
aggregation keyed on one (`setdefault`, a set `.add`, a set comprehension, `_agg`),
must sit in a function that passes that kind through its owner:

    agency  modules/agencyalias  group_by_org, identities, identity_count, spellings_for
    vendor  modules/vendorids    group_key (the supplier id, else the name)
    route   modules/procmethod   route

or be listed in ALLOWED below with the reason it is right. A second test pins that
the counts the pages label "agencies" / "vendors" count identities.

⚠ Coarse on purpose: the unit is the enclosing function, so a function that uses an
owner for one figure passes for its others. It catches the shape that shipped (a new
aggregation in a function that never heard of the owner), not every possible one.
"""
import ast
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
DIRS = ('api/routers', 'api/modules')

# Raw columns per kind, as SQL spells them.
SQL_COLS = {
    'agency': r'\b(?:\w+\.)?(?:agency|agency_name|department)\b|"Agency"',
    'vendor': r'\b(?:\w+\.)?(?:vendor|vendor_name|payee_name|prime_vendor|sub_vendor|legal_name)\b|"Vendor Name"',
    'route': r'\b(?:\w+\.)?(?:procurement_method|award_method|contract_method)\b',
}
# A grouping that also carries an identity column is keyed on identity.
SQL_IDENTITY = re.compile(r'org_id|vendor_id|Supplier-ID|wegov_org', re.I)
# Raw fields per kind, as Python reads them off a row.
PY_FIELDS = {
    'agency': {'agency', 'agency_name', 'Agency'},
    'vendor': {'vendor', 'vendor_name', 'payee', 'payee_name', 'Vendor Name'},
    'route': {'procurement_method', 'award_method', 'contract_method'},
}
OWNERS = {
    'agency': re.compile(r'group_by_org\(|\.identities\(|identity_count\(|spellings_for\('
                         r'|_agency_id\(|_n_agencies\('),
    'vendor': re.compile(r'group_key\(|_vendor_id_key\(|_n_vendors\('),
    'route': re.compile(r'procmethod\.route\('),
}

GROUP_BY = re.compile(r'GROUP\s+BY\s+(.*?)(?=\bORDER\s+BY\b|\bHAVING\b|\bLIMIT\b|\bWINDOW\b|\bUNION\b'
                      r'|"""|\'\'\'|;|\n\s*\)|$)', re.I | re.S)
COUNT_DISTINCT = re.compile(r'count\s*\(\s*DISTINCT\s+([^)]*)\)', re.I)

# (file, function, kind): why grouping on the published string is right there.
# ⚠ Every entry must still match something: a stale one fails the test, so this
# list cannot quietly outgrow the code.
ALLOWED = {
    # --- vendors: one PASSPort string per supplier, measured -------------------------
    # `contracts` holds 7,312 vendor names and 0 supplier ids under two of them
    # (prod, 2026-10-20), so a GROUP BY c.vendor_name over `contracts` alone is a
    # GROUP BY supplier today. A split appears only where a second vocabulary
    # (Checkbook) is mixed in — licenses.py, which goes through group_key.
    ('api/routers/oce.py', 'list_vendors', 'vendor'): 'contracts only: one name per supplier (measured)',
    ('api/routers/oce.py', '_vendor_location_rows', 'vendor'): 'contracts only: one name per supplier (measured)',
    ('api/routers/oce.py', '_vendors', 'vendor'): 'contracts only, paginated in SQL: one name per supplier (measured)',
    ('api/routers/oce.py', '_expiring', 'vendor'): 'contracts only: renewal chains per (vendor, agency) pair',
    ('api/routers/oce.py', 'get_agency_procurement', 'vendor'): 'contracts only: one name per supplier (measured)',
    ('api/routers/public_v1.py', 'org_summary', 'vendor'): 'contracts only: one name per supplier (measured)',
    ('api/routers/oce.py', 'list_agencies', 'vendor'): 'count of distinct contract vendors per agency spelling, before the org merge',
    ('api/modules/digitalscope.py', 'load', 'vendor'): "the scope's vendor count over `contracts`: one name per supplier (measured)",
    ('api/routers/oce.py', 'get_digital_vendors', 'vendor'): 'legacy endpoint the site no longer calls (the Vendors page reads /all): keyed on (name, supplier id)',
    ('api/modules/reviewqueue.py', '_evidence', 'vendor'): "group H publisher cases: the names that sold one family, shown to a reviewer as evidence over `contracts` only (one name per supplier, measured); no figure is published",
    # --- names with no identity map: the publisher's own vendor master ---------------
    ('api/routers/nycha.py', '_query_contracts_summary', 'vendor'): "NYCHA's own data: names only, no supplier id exists",
    ('api/routers/nycha.py', '_query_spending_summary', 'vendor'): "NYCHA's own data: names only, no supplier id exists",
    ('api/routers/nycha.py', '_query_vendors_all', 'vendor'): "NYCHA's own data: names only, no supplier id exists",
    ('api/routers/nycha.py', '_query_vendor_rollup', 'vendor'): "NYCHA's own data: names only, no supplier id exists; keyed on the raw name nycha_vendor_crosswalk maps (#1142)",
    ('api/routers/nycha.py', 'search_vendors', 'vendor'): "NYCHA's own data: names only, no supplier id exists",
    ('api/routers/oce.py', '_query_contract_detail', 'vendor'): "Checkbook payees on ONE contract: Checkbook's payee name is its own vendor key",
    ('api/routers/oce.py', '_query_subvendors', 'vendor'): "Checkbook sub-vendor payees: Checkbook's payee name is its own vendor key",
    ('api/routers/oce.py', 'list_transactions', 'vendor'): "Checkbook payees in one result page: Checkbook's payee name is its own vendor key",
    ('api/routers/licenses.py', '_orders_by_payee', 'vendor'): "Checkbook payees on a master's orders: Checkbook's payee name is its own vendor key",
    ('api/routers/licenses.py', '_scan_spend_by_year', 'vendor'): "each master order's top Checkbook payee (the same names _orders_by_payee shows): Checkbook's payee name is its own vendor key",
    ('api/routers/licenses.py', '_notice_resellers', 'vendor'): 'City Record awarded-to names: modules/resellers owns their dedupe',
    # --- lookup sets, not figures ----------------------------------------------------
    ('api/routers/licenses.py', '_load', 'vendor'): 'the set of licence vendor names that scopes the pipeline query: a match key, not a count',
    ('api/modules/pipelinevehicles.py', 'load', 'vendor'): 'the vendor names a pipeline row matches on: a match key, not a count',
    ('api/routers/oce.py', 'digital_reform_search', 'vendor'): 'search suggestions: each hit is the spelling that matched the typed term',
    ('api/routers/oce.py', 'digital_reform_search', 'agency'): 'search suggestions: each hit is the spelling that matched the typed term',
    ('api/modules/vendorids.py', '<module>', 'vendor'): 'the owner itself: name -> supplier id, HAVING one id',
    # --- other agency vocabularies -----------------------------------------------------
    ('api/routers/budget_revenue.py', '_query_budget_agency_rows', 'agency'): "per-STRING totals; the endpoint merges them by organisation (agencyalias.group_by_org) before sorting or paging",
    ('api/routers/budget_revenue.py', '_query_revenue_agency_rows', 'agency'): "per-STRING totals; the endpoint merges them by organisation (agencyalias.group_by_org) before sorting or paging",
    ('api/routers/capital.py', '<module>', 'agency'): "capital projects' own vocabulary: tests whether ONE agency key carries one name",
    # --- routes ------------------------------------------------------------------------
    ('api/routers/licenses.py', '_load', 'route'): "the ambiguity probe: how many DIFFERENT stored methods one contract's amendment rows record (PASSPort only)",
    ('api/routers/oce.py', '_expiring', 'route'): 'contracts only (PASSPort vocabulary, one spelling per route): queue filter options',
}


def _read(rel):
    return open(os.path.join(ROOT, rel), encoding='utf-8').read()


def _files():
    for d in DIRS:
        for name in sorted(os.listdir(os.path.join(ROOT, d))):
            if name.endswith('.py'):
                yield f'{d}/{name}'


def _functions(tree):
    return [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]


def _enclosing(funcs, line):
    """The innermost function holding `line`, and the one around it (a nested
    helper may group with a map its parent built through the owner), or None."""
    c = sorted((f for f in funcs if f.lineno <= line <= f.end_lineno),
               key=lambda f: f.end_lineno - f.lineno)
    return (c[0], c[1] if len(c) > 1 else c[0]) if c else (None, None)


def _field_of(node, fields):
    """The raw field a row expression reads: r['agency'], r.get('agency'), (… or '').strip()."""
    for n in ast.walk(node):
        if isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Constant) and n.slice.value in fields:
            return n.slice.value
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == 'get'
                and n.args and isinstance(n.args[0], ast.Constant) and n.args[0].value in fields):
            return n.args[0].value
    return None


def _sql_kinds(expr):
    if SQL_IDENTITY.search(expr):
        return set()
    return {k for k, rx in SQL_COLS.items() if re.search(rx, expr)}


def _py_kinds(tree, licence_agg=False):
    """(line, kind) for every Python aggregation keyed on a raw field."""
    out = []
    for n in ast.walk(tree):
        for kind, fields in PY_FIELDS.items():
            hit = False
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                    and n.func.attr in ('setdefault', 'add') and n.args):
                hit = bool(_field_of(n.args[0], fields))
            elif isinstance(n, ast.SetComp):
                hit = bool(_field_of(n.elt, fields))
            elif (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == '_agg'
                  and len(n.args) >= 2 and isinstance(n.args[1], ast.Constant)):
                # licenses._agg IS identity-keyed for these three columns (its
                # `_identity`), exercised by test_the_licence_aggregate_groups_on_identity.
                hit = n.args[1].value in fields and not licence_agg
            if hit:
                out.append((n.lineno, kind))
    return out


def _violations(src_of=_read):
    """[(file, function, kind, line, snippet)] not passing through an owner; and the
    set of ALLOWED keys that matched something."""
    bad, used = [], set()
    for rel in _files():
        src = src_of(rel)
        tree = ast.parse(src)
        funcs = _functions(tree)
        lines = src.split('\n')
        sites = []
        for rx in (GROUP_BY, COUNT_DISTINCT):
            for m in rx.finditer(src):
                for kind in _sql_kinds(m.group(1)[:300]):
                    sites.append((src[:m.start()].count('\n') + 1, kind, ' '.join(m.group(0).split())[:80]))
        lic = rel == 'api/routers/licenses.py' and 'def _identity(r, key):' in src
        sites += [(ln, kind, lines[ln - 1].strip()[:80]) for ln, kind in _py_kinds(tree, lic)]
        for ln, kind, snippet in sites:
            fn, outer = _enclosing(funcs, ln)
            name = fn.name if fn else '<module>'
            body = '\n'.join(lines[outer.lineno - 1:outer.end_lineno]) if fn else ''
            if OWNERS[kind].search(body):
                continue
            key = (rel, name, kind)
            if key in ALLOWED:
                used.add(key)
                continue
            bad.append((rel, name, kind, ln, snippet))
    return bad, used


def test_no_aggregation_groups_on_a_raw_agency_vendor_or_route_string():
    bad, _ = _violations()
    assert not bad, (
        'grouped or counted on the published STRING, not the identity — route it through '
        'agencyalias (agency), vendorids.group_key (vendor) or procmethod.route (route), or '
        'add it to ALLOWED with the reason the string is right:\n'
        + '\n'.join(f'  {f}:{ln} {fn}() [{k}] {s}' for f, fn, k, ln, s in bad))


def test_every_allowlist_entry_still_matches_something():
    _, used = _violations()
    stale = sorted(set(ALLOWED) - used)
    assert not stale, f'ALLOWED entries that no longer match anything (remove them): {stale}'


def test_the_guard_sees_the_shapes_that_shipped():
    """⚠ Mutation, in memory: re-introduce each audited bug into a copy of the real
    source and the guard must name it. A guard that never fires is not coverage."""
    real = _read
    cases = {
        # C6/C11: a licence rollup grouping on the raw string again.
        'api/routers/licenses.py': ('def _orders_by_year(order_ids):',
                                    'def _orders_by_year(order_ids):\n    {r.get("agency") for r in order_ids}\n'),
        # P5: a route chart grouped on the stored method, in a function with no owner.
        'api/routers/oce.py': ('async def _suppressed_pipeline():\n',
                               'async def _suppressed_pipeline():\n    q = """SELECT procurement_method, count(*) '
                               'FROM contracts GROUP BY procurement_method"""\n'),
    }
    for rel, (anchor, inject) in cases.items():
        src = real(rel)
        assert anchor in src, f'mutation anchor moved in {rel}: {anchor!r}'
        mutated = src.replace(anchor, inject, 1)
        bad, _ = _violations(lambda r, rel=rel, mutated=mutated: mutated if r == rel else real(r))
        assert any(f == rel for f, *_ in bad), f'the guard did not see the reintroduced bug in {rel}'


# ---------------------------------------------------------------------------
# counts labelled agencies / vendors count identities
# ---------------------------------------------------------------------------

def _payload_count_lines(rel):
    """Lines that set a payload key named agencies/vendors to a len()/count."""
    src = _read(rel)
    rx = re.compile(r'''["'](agencies|vendors|agency_count|vendor_count)["']\s*:\s*(len\(|.*count\()''')
    return [(i + 1, l.strip()) for i, l in enumerate(src.split('\n')) if rx.search(l)]


def test_the_counts_labelled_agencies_and_vendors_count_identities():
    """Every `"agencies": len(...)` / `"vendors": len(...)` in the Digital Services
    routers counts through an identity helper, never a set of raw strings (audit P11:
    Products read 43 agencies over 39 organisations; M5: masters 20 over 16)."""
    # Sets/lists already built on identity (checked by the test above), or a count
    # read off such a row. `vendors_out` is the vendor-location rollup over
    # `contracts`, one name per supplier (ALLOWED above).
    ok = re.compile(r'_n_agencies\(|_n_vendors\(|identity_count\(|len\(agencies\)|len\(vendors\)'
                    r'|len\(agency_all\)|len\(vendor_all\)|len\(out\)|len\(vendors_out\)'
                    r'|\["agencies"\]|r\[.agencies.\]|_count\b')
    bad = []
    for rel in ('api/routers/licenses.py', 'api/routers/oce.py'):
        for ln, line in _payload_count_lines(rel):
            if OWNERS['agency'].search(line) or OWNERS['vendor'].search(line):
                continue
            if re.search(r'len\(\{[^}]*(?:agency|vendor)', line):
                bad.append(f'{rel}:{ln}: {line}')
            elif not ok.search(line):
                bad.append(f'{rel}:{ln}: {line} (unrecognised count: route it through _n_agencies/_n_vendors/identity_count)')
    assert not bad, 'a count labelled agencies/vendors counts raw strings:\n' + '\n'.join(bad)


def test_the_licence_aggregate_groups_on_identity():
    """`_agg(rows, "agency"|"vendor_name"|"procurement_method")` is identity-keyed
    by construction (licenses._identity): exercised, not just read."""
    import importlib.util
    import sys
    spec = importlib.util.spec_from_file_location(
        '_procmethod_for_identity', os.path.join(ROOT, 'api', 'modules', 'procmethod.py'))
    pm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pm)
    import routers.licenses as L
    saved = L.procmethod
    L.procmethod = pm
    try:
        def row(agency, group, label, vendor, vgroup, method):
            return {'agency': agency, 'agency_group': group, 'agency_label': label, 'agency_org_id': 7 if group == 'org:7' else None,
                    'vendor_name': vendor, 'vendor_group': vgroup, 'procurement_method': method,
                    'value': 1.0, 'expiring': False, 'no_competition': False}
        rows = [row('DCASDIVISION OF MUNICIPAL SUPPLY SERVICE', 'org:7', 'Citywide Administrative Services', 'Dell', 'id:1', 'Renewal'),
                row('DEPARTMENT OF CITYWIDE ADMINISTRATIVE SERVICES', 'org:7', 'Citywide Administrative Services', 'DELL INC', 'id:1', 'RENEWAL OF CONTRACT'),
                row('LAW DEPARTMENT', 'org:9', 'LAW DEPARTMENT', 'Mythics Inc', 'name:Mythics Inc', 'SOLE SOURCE')]
        ag = L._agg(rows, 'agency')
        assert len(ag) == 2 and {a['key'] for a in ag.values()} == {'Citywide Administrative Services', 'LAW DEPARTMENT'}
        dcas = next(a for a in ag.values() if a['key'].startswith('Citywide'))
        assert dcas['contracts'] == 2 and dcas['org_id'] == 7 and len(dcas['spellings']) == 2
        assert dcas['vendors'] == 1, 'two names of one supplier id counted as two vendors'
        assert len(L._agg(rows, 'vendor_name')) == 2
        assert set(L._agg(rows, 'procurement_method')) == {'Renewal', 'Sole Source'}
        assert L._n_agencies(rows) == 2 and L._n_vendors(rows) == 2
        fam = L._agg([dict(r, family='F') for r in rows], 'family')['F']
        assert fam['agencies'] == 2, 'a family counted agency SPELLINGS'
    finally:
        L.procmethod = saved
    assert sys.modules  # keep the import used
