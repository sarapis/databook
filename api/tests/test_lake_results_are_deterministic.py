"""A lake query must return the same rows whatever DuckDB version or thread
schedule runs it (measured 2026-10-01: DuckDB 1.4.5 and 1.5.6 twins on prod data).

Two places changed WHAT they returned, not just the order:
- the sub-vendor lens showed ANY_VALUE(prime) for a sub paid under several primes;
- the NYCHA contracts export, capped at 50,000, kept whichever $4,950 ties the
  engine reached first (164 rows differed).
"""
import os
import re

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _src(*p):
    """The source with comment lines removed, so an explanation cannot satisfy or trip a check."""
    src = open(os.path.join(API, *p), encoding="utf-8").read()
    return "\n".join(l for l in src.split("\n") if not l.lstrip().startswith("#"))


def test_the_subvendor_lens_names_the_prime_that_routed_the_most_money():
    q = _src("routers", "oce.py")
    q = q[q.index("def _query_subvendors("):]
    q = q[:q.index("\ndef ", 10)]
    assert "ANY_VALUE" not in q, "ANY_VALUE picks an arbitrary prime"
    assert "FIRST(prime ORDER BY amt DESC, prime NULLS LAST)" in q
    assert "ORDER BY amt DESC, payee_name" in q, "ties on amount need a name tie-break"


def test_the_nycha_contract_list_and_export_break_ties_on_the_contract():
    src = _src("routers", "nycha.py")
    lst = src[src.index("def _query_contracts_list("):]
    lst = lst[:lst.index("\ndef ", 10)]
    assert "NULLS LAST, c.contract_id LIMIT ? OFFSET ?" in lst
    exp = src[src.index("def _query_contracts_export("):]
    exp = exp[:exp.index("\ndef ", 10)]
    assert re.search(r"NULLS LAST, contract_id LIMIT \{_CONTRACT_EXPORT_CAP\}", exp)


# ── Every other paginated, capped or top-N lake query (2026-10-01) ──────────────
# Each ORDER BY ends in the row's unique key: the GROUP BY key for a rollup, the
# line grain for a record explorer, document_id / sid where the source has one,
# and every selected column for a City payment row (which has no key at all).

def _fn(file, name):
    """One function's source, comments stripped."""
    src = _src("routers", file)
    body = src[src.index(f"def {name}("):]
    end = re.search(r"\n(?=[^\s)])", body)  # the next top-level statement
    return body[:end.start()] if end else body


def test_the_nycha_budget_queries_break_ties_on_their_grain():
    s = _fn("nycha.py", "_query_budget_summary")
    assert "GROUP BY expense_category ORDER BY b DESC, expense_category LIMIT 15" in s
    assert "GROUP BY funding_source ORDER BY b DESC, funding_source LIMIT 15" in s
    assert "ORDER BY {col} {order_sql}, unit LIMIT ? OFFSET ?" in _fn("nycha.py", "_query_budget_units")
    assert "NULLS LAST, {_BUDGET_LINE_GRAIN} LIMIT ? OFFSET ?" in _fn("nycha.py", "_query_budget_records")
    assert "GROUP BY {_BUDGET_LINE_GRAIN}" in _fn("nycha.py", "_budget_lines"), \
        "the tie-break is the record's key only while the lines GROUP BY the same columns"


def test_the_nycha_revenue_queries_break_ties_on_their_grain():
    s = _fn("nycha.py", "_query_revenue_summary")
    assert "GROUP BY revenue_category ORDER BY rec DESC, revenue_category LIMIT 15" in s
    assert "GROUP BY funding_source ORDER BY rec DESC, funding_source LIMIT 15" in s
    assert "ORDER BY {col} {order_sql}, source LIMIT ? OFFSET ?" in _fn("nycha.py", "_query_revenue_sources")
    assert "NULLS LAST, {_REV_REC_KEY} LIMIT ? OFFSET ?" in _fn("nycha.py", "_query_revenue_records")
    # The key names the record's OUTPUT columns, one for each column of the grain.
    src = _src("routers", "nycha.py")
    grain = re.search(r'_REV_REC_GRAIN = \(([^)]*)\)', src).group(1)
    key = re.search(r'_REV_REC_KEY = \(([^)]*)\)', src).group(1)
    cols = lambda s: [c.strip() for c in "".join(re.findall(r'"([^"]*)"', s)).split(",")]
    assert [("year" if c == "budget_fiscal_year" else c) for c in cols(grain)] == cols(key)


def test_the_nycha_contract_and_spending_queries_break_ties_on_their_key():
    s = _fn("nycha.py", "_query_contracts_summary")
    assert "GROUP BY vendor ORDER BY v DESC, vendor LIMIT 15" in s
    s = _fn("nycha.py", "_query_spending_summary")
    assert "GROUP BY spending_category ORDER BY v DESC, spending_category LIMIT 15" in s
    assert "GROUP BY funding_source ORDER BY v DESC, funding_source LIMIT 15" in s
    assert "GROUP BY vendor ORDER BY v DESC, vendor LIMIT 15" in s
    assert "ORDER BY {col} {order_sql}, development LIMIT ? OFFSET ?" in \
        _fn("nycha.py", "_query_spending_by_development")
    rec = _fn("nycha.py", "_query_spending_records")
    assert "ORDER BY sort_key {order_sql} NULLS LAST, document_id LIMIT ? OFFSET ?" in rec, \
        "the key pass picks the page; document_id breaks ties there"
    assert "ORDER BY pay.{col} {order_sql} NULLS LAST, pay.document_id" in rec, "and orders the page the same way"
    assert "ORDER BY current_amt DESC NULLS LAST, contract_id LIMIT 500" in \
        _fn("nycha.py", "_query_vendor_contracts")
    assert "ORDER BY amount DESC NULLS LAST, document_id LIMIT 100" in _fn("nycha.py", "_query_nycha_contract")
    assert "GROUP BY vendor ORDER BY cur DESC, vendor LIMIT ?" in _fn("nycha.py", "search_vendors")


