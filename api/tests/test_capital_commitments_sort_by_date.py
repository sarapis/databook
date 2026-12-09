"""A capital project's planned-commitment lines are ordered by the real date.

`capitalprojectscommitments.plancommdate` is MM/DD/YYYY TEXT. `ORDER BY plancommdate`
sorted by MONTH, so get_project_details (and the project page, which read the same
endpoint) listed 850BBJ-K's lines as Jun 2026, Jun 2027, Jun 2028, Jun 2029, then
Jul 2025, Jul 2028, Oct 2025 (MCP audit 2026-12-02). CLAUDE.md: term dates sort
through `contractterm.sql_date(col)`.
"""
import ast
import importlib.util
import os

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
CAPITAL = os.path.join(API, 'routers', 'capital.py')


def _fn_source(name):
    src = open(CAPITAL, encoding='utf-8').read()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return ast.get_source_segment(src, node)
    raise AssertionError(f'{name} not found in routers/capital.py')


def test_the_commitment_lines_order_by_the_parsed_date_never_the_text():
    body = _fn_source('_commitments')
    assert "contractterm.sql_date('plancommdate')" in body
    assert "$1 ORDER BY plancommdate" not in body,'a raw ORDER BY on MM/DD/YYYY text sorts by month'


def test_the_sort_expression_parses_mm_dd_yyyy_and_keeps_bad_values_out_of_to_date():
    spec = importlib.util.spec_from_file_location('_contractterm_real',
                                                  os.path.join(API, 'modules', 'contractterm.py'))
    ct = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ct)
    expr = ct.sql_date('plancommdate')
    assert "TO_DATE(plancommdate, 'MM/DD/YYYY')" in expr
    assert '~' in expr and expr.strip().startswith('CASE WHEN')
