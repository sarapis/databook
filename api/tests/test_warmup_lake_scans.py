"""The lake scans that run in the background after EVERY api restart.

Measured on prod 2026-11-11/12: for ~3 minutes after each restart (the 04:00 cron
and every deploy), on-demand lake reads took 16-60s, and an MCP get_spending call
took 104.7s. The cause was `oce._scan_contract_spend` (the digital spend map): it
filtered `upper(contract_id) IN (<3,835 literals>)`, which DuckDB evaluated row by
row against the whole list, 38.1s alone against 0.8s for the raw column, with the
same 2,867 contracts and $5,212,137,171.03. It holds the shared spending
connection's two threads, and every other lake read queues behind it.
"""
import os
import re

import duckdb
import pytest

from routers import oce

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))


@pytest.fixture
def lake(tmp_path, monkeypatch):
    con = duckdb.connect()
    rows = [  # (contract_id, check_amount, sub_vendor, fy)
        ("CT107120268802839", 100.0, "No", 2025),
        ("CT107120268802839", 50.0, "No", 2026),
        ("CT107120268802839", 999.0, "Yes", 2026),   # a prime's sub-vendor report: never City paid
        ("PON1069MMIS0002025", 7.0, "No", 2026),      # not asked for
    ]
    for fy in (2025, 2026):
        d = tmp_path / f"fiscal_year={fy}"
        d.mkdir()
        vals = ", ".join("('%s', %s, '%s')" % r[:3] for r in rows if r[3] == fy)
        con.execute(f"COPY (SELECT * FROM (VALUES {vals}) AS t(contract_id, check_amount, sub_vendor)) "
                    f"TO '{d}/chunk_0001.parquet' (FORMAT PARQUET)")
    con.close()
    seen = []

    class Recording:
        def __init__(self):
            self.con = duckdb.connect()

        def cursor(self):
            outer = self

            class Cur:
                def execute(self, sql, params=None):
                    seen.append((sql, params))
                    return outer.con.execute(sql, params) if params is not None else outer.con.execute(sql)

                def close(self):
                    pass
            return Cur()

    monkeypatch.setattr(oce, "SPENDING_DATA_BASE", str(tmp_path))
    monkeypatch.setattr(oce, "_persistent_spending_connection", Recording)
    monkeypatch.setattr(oce, "default_spending_years", lambda: [2025, 2026])
    return seen


def test_the_digital_spend_scan_sums_city_payments_for_the_asked_ids(lake):
    assert oce._scan_contract_spend(["CT107120268802839", "CT999"]) == {"CT107120268802839": 150.0}
    assert oce._scan_contract_spend([]) == {}


def test_the_digital_spend_scan_filters_the_raw_column_with_the_ids_as_one_parameter(lake):
    """The 38s -> 0.8s fix. A function over contract_id in the predicate (or a
    3,835-literal IN list) reintroduces the post-restart stall."""
    oce._scan_contract_spend(["ct107120268802839"])   # lowercase in: matched once uppercased
    sql, params = lake[-1]
    where = sql[sql.index("WHERE"):]
    assert "contract_id IN (SELECT unnest(string_split(?, chr(10))))" in where
    assert not re.search(r"(?i)(upper|lower|regexp_replace|trim)\s*\(\s*contract_id", where), \
        "the predicate wraps contract_id in a function: no row-group pruning, 38s on prod"
    assert params == ["CT107120268802839"], "the ids must travel as one string parameter"
    assert "'CT107120268802839'" not in sql, "the ids were interpolated into the SQL"


def test_no_api_lake_read_wraps_contract_id_in_a_function_inside_an_in_predicate():
    """Both background scans (oce digital spend map, licences spend-by-year) read the
    raw column; batch scripts that genuinely normalize ids are outside the api path."""
    for rel in ("routers/oce.py", "routers/licenses.py"):
        src = open(os.path.join(ROOT, rel), encoding="utf-8").read()
        code = "\n".join(l for l in src.split("\n") if not l.lstrip().startswith("#"))
        hits = re.findall(r"(?i)upper\(contract_id\)\s+IN\s*\(", code)
        assert not hits, f"{rel}: `upper(contract_id) IN (` defeats pruning on the lake ({len(hits)}x)"