def test_the_city_budget_and_revenue_queries_break_ties_on_their_group_key():
    assert "GROUP BY expense_category ORDER BY m DESC, expense_category LIMIT 15" in \
        _fn("budget_revenue.py", "_query_budget_summary")
    assert "GROUP BY revenue_category ORDER BY rec DESC, revenue_category LIMIT 15" in \
        _fn("budget_revenue.py", "_query_revenue_summary")
    # The agency lists are merged by organisation in Python, then sorted and paged
    # there: the sort key ends in the agency label, the merged rows' unique key.
    sp = _fn("budget_revenue.py", "_sort_page")
    assert '(r.get(sort_key) or 0), (r.get("agency") or "")' in sp
    for ep in ("budget_agencies", "revenue_agencies"):
        body = _src("routers", "budget_revenue.py")
        body = body[body.index(f"async def {ep}("):]
        assert "_by_org(" in body[:body.index("\n@router") if "\n@router" in body else len(body)] and "_sort_page(" in body, ep


def test_the_payroll_queries_break_ties_on_the_table_grain():
    """Payroll reads Postgres since 2026-10-27 (routers/payroll.py), but a top-N or a
    page still needs a total order: the agency name, then the title, its grain."""
    s = _fn("payroll.py", "_query_summary")
    assert "ORDER BY total_pay DESC NULLS LAST, agency_name LIMIT 15" in s
    assert "GROUP BY title ORDER BY total_pay DESC NULLS LAST, title LIMIT 15" in s
    assert "ORDER BY {col} {order_sql} NULLS LAST, agency_name LIMIT $2 OFFSET $3" in _fn("payroll.py", "_query_agencies")
    assert "ORDER BY {col} {order_sql} NULLS LAST, agency_name, title LIMIT" in _fn("payroll.py", "_query_records")

def test_city_payment_rows_break_ties_on_their_file_position_not_on_every_column():
    """A payment row has no key of its own. Ordering by every selected column fixed the
    order but tripled a cold deep page on prod (2.4-2.8s -> 7.7-13.6s), so it was taken
    out (#539). DuckDB's `filename, file_row_number` is unique per row (15,855,085 of
    15,855,085 on prod) and cost +0.4s; three runs of one deep page then agree."""
    oce = _src("routers", "oce.py")
    assert '_ROW_TIEBREAK = "filename, file_row_number"' in oce
    assert 'filename=true, file_row_number=true)' in _fn("oce.py", "_spending_source_with_row")
    for fn in ("_query_transactions", "_query_transactions_export"):
        body = _fn("oce.py", fn)
        order = body.split("ORDER BY {sql_sort}", 1)[1]
        assert "join(cols)} " not in order, f"{fn}: never sort on every column again"
        assert order.lstrip().startswith("{sql_order} NULLS LAST, {_ROW_TIEBREAK}"), fn
        assert "{_spending_source_with_row(files)}" in body, f"{fn}: the tie-break columns must exist in the source"

def test_the_city_spending_top_n_lists_break_ties_on_their_group_key():
    s = _fn("oce.py", "_query_contract_detail")
    assert s.count("ORDER BY spent DESC, payee_name, sub_vendor, associated_prime_vendor") == 2, \
        "the top-25 payees and the list() that serializes them both need the group key"
    assert "GROUP BY associated_prime_vendor ORDER BY amt DESC, associated_prime_vendor LIMIT" in \
        _fn("oce.py", "_query_subvendors")
    assert "GROUP BY mwbe_category ORDER BY amt DESC, mwbe_category LIMIT" in _fn("oce.py", "_query_mwbe")
    # Capped in Python after a GROUP BY: a stable sort on amount alone keeps the
    # engine's arbitrary order among equal amounts.
    assert 'items.sort(key=lambda r: (-r["amount"], r["value"]))' in _fn("oce.py", "_query_spending_facets")
    assert 'buckets[d].sort(key=lambda r: (-r["amount"], r["value"]))' in _fn("oce.py", "_query_spending_top")


def test_the_district_copy_tabs_break_ties_on_the_socrata_row_id():
    """`sid` is the copy's upsert key (measured unique in all four copies, 2026-10-01);
    up to 16,726 HPD violations share one inspection date, and a tab shows 1,000."""
    assert "DESC, sid LIMIT {int(opendata.ROW_LIMIT)}" in _fn("districtdata.py", "_copy_query")


def test_the_precomputed_payee_ranks_break_ties_like_the_live_query():
    """contract_payees is served IN PLACE of _query_contract_detail's scan, so its
    rank must order ties the same way, or the precomputed page differs from the live one."""
    src = _src("build_contract_timeline.py")
    win = src[src.index("row_number() OVER (PARTITION BY nkey ORDER BY"):]
    win = win[:win.index("AS rn")]
    assert re.search(r'DESC, "\s*"\s*payee_name, sub_vendor, associated_prime_vendor\)', win), win
