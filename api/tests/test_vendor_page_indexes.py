"""The vendor profile's two name lookups are index-backed (performance #1142, 2026-12-01).

Both filter on an EXPRESSION over a name column, so each was a sequential scan on every
vendor page: SBS certified businesses 38ms (11.8k rows), the software-family contract set
47ms (~62k rows). An expression index serves a query ONLY when the expression matches, and a
mismatch fails silently (the index builds, startup prints ✓, every lookup still seq-scans),
so each declaration is pinned to the query's own text here.
"""
import ast
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))


def _read(rel):
    return open(os.path.join(ROOT, rel), encoding='utf-8').read()


def _declared():
    tree = ast.parse(_read('data_scheduler.py'))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, 'id', '') == 'TABLE_INDEXES' for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError('TABLE_INDEXES is gone from data_scheduler.py')


def _norm(sql):
    return re.sub(r'\s+', ' ', sql).strip()


def test_the_sbs_indexes_match_the_lookup_as_it_is_spelled():
    oce = _read('routers/oce.py')
    sql = _norm(re.search(r'_SBS_SQL = """(.*?)"""', oce, re.S).group(1))
    exprs = [e for _, e, *rest in _declared()['sbscertifiedbiz']]
    assert len(exprs) == 2, exprs
    for col in ('Vendor_Formal_Name', 'Vendor_DBA'):
        expr = next(e for e in exprs if f'"{col}"' in e)
        assert f'WHERE {expr} = $1' in sql or f'OR {expr} = $1' in sql, \
            f'_SBS_SQL no longer filters on {expr}: re-spell the index with it'


def test_the_software_family_set_has_an_index_on_its_name_spelling():
    oce = _read('routers/oce.py')
    i = oce.index('WITH mine AS (')
    block = _norm(oce[i:i + 600])
    assert 'WHERE lower(trim(c.vendor_name)) = (' in block, 'the vendor-page family query changed its name match'
    assert ('idx_contracts_vendor_name_lower_trim', 'lower(trim(vendor_name))') in _declared()['contracts']