from tests.test_spendgrain import lake as spend_lake, CT  # noqa: E402,F401  (the shared tiny lake)


def test_the_licence_scan_takes_the_masters_orders_without_converting_each_id(spend_lake):
    """licenses._scan_spend_by_year receives every master's orders (717,924 ids on prod,
    2026-11-12). Bound as a VARCHAR[] parameter, DuckDB's Python client converted them
    one by one: ~77s per list, two lists, 177.7s for the build that runs after every
    restart. As one newline-joined string it took 22.4s with identical results.
    200k ids here: on the pinned DuckDB (1.5.6, what CI installs) the old binding took
    ~2.7s for 100k on a laptop and grows faster than linearly; one string takes 0.02s."""
    import time
    from routers import licenses
    orders = [CT] + [f"DO{n:015d}" for n in range(200_000)]
    t0 = time.time()
    out = licenses._scan_spend_by_year([CT], orders, 2025)
    took = time.time() - t0
    assert out[3][CT] == 350.0 and out[6][CT], "the per-id paid map or the order's payee is wrong"
    assert took < 2.0, f"binding 200k order ids took {took:.1f}s: the ids are converted one by one again"


def test_an_orders_payee_tie_goes_to_the_same_name_every_time(spend_lake):
    """The master agreement page's "Who was paid" names each order's top payee. Two
    payees paid exactly the same amount on one order (1 of 679,079 on 2026-11-12) got
    whichever `arg_max` met first, so the name could change after a restart. A tie
    now goes to the first name alphabetically, whatever order the rows arrive in."""
    import duckdb
    from routers import licenses
    order = "DO000000000000001"
    d = os.path.join(spend_lake.SPENDING_DATA_BASE, "fiscal_year=2026")
    con = duckdb.connect()
    vals = ", ".join(
        f"('{order}','2025-09-0{i}',{amt},'{payee}','No','N/A','DEP','Contracts','Non-M/WBE','No',"
        f"'N/A','x','y','z','No')"
        for i, (payee, amt) in enumerate([("ZETA RESELLER", 60.0), ("ZETA RESELLER", 40.0),
                                          ("ALPHA RESELLER", 100.0), ("MID INC", 5.0)], 1))
    con.execute(
        f"COPY (SELECT * FROM (VALUES {vals}) AS t(contract_id, issue_date, check_amount, payee_name, "
        f"sub_vendor, associated_prime_vendor, agency, spending_category, mwbe_category, "
        f"woman_owned_business, expense_category, industry, department, budget_code, emerging_business)) "
        f"TO '{d}/chunk_0002.parquet' (FORMAT PARQUET)")
    con.close()
    for _ in range(5):
        out = licenses._scan_spend_by_year([CT], [order], 2025)
        assert out[6][order] == "ALPHA RESELLER", f"tie went to {out[6][order]!r}"
        assert out[3][order] == 205.0


def test_no_duckdb_read_binds_a_list_parameter():
    """DuckDB 1.5.6's Python client converts a list parameter element by element and
    grows faster than linearly: 100k ids 2.7s, 718k ids ~77s (the licences build,
    #1237). Every id set travels as one newline-joined string, split in SQL with
    `unnest(string_split(?, chr(10)))`. (Postgres `$1::text[]` goes through asyncpg,
    which does not have this cost, and is not matched here.)"""
    pat = re.compile(r"\?\s*::\s*[A-Za-z]+\s*\[\]")
    found = []
    for base in (ROOT, os.path.join(ROOT, "..", "agent")):
        for dirpath, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if d not in ("tests", "node_modules", ".venv", "__pycache__")]
            for f in files:
                if f.endswith(".py"):
                    path = os.path.join(dirpath, f)
                    for n, line in enumerate(open(path, encoding="utf-8", errors="replace"), 1):
                        if pat.search(line) and not line.lstrip().startswith("#"):
                            found.append(f"{os.path.relpath(path, ROOT)}:{n}")
    assert not found, "a DuckDB list parameter (`?::TYPE[]`); pass one joined string: " + ", ".join(found)
