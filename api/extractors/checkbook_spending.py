from __future__ import annotations

"""
Checkbook NYC Spending Extractor — downloads spending transactions via XML API.

How a fiscal year is fetched (keyset slicing, 2026-10-09)
--------------------------------------------------------
Checkbook's Spending API takes no sort element in the request; the server orders
every response by its configured `sortColumn`, `-check_amount, -disbursement_line_item_id`
(NYCComptroller/Checkbook, checkbook_api/src/config/spending.json). The old loop
paged that order with `records_from` offsets, so its correctness rested on the
server re-running the same query identically 170 times while the data underneath
could be reloaded.

This extractor never relies on an offset across the year. It walks the year DOWN
the amount axis in disjoint `check_amount` slices, each fetched in one request:

  1. ask for the year with `check_amount <= hi` (no bound the first time);
  2. the response's `record_count` says how many rows that range holds. If they
     all fit in one page, keep them and stop;
  3. otherwise the page holds the top PAGE rows by amount. Let `a` be the smallest
     amount on it. Every row with amount > `a` is on this page (the server sorts
     by amount), so keep exactly those and continue with `check_amount <= a`.
     The next response's `record_count` must equal this one's minus the rows kept:
     the per-slice completeness check comes free with the next request;
  4. if ONE amount fills a whole page (a tie larger than the page), that exact
     amount is paged on its own (`start = end = a`); within one amount the server
     orders by line-item id. Its pages must add up to its `record_count`.

Then: the rows written must equal the year's `record_count`, which is re-read at
the end so a reload mid-fetch is caught; no full row may appear in two slices;
and every row's amount must lie inside the slice it came from. Any failure raises
SpendingIncomplete and NOTHING is written (the CSV is removed), so the builder
exits non-zero and oce-refresh.sh keeps the live partition.

The API has no total-amount element, so the check is on counts (per slice and
per year); the sum is computed and logged for comparison with other sources.
"""

import csv
import os
import time
import xml.etree.ElementTree as ET
from decimal import Decimal, InvalidOperation

import requests

from extractors import (
    S3_BUCKET, S3_PREFIX, checkbook_post, clean_text, records_pages,
    get_current_fiscal_year, upload_to_s3,
)
from modules.errfmt import exc_str

# Checkbook NYC XML API
API_URL = "https://www.checkbooknyc.com/api"
FILE_NAME = "spending_data.csv"
# Checkbook honours up to 20,000 rows/request for Spending (50,000 is rejected).
# Env-overridable so ops can dial it back if Checkbook ever tightens the cap.
MAX_RECORDS_PER_REQUEST = int(os.environ.get("CHECKBOOK_MAX_RECORDS", "20000"))
# Seconds between requests. Checkbook's WAF has IP-blocked the box before
# (2026-07-26 -> 08-03): keep the pace gentle.
REQUEST_SPACING_S = float(os.environ.get("CHECKBOOK_SPENDING_SPACING", "2"))
# The column holding each row's slice in the CSV (the builder keeps only its own
# column list, so this never reaches the lake).
SLICE_COL = "_slice"
CENT = Decimal("0.01")

# Explicitly request every spending column we depend on, so the CSV schema is
# stable regardless of Checkbook's default response set. Includes the M/WBE
# (mwbe_category / woman_owned_business / emerging_business) and document-level
# fields that build_spending_parquet.py keeps for the v2 Parquet. Verified against
# the live API 2026-07 — these are the tags a Spending <transaction> returns.
RESPONSE_COLUMNS = [
    "agency", "payee_name", "check_amount", "fiscal_year", "issue_date",
    "industry", "spending_category", "contract_id", "department",
    "expense_category", "budget_code", "sub_vendor", "associated_prime_vendor",
    "mwbe_category", "woman_owned_business", "emerging_business",
    "capital_project", "mocs_registered", "contract_purpose",
    "document_id", "sub_contract_reference_id",
]

_RESPONSE_COLUMNS_XML = (
    "<response_columns>"
    + "".join(f"<column>{c}</column>" for c in RESPONSE_COLUMNS)
    + "</response_columns>"
)


