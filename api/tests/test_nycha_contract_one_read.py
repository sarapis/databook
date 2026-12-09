"""A NYCHA contract page reads on ONE connection, the spending lake once, and loads no S3 extension for a
local lake (performance #1142).

Measured on prod 2026-11-22: the handler opened three connections, each `INSTALL httpfs; LOAD httpfs`
(0.10-0.21s apiece, though the lake is local disk), and scanned the spending lake three times. 1.0-1.4s
quiet, 7.8s in a crawler burst (16 calls in one minute). One connection and one scan: 0.19-0.28s. These
tests run the new handler over a synthetic lake and compare every answer with the query it replaced.
"""
import os
import random
import sys

import pytest

duckdb = pytest.importorskip('duckdb')

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
if API not in sys.path:
    sys.path.insert(0, API)


def _lake(base):
    rnd = random.Random(3)
    con = duckdb.connect()
    os.makedirs(f'{base}/nycha_contracts')
    crows = []
    for i in list(range(40)) + [90, 91]:          # 90 and 91: contracts with no payment
        cid = f'BA{2000000 + i}'
        for fy in rnd.sample([2023, 2024, 2025], rnd.randint(1, 3)):
            for _line in range(rnd.randint(1, 3)):
                crows.append((cid, f'VENDOR {i % 7}' if i % 11 else None, f'purpose {i}', 'RC', 'Bid', 'Type', 'Ind',
                              'Fund', f'PIN{i}', '07/01/2022', '06/30/2026', rnd.randint(0, 9),
                              1000.0 * i, 1500.0 * i, 700.0 * i, str(fy)))
    con.execute("CREATE TABLE c (contract_id VARCHAR, vendor VARCHAR, purpose VARCHAR, responsibility_center VARCHAR, "
                "award_method VARCHAR, contract_type VARCHAR, industry VARCHAR, funding_source VARCHAR, pin VARCHAR, "
                "start_date VARCHAR, end_date VARCHAR, number_of_releases INTEGER, contract_original_amount DOUBLE, "
                "contract_current_amount DOUBLE, contract_invoiced_amount DOUBLE, fiscal_year VARCHAR)")
    con.executemany("INSERT INTO c VALUES (" + ",".join("?" * 16) + ")", crows)
    con.execute(f"COPY c TO '{base}/nycha_contracts/nycha_contracts.parquet' (FORMAT PARQUET)")
    for fy in (2024, 2025, 2026):
        d = f'{base}/nycha_spending/fiscal_year={fy}'
        os.makedirs(d)
        srows = []
        for k in range(300):
            cid = f'BA{2000000 + rnd.randint(0, 45)}'          # some ids have no contract, some contracts no payment
            doc = None if k % 37 == 0 else f'D{fy}-{k // 2}'    # two lines per document; a few without one
            cat = rnd.choice(['Contracts', 'Payroll', 'Other'])
            spent = None if k % 5 == 0 else round(rnd.uniform(-50, 900), 2)
            srows.append((cid, doc, spent, round(rnd.uniform(1, 999), 2), cat, f'VENDOR {k % 7}',
                          f'{fy - 1}-0{1 + k % 9}-1{k % 9}', 'Cleared', 'p', 'PO', 'No', 'Ind', 'Fund', 'RC', 'Exp'))
        con.execute("CREATE OR REPLACE TABLE s (contract_id VARCHAR, document_id VARCHAR, amount_spent DOUBLE, "
                    "check_amount DOUBLE, spending_category VARCHAR, vendor VARCHAR, issue_date VARCHAR, "
                    "check_status VARCHAR, purpose VARCHAR, purchase_order_type VARCHAR, section_8 VARCHAR, "
                    "industry VARCHAR, funding_source VARCHAR, responsibility_center VARCHAR, expense_category VARCHAR)")
        con.executemany("INSERT INTO s VALUES (" + ",".join("?" * 15) + ")", srows)
        con.execute(f"COPY s TO '{d}/chunk_0001.parquet' (FORMAT PARQUET)")
    con.execute(f"COPY (SELECT 'VENDOR ' || i AS nycha_vendor_name, CASE WHEN i % 2 = 0 THEN 'S' || i END "
                f"AS passport_supplier_id FROM range(7) t(i)) TO '{base}/nycha_vendor_crosswalk.parquet' (FORMAT PARQUET)")
    con.close()


@pytest.fixture
def nycha(tmp_path, monkeypatch):
    from routers import nycha as n
    base = str(tmp_path)
    _lake(base)
    monkeypatch.setattr(n, '_BASE', base)
    monkeypatch.setattr(n, '_available', lambda domain: True)
    monkeypatch.setattr(n, '_spending_available', lambda: True)
    return n


