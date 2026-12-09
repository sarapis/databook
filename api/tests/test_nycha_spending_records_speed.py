"""NYCHA payment records build the full row ONLY for the page (owner, 2026-10-01).

23.1M feed rows collapse to 2.49M payments. Building every payment's 13 MAX()
columns to keep 25 took ~20-28s cold on prod. Aggregating only document_id + the
sort key first, then the page's rows, returned identical results in 9 of 9 cases
(sorts, search, filters, the 50,000-row export) at 4.2-4.8s per page.
"""
import os
import re

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = open(os.path.join(API, "routers", "nycha.py"), encoding="utf-8").read()
CODE = "\n".join(l for l in SRC.split("\n") if not l.lstrip().startswith("#"))
FN = CODE[CODE.index("def _query_spending_records("):]
FN = FN[:FN.index("\n@router", 10)]


def test_the_full_row_is_built_only_for_the_page():
    assert "AND document_id IN ({page_ids}) GROUP BY document_id" in FN, \
        "the 13-column aggregate must be restricted to the page's payments"
    keys = FN[FN.index("keys = ("):FN.index("total = ")]
    assert "_SPEND_REC_SELECT" not in keys, "the key pass must not build the full row"


def test_each_sort_key_is_the_aggregate_the_full_row_uses():
    """If they differed, the page picked by the key pass would not be the page the
    full rows sort to."""
    m = re.search(r"_SPEND_REC_SORT_EXPR = (\{.*?\})", CODE, re.S)
    expr = eval(m.group(1))  # noqa: S307 - a literal dict in our own source
    sel = re.search(r"_SPEND_REC_SELECT = \((.*?)\n\)", CODE, re.S).group(1)
    sel = "".join(re.findall(r'"([^"]*)"', sel))
    sorts = eval(re.search(r"_SPEND_REC_SORTS = (\{[^}]*\})", CODE).group(1))  # noqa: S307
    for col in set(sorts.values()):
        assert f"{expr[col]} {col}" in sel, f"{col}: key pass sorts on {expr[col]}, the row on something else"