class SpendingIncomplete(RuntimeError):
    """The fetched year does not reconcile with Checkbook's own counts: write nothing."""


def build_payload(year: str, max_records: int, records_from: int = 1,
                  start: Decimal | None = None, end: Decimal | None = None) -> str:
    """One Spending request: the fiscal year, optionally a check_amount range
    (Checkbook applies BETWEEN, or >= / <= when one bound is omitted)."""
    amount = ""
    if start is not None or end is not None:
        amount = ("<criteria><name>check_amount</name><type>range</type>"
                  + (f"<start>{start}</start>" if start is not None else "")
                  + (f"<end>{end}</end>" if end is not None else "")
                  + "</criteria>")
    return f"""<request>
    <type_of_data>Spending</type_of_data>
    <records_from>{records_from}</records_from>
    <max_records>{max_records}</max_records>
    <search_criteria>
        <criteria>
            <name>fiscal_year</name>
            <type>value</type>
            <value>{year}</value>
        </criteria>{amount}
    </search_criteria>
    {_RESPONSE_COLUMNS_XML}
</request>"""


def parse_response(content: bytes) -> tuple[int, list[dict]]:
    """(record_count, rows) from one response; raises SpendingIncomplete on an
    error response or a missing record_count (never guess a page's size)."""
    root = ET.fromstring(content)
    result = root.findtext(".//status/result")
    if result is not None and result.strip().lower() != "success":
        msg = " ".join((e.text or "").strip() for e in root.iter() if e.tag in ("description", "message"))
        raise SpendingIncomplete(f"Checkbook answered {result!r}: {msg[:300]}")
    rc = root.findtext(".//record_count")
    if rc is None or not rc.strip().isdigit():
        raise SpendingIncomplete("response carries no record_count")
    rows = [{child.tag: clean_text(child.text) for child in txn} for txn in root.findall(".//transaction")]
    return int(rc), rows


def _amount(row: dict) -> Decimal:
    try:
        return Decimal(row.get("check_amount") or "")
    except InvalidOperation:
        raise SpendingIncomplete(f"unparseable check_amount {row.get('check_amount')!r}")


def _check_sorted(rows: list[dict], hi: Decimal | None, what: str) -> None:
    """The keyset walk is only sound if the server sorts by amount, descending,
    and honours the bound. Verify it on every page rather than trusting a config."""
    prev = None
    for r in rows:
        a = _amount(r)
        if hi is not None and a > hi:
            raise SpendingIncomplete(f"{what}: amount {a} above the requested bound {hi}")
        if prev is not None and a > prev:
            raise SpendingIncomplete(f"{what}: rows not sorted by amount descending ({prev} then {a})")
        prev = a