def _old(n, cid):
    """The handler as it stood before #1142's change: three connections, three lake scans."""
    con = n._con()
    src = f"(SELECT * FROM read_parquet({n._file('nycha_contracts')}) WHERE contract_id = ?)"
    row = con.execute(f"WITH c AS ({n._contracts_grain(src)}) SELECT c.* FROM c LIMIT 1", [cid]).fetchone()
    cols = [d[0] for d in con.description]
    con.close()
    if not row:
        return None
    contract = dict(zip(cols, row))
    for k in ("original", "current_amt", "invoiced", "releases"):
        contract[k] = float(contract[k]) if contract.get(k) is not None else 0.0
    vid = n._vendor_crosswalk_id(contract["vendor"]) if contract.get("vendor") else None
    con = n._con()
    lake = f"read_parquet({n._spending_glob()}, hive_partitioning=true)"
    total, cnt, mn, mx = con.execute(
        f"SELECT COALESCE(SUM({n._SPEND}),0), COUNT(DISTINCT document_id), MIN(fiscal_year), MAX(fiscal_year) "
        f"FROM {lake} WHERE contract_id = ?", [cid]).fetchone()
    by_year = con.execute(f"SELECT fiscal_year, COALESCE(SUM({n._SPEND}),0) FROM {lake} WHERE contract_id = ? "
                          f"GROUP BY fiscal_year ORDER BY fiscal_year", [cid]).fetchall()
    plist = con.execute(f"WITH pay AS ({n._SPEND_REC_SELECT} FROM {lake} WHERE contract_id = ? AND document_id IS NOT "
                        f"NULL GROUP BY document_id) SELECT * FROM pay ORDER BY amount DESC NULLS LAST, document_id "
                        f"LIMIT 100", [cid]).fetchall()
    pcols = [d[0] for d in con.description]
    con.close()
    out = []
    for r in plist:
        d = dict(zip(pcols, r))
        d["amount"] = float(d["amount"]) if d.get("amount") is not None else 0.0
        out.append(d)
    return {"available": True, "contract": contract, "vendor_id": vid, "payments": {
        "total": float(total), "count": int(cnt), "min_year": int(mn) if mn is not None else None,
        "max_year": int(mx) if mx is not None else None,
        "by_year": [{"year": int(y), "spending": float(v)} for (y, v) in by_year if y is not None], "list": out}}


def _cents(v):
    """Floats to the cent: one scan sums in a different order than three (4532.4800000000005 vs 4532.48)."""
    if isinstance(v, float):
        return round(v, 2)
    if isinstance(v, dict):
        return {k: _cents(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_cents(x) for x in v]
    return v


def test_every_contract_answer_equals_the_query_it_replaced(nycha):
    n = nycha
    ids = [f'BA{2000000 + i}' for i in list(range(46)) + [90, 91]] + ['NOPE', "BA' OR 1=1 --"]
    seen = {'missing': 0, 'paid': 0, 'unpaid': 0, 'vendor_id': 0}
    for cid in ids:
        got, want = _cents(n._query_nycha_contract(cid)), _cents(_old(n, cid))
        assert got == want, cid
        if got is None:
            seen['missing'] += 1
        else:
            seen['paid' if got['payments']['count'] else 'unpaid'] += 1
            seen['vendor_id'] += bool(got['vendor_id'])
    assert all(seen.values()), f'the fixture must cover every case: {seen}'


def test_the_handler_opens_one_connection(nycha, monkeypatch):
    n = nycha
    opened = []
    real = n._con
    monkeypatch.setattr(n, '_con', lambda: opened.append(1) or real())
    assert n._query_nycha_contract('BA2000003')['payments'] is not None
    assert len(opened) == 1, 'three connections (each loading httpfs) were half of the 1.0-1.4s'


def test_an_unreadable_spending_lake_says_the_payments_failed_and_is_not_cached(nycha, monkeypatch):
    """Review 2026-11-22 C12: the contract reads, the spending lake does not. The payments say
    `read_failed` (the page: "could not be loaded"), never None ("no payments"), and the answer is
    no-store, so the 600s edge cache does not keep it."""
    import asyncio
    import json

    def unreadable():
        nycha._avail_why["nycha_spending"] = "unreadable"
        return False
    monkeypatch.setattr(nycha, '_spending_available', unreadable)
    out = asyncio.run(nycha.nycha_contract('BA2000003'))
    assert out.headers['cache-control'] == 'no-store'
    body = json.loads(out.body)
    assert body['available'] is True and body['payments'] == {'read_failed': True}

    def absent():
        nycha._avail_why["nycha_spending"] = "absent"
        return False
    monkeypatch.setattr(nycha, '_spending_available', absent)
    out = asyncio.run(nycha.nycha_contract('BA2000003'))
    assert isinstance(out, dict) and out['payments'] is None, 'not ingested yet is still "no payments section"'


def test_a_local_lake_loads_no_s3_extension_and_an_s3_one_does(monkeypatch):
    from routers import budget_revenue, nycha
    for m in (nycha, budget_revenue):
        ran = []

        class _Con:
            def execute(self, sql, *a):
                ran.append(sql)
                return self

        monkeypatch.setattr(m.duckdb, 'connect', lambda *a, **k: _Con())
        monkeypatch.setattr(m, '_BASE', '/data')
        m._con()
        assert not any('httpfs' in s for s in ran), m.__name__
        ran.clear()
        monkeypatch.setattr(m, '_BASE', 'https://nyc-databook-spending.s3.amazonaws.com')
        m._con()
        assert any('LOAD httpfs' in s for s in ran), m.__name__
        monkeypatch.undo()
