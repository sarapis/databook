"""build_spending_parquet cuts each fiscal year into chunks from ONE numbering of
its rows, and refuses a partition that is not exactly the source rows (2026-10-09).

The old build ran a separate `ORDER BY payee_name LIMIT/OFFSET` query per chunk;
ties re-sorted between queries, so the payee straddling each chunk boundary was
partly written twice and partly not at all (prod FY2011: 204,854 extra rows, all
in the 11 boundary payees)."""
import csv
import glob

import duckdb
import pytest

import build_spending_parquet as b


def _csv(path, rows):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["payee_name", "check_amount", "fiscal_year", "document_id"])
        w.writeheader()
        w.writerows(rows)


def _read(out, fy):
    return duckdb.sql(f"SELECT payee_name, check_amount, document_id FROM read_parquet('{out}/fiscal_year={fy}/*.parquet')").fetchall()


def test_a_payee_straddling_every_chunk_boundary_is_written_exactly_once(tmp_path, monkeypatch):
    monkeypatch.setattr(b, "CHUNK_ROWS", 7)
    # one payee holds most of the year (like N/A (PRIVACY/SECURITY)), so every boundary cuts it;
    # repeated identical lines are real and must survive as many times as they occur
    rows = [{"payee_name": "N/A", "check_amount": str(i % 5), "fiscal_year": "2011", "document_id": f"D{i}"}
            for i in range(60)]
    rows += [{"payee_name": "N/A", "check_amount": "1", "fiscal_year": "2011", "document_id": "SAME"}] * 4
    rows += [{"payee_name": "ZED", "check_amount": "9", "fiscal_year": "2011", "document_id": "Z"}]
    src = tmp_path / "s.csv"
    _csv(src, rows)
    out = tmp_path / "out"
    counts = b.build(str(src), str(out), expected_rows=len(rows))
    assert counts == {2011: -(-len(rows) // 7)}
    got = sorted(_read(out, 2011))
    want = sorted((r["payee_name"], r["check_amount"], r["document_id"]) for r in rows)
    assert got == want
    sizes = [duckdb.sql(f"SELECT count(*) FROM '{p}'").fetchone()[0]
             for p in sorted(glob.glob(f"{out}/fiscal_year=2011/chunk_*.parquet"))]
    assert sizes[:-1] == [7] * (len(sizes) - 1)


def test_a_rebuild_of_the_same_csv_writes_the_same_chunks(tmp_path, monkeypatch):
    monkeypatch.setattr(b, "CHUNK_ROWS", 5)
    rows = [{"payee_name": "P", "check_amount": str(i % 3), "fiscal_year": "2012", "document_id": f"D{i % 11}"}
            for i in range(40)]
    _csv(tmp_path / "s.csv", rows)
    b.build(str(tmp_path / "s.csv"), str(tmp_path / "a"))
    b.build(str(tmp_path / "s.csv"), str(tmp_path / "b"))
    for pa in sorted(glob.glob(f"{tmp_path}/a/fiscal_year=2012/*.parquet")):
        pb = pa.replace("/a/", "/b/")
        assert duckdb.sql(f"SELECT * FROM '{pa}'").fetchall() == duckdb.sql(f"SELECT * FROM '{pb}'").fetchall()


def test_a_csv_that_reads_back_short_of_the_download_is_refused(tmp_path):
    rows = [{"payee_name": "P", "check_amount": "1", "fiscal_year": "2013", "document_id": f"D{i}"} for i in range(5)]
    _csv(tmp_path / "s.csv", rows)
    with pytest.raises(b.BuildMismatch, match="the download wrote 6"):
        b.build(str(tmp_path / "s.csv"), str(tmp_path / "out"), expected_rows=6)


def test_the_partition_check_catches_a_planted_duplicate_and_removes_the_partition(tmp_path, monkeypatch):
    rows = [{"payee_name": "P", "check_amount": "1", "fiscal_year": "2014", "document_id": f"D{i}"} for i in range(5)]
    _csv(tmp_path / "s.csv", rows)
    real = b.verify_partition

    def plant(con, fy_dir, n):   # a chunk that repeats a row from another chunk, as the old build did
        con.execute(f"COPY (SELECT * EXCLUDE (_rn) FROM fy_rows WHERE _rn = 1) TO '{fy_dir}/chunk_9999.parquet' (FORMAT PARQUET)")
        real(con, fy_dir, n)
    monkeypatch.setattr(b, "verify_partition", plant)
    with pytest.raises(b.BuildMismatch, match="1 extra"):
        b.build(str(tmp_path / "s.csv"), str(tmp_path / "out"))
    assert not (tmp_path / "out" / "fiscal_year=2014").exists()