def fetch_year_slices(year: str, post, page_size: int, spacing: float = 0.0,
                      dry_run: bool = False):
    """Yield (slice dict, rows) for one fiscal year, slice by slice, verifying each
    against Checkbook's counts as described in the module docstring.

    `post(payload) -> bytes` performs one request. The slice dict is
    {"index", "lo", "hi", "lo_inclusive", "rows", "requests"}: amounts in
    (lo, hi] (or [lo, hi] when lo_inclusive); lo None = unbounded below, hi None = above."""
    sleep = (lambda: time.sleep(spacing)) if spacing else (lambda: None)
    n_requests = 0

    def ask(**kw):
        nonlocal n_requests
        if n_requests:
            sleep()
        n_requests += 1
        return parse_response(post(build_payload(year, **kw)))

    year_count = None
    hi: Decimal | None = None
    expected: int | None = None     # what the next range's record_count must be
    written = 0
    index = 0
    while True:
        rc, rows = ask(max_records=page_size, end=hi)
        if year_count is None:
            year_count = rc
        where = f"FY{year} check_amount <= {hi if hi is not None else 'any'}"
        if expected is not None and rc != expected:
            raise SpendingIncomplete(f"{where}: Checkbook counts {rc:,}, the slices above leave {expected:,}")
        _check_sorted(rows, hi, where)
        if rc <= page_size or dry_run:
            if not dry_run and len(rows) != rc:
                raise SpendingIncomplete(f"{where}: {len(rows):,} rows returned of {rc:,} counted")
            index += 1
            written += len(rows)
            yield {"index": index, "lo": None, "hi": hi, "lo_inclusive": True,
                   "rows": len(rows), "requests": 1}, rows
            break
        if len(rows) != page_size:
            raise SpendingIncomplete(f"{where}: a short page ({len(rows):,} of {page_size:,}) with {rc:,} counted")
        a_min = _amount(rows[-1])
        keep = [r for r in rows if _amount(r) > a_min]
        if keep:
            index += 1
            written += len(keep)
            yield {"index": index, "lo": a_min, "hi": hi, "lo_inclusive": False,
                   "rows": len(keep), "requests": 1}, keep
            expected, hi = rc - len(keep), a_min
            continue
        # One amount fills the whole page: page that exact amount on its own.
        tie_rows, tie_rc, offset, tie_requests = [], None, 1, 0
        while True:
            trc, trows = ask(max_records=page_size, records_from=offset, start=a_min, end=a_min)
            tie_requests += 1
            if tie_rc is None:
                tie_rc = trc
            elif trc != tie_rc:
                raise SpendingIncomplete(f"FY{year} check_amount = {a_min}: count moved {tie_rc:,} -> {trc:,} mid-tie")
            if any(_amount(r) != a_min for r in trows):
                raise SpendingIncomplete(f"FY{year} check_amount = {a_min}: a row of another amount")
            tie_rows.extend(trows)
            if len(tie_rows) >= tie_rc or not trows:
                break
            offset += page_size
        if len(tie_rows) != tie_rc:
            raise SpendingIncomplete(f"FY{year} check_amount = {a_min}: {len(tie_rows):,} rows of {tie_rc:,} counted")
        index += 1
        written += len(tie_rows)
        yield {"index": index, "lo": a_min, "hi": a_min, "lo_inclusive": True,
               "rows": len(tie_rows), "requests": tie_requests}, tie_rows
        # Amounts are cents: everything below this amount is <= a_min - 0.01. The
        # next record_count check proves it (a sub-cent amount would break the sum).
        expected, hi = rc - tie_rc, a_min - CENT

    if dry_run:
        return
    if written != year_count:
        raise SpendingIncomplete(f"FY{year}: wrote {written:,} rows, Checkbook counts {year_count:,}")
    sleep()
    final_rc, _ = parse_response(post(build_payload(year, max_records=1)))
    if final_rc != year_count:
        raise SpendingIncomplete(f"FY{year}: Checkbook's count moved during the fetch "
                                 f"({year_count:,} -> {final_rc:,}); refetch")


def cross_slice_duplicates(csv_path: str) -> int:
    """Rows (full row, every column but the slice) that appear in more than one
    slice. Disjoint amount slices make this impossible, so any is a defect.
    Identical rows WITHIN one slice are kept: Checkbook does publish repeated lines."""
    import duckdb
    con = duckdb.connect()
    cols = [r[0] for r in con.execute(
        f"DESCRIBE SELECT * FROM read_csv('{csv_path}', header=true, all_varchar=true)").fetchall()]
    key = ", ".join(f'"{c}"' for c in cols if c != SLICE_COL)
    n = con.execute(
        f"SELECT count(*) FROM (SELECT {key} FROM read_csv('{csv_path}', header=true, all_varchar=true) "
        f"GROUP BY ALL HAVING count(DISTINCT \"{SLICE_COL}\") > 1)").fetchone()[0]
    con.close()
    return int(n)


@records_pages("spending")
def download_spending(year: str = None, dry_run: bool = False,
                      output_file: str | None = None) -> tuple[str | None, int]:
    """
    Download Checkbook NYC spending transactions for a given fiscal year.

    Args:
        year: Fiscal year to download. Defaults to current NYC fiscal year.
        dry_run: If True, download only one page and skip S3 upload.
        output_file: CSV path (default /tmp/<FILE_NAME>).

    Returns:
        Tuple of (local CSV path or None, record count).

    Raises:
        SpendingIncomplete: the year does not reconcile with Checkbook; no CSV is left.
    """
    if year is None:
        year = str(get_current_fiscal_year())
    output_file = output_file or f"/tmp/{FILE_NAME}"

    print(f"[spending] Starting download (FY {year}, keyset slices of <= {MAX_RECORDS_PER_REQUEST:,})...")

    def post(payload: str) -> bytes:
        return checkbook_post(payload, timeout=180, label="spending").content

    total_records, total_amount, slices, requests_made = 0, Decimal(0), 0, 0
    ok = False
    try:
        with open(output_file, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=RESPONSE_COLUMNS + [SLICE_COL], extrasaction="raise")
            writer.writeheader()
            for sl, rows in fetch_year_slices(year, post, MAX_RECORDS_PER_REQUEST,
                                              spacing=REQUEST_SPACING_S, dry_run=dry_run):
                slices += 1
                requests_made += sl["requests"]
                for row in rows:
                    unknown = set(row) - set(RESPONSE_COLUMNS)
                    if unknown:
                        raise SpendingIncomplete(f"unexpected response columns {sorted(unknown)}")
                    total_amount += _amount(row)
                    writer.writerow({**row, SLICE_COL: sl["index"]})
                total_records += len(rows)
                if slices % 10 == 0:
                    print(f"[spending] FY{year}: {slices} slices, {total_records:,} rows")
        if not dry_run:
            dups = cross_slice_duplicates(output_file)
            if dups:
                raise SpendingIncomplete(f"FY{year}: {dups:,} full rows appear in more than one slice")
        ok = True
    except requests.exceptions.RequestException as e:
        raise SpendingIncomplete(f"FY{year}: request failed after retries: {exc_str(e)}") from e
    finally:
        if not ok and os.path.exists(output_file):
            os.remove(output_file)

    print(f"[spending] Download complete: FY{year} {total_records:,} rows in {slices} slices "
          f"({requests_made + (0 if dry_run else 1)} requests), check_amount sum {total_amount}")

    if total_records == 0:
        if os.path.exists(output_file):
            os.remove(output_file)
        return None, 0

    return output_file, total_records


async def run(dry_run: bool = False) -> dict:
    """
    Entry point for the data scheduler.

    Downloads spending data, uploads to S3, returns result dict.
    """
    year = str(get_current_fiscal_year())
    try:
        csv_path, count = download_spending(year=year, dry_run=dry_run)
    except SpendingIncomplete as e:
        return {"status": "fail", "error": str(e), "rows": 0}

    if not csv_path or count == 0:
        return {"status": "fail", "error": "No records downloaded", "rows": 0}

    if dry_run:
        return {"status": "success", "rows": count, "dry_run": True}

    url = upload_to_s3(csv_path, FILE_NAME)

    # Clean up temp file
    if os.path.exists(csv_path):
        os.remove(csv_path)

    if url:
        return {"status": "success", "rows": count, "s3_url": url}
    return {"status": "fail", "error": "S3 upload failed", "rows": count}


if __name__ == "__main__":
    import argparse
    import sys

    parser = argparse.ArgumentParser(description="Download Checkbook NYC Spending")
    parser.add_argument("--dry-run", action="store_true",
                        help="Download one page only, skip S3")
    parser.add_argument("--year", type=str, default=None,
                        help=f"Fiscal year (default: {get_current_fiscal_year()})")
    parser.add_argument("--out", type=str, default=None, help="CSV path (default /tmp/spending_data.csv)")
    args = parser.parse_args()

    try:
        path, n = download_spending(year=args.year, dry_run=args.dry_run, output_file=args.out)
    except SpendingIncomplete as e:
        print(f"[spending] FAILED, nothing written: {exc_str(e)}")
        sys.exit(1)
    sys.exit(0 if n else 1)
