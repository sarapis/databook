from __future__ import annotations

"""
Checkbook NYC — NYCHA Spending extractor (type_of_data=Spending_NYCHA).

NYCHA's own payment transactions, published by CheckbookNYC as a parallel
`_NYCHA` feed. Per-payment grain (~2.85M rows/FY, ~41.7M all-time), per-FY
filterable via `fiscal_year`, so it lands as a PARTITIONED Parquet lake
(fiscal_year=<FY>/chunk_*.parquet) like the City spending lake — see
build_nycha_spending_parquet.py + routers/nycha.py.

NYCHA spending has no `agency`/`department`; its axes are `responsibility_center`
(developments + functional units), `funding_source` (federal Section 8 vs City vs
capital), `spending_category`, and the `section_8` flag. The response includes the
fiscal year in the `year` tag.

How a year is fetched (verified slices, 2026-10-09)
---------------------------------------------------
NYCHA's "fiscal year" is the CALENDAR year of the issue date (Checkbook maps
`fiscal_year` to `issue_date_year`; FY2025 runs 2025-01-02 .. 2025-12-30), and the
server orders every response by `-issue_date, -document_id, invoice_number,
invoice_line_number, distribution_line_number`
(NYCComptroller/Checkbook, checkbook_api/src/config/spending_nycha.json). The old
loop paged that order by `records_from` offset for ~150 requests a year, and a
request error mid-year `break`-ed and returned the partial year as a success.

This extractor never relies on an offset across the year. It walks DOWN the
issue_date axis (an `issue_date` range over the calendar year counts exactly what
`fiscal_year` counts: probed 2026-10-09, FY2025 3,028,116 both ways):

  1. ask for `issue_date` in [Jan 1, hi]. If `record_count` fits in one page, keep
     it all and stop;
  2. otherwise the page holds the newest PAGE rows. Let `d` be its oldest date:
     every row dated after `d` is on it, so keep those and continue with `hi = d`;
     the next `record_count` must equal this one minus the rows kept;
  3. when ONE date fills the whole page (the 1st of each month carries ~200k
     Section 8 rows), that date is cut into `check_amount` ranges at quantiles of
     the page's amounts, each range fetched in ONE request; a range still over a
     page is cut again from its own rows, and a single amount over a page (not
     seen: the largest date x amount group is ~15k) is paged on its own. The
     ranges' counts must add up to the date's.

Then: rows written = the year's count, re-read at the end with the `fiscal_year`
criterion (catches a reload mid-fetch, and proves the issue_date range is the
year); no full row may sit in two slices. Any failure raises SpendingIncomplete
and nothing is written, so the builder exits 1 and oce-refresh-nycha.sh keeps the
live partition. Responses are parsed and slices de-duplicated by the City
extractor's own functions (extractors/checkbook_spending.py, #712).
"""

import csv
import datetime
import math
import os
import time
from decimal import Decimal

import requests

from extractors import checkbook_post, records_pages, get_current_fiscal_year, upload_to_s3
from extractors.checkbook_spending import (
    CENT, SLICE_COL, SpendingIncomplete, cross_slice_duplicates, parse_response,
)
from modules.errfmt import exc_str

API_URL = "https://www.checkbooknyc.com/api"
FILE_NAME = "nycha_spending_data.csv"
MAX_RECORDS_PER_REQUEST = int(os.environ.get("CHECKBOOK_MAX_RECORDS", "20000"))
# Seconds between requests (Checkbook's WAF has IP-blocked the box before).
REQUEST_SPACING_S = float(os.environ.get("CHECKBOOK_SPENDING_SPACING", "2"))
# An amount range is cut so each part should hold about this share of a page.
_FILL = 0.75

# Every response column we keep (verified against the live Spending_NYCHA feed
# 2026-07). Requested explicitly so the CSV schema is stable.
RESPONSE_COLUMNS = [
    "year", "issue_date", "document_id", "section_8", "purchase_order_type",
    "contract_id", "release_number", "invoice_number", "check_status",
    "check_amount", "amount_spent", "vendor", "purpose", "spending_category",
    "industry", "funding_source", "responsibility_center", "expense_category",
    "program", "project",
]
_RESPONSE_COLUMNS_XML = (
    "<response_columns>"
    + "".join(f"<column>{c}</column>" for c in RESPONSE_COLUMNS)
    + "</response_columns>"
)


def _range(name: str, start=None, end=None) -> str:
    return (f"<criteria><name>{name}</name><type>range</type>"
            + (f"<start>{start}</start>" if start is not None else "")
            + (f"<end>{end}</end>" if end is not None else "")
            + "</criteria>")


def build_payload(max_records: int, records_from: int = 1, year: str | None = None,
                  d_lo: str | None = None, d_hi: str | None = None,
                  a_lo: Decimal | None = None, a_hi: Decimal | None = None) -> str:
    """One Spending_NYCHA request: `fiscal_year` (count re-read only) OR an
    issue_date range (Checkbook takes one or the other), plus an optional
    check_amount range (BETWEEN, or >= / <= with one bound)."""
    if year is not None:
        crit = f"<criteria><name>fiscal_year</name><type>value</type><value>{year}</value></criteria>"
    else:
        crit = _range("issue_date", d_lo, d_hi)
    if a_lo is not None or a_hi is not None:
        crit += _range("check_amount", a_lo, a_hi)
    return f"""<request>
    <type_of_data>Spending_NYCHA</type_of_data>
    <records_from>{records_from}</records_from>
    <max_records>{max_records}</max_records>
    <search_criteria>{crit}</search_criteria>
    {_RESPONSE_COLUMNS_XML}
</request>"""


def _amount(row: dict) -> Decimal:
    try:
        return Decimal(row.get("check_amount") or "")
    except Exception:
        raise SpendingIncomplete(f"unparseable check_amount {row.get('check_amount')!r}")


def _date(row: dict) -> str:
    d = row.get("issue_date") or ""
    try:
        datetime.date.fromisoformat(d)
    except ValueError:
        raise SpendingIncomplete(f"unparseable issue_date {d!r}")
    return d


def _day_before(d: str) -> str:
    return (datetime.date.fromisoformat(d) - datetime.timedelta(days=1)).isoformat()


def _inside(a: Decimal, lo: Decimal | None, hi: Decimal | None) -> bool:
    return (lo is None or a >= lo) and (hi is None or a <= hi)


def _cuts(amounts: list[Decimal], parts: int) -> list[Decimal]:
    """Cut points at quantiles of `amounts` (each the top of a part), never the
    largest value, so every part is strictly narrower than the range it cuts."""
    vals = sorted(amounts)
    top = vals[-1]
    picks = {vals[len(vals) * j // parts] for j in range(1, parts)}
    cuts = sorted(v for v in picks if v < top)
    # the top value dominates the sample: cut just below it, or the range never narrows
    return cuts or [max(v for v in vals if v < top)]


def fetch_year_slices(year: str, post, page_size: int, spacing: float = 0.0,
                      dry_run: bool = False):
    """Yield (slice dict, rows) for one NYCHA year, verified as the module
    docstring describes. `post(payload) -> bytes` performs one request. The slice
    dict is {"index", "d_lo", "d_hi", "a_lo", "a_hi", "rows", "requests"}."""
    sleep = (lambda: time.sleep(spacing)) if spacing else (lambda: None)
    n_requests = 0
    index = 0

    def ask(**kw):
        nonlocal n_requests
        if n_requests:
            sleep()
        n_requests += 1
        return parse_response(post(build_payload(**kw)))

    def emit(rows, n_req, d_lo, d_hi, a_lo=None, a_hi=None):
        nonlocal index
        index += 1
        return {"index": index, "d_lo": d_lo, "d_hi": d_hi, "a_lo": a_lo, "a_hi": a_hi,
                "rows": len(rows), "requests": n_req}, rows

    def one_amount(d, a):
        """Every row of date `d` at exactly amount `a`, paged by offset; the count must hold."""
        got, rc0, offset, n_req = [], None, 1, 0
        while True:
            rc, rows = ask(max_records=page_size, records_from=offset, d_lo=d, d_hi=d, a_lo=a, a_hi=a)
            n_req += 1
            if rc0 is None:
                rc0 = rc
            elif rc != rc0:
                raise SpendingIncomplete(f"{d} check_amount = {a}: count moved {rc0:,} -> {rc:,} mid-page")
            if any(_date(r) != d or _amount(r) != a for r in rows):
                raise SpendingIncomplete(f"{d} check_amount = {a}: a row outside the request")
            got.extend(rows)
            if len(got) >= rc0 or not rows:
                break
            offset += page_size
        if len(got) != rc0:
            raise SpendingIncomplete(f"{d} check_amount = {a}: {len(got):,} rows of {rc0:,} counted")
        return emit(got, n_req, d, d, a, a)

    def amount_range(d, lo, hi, n, sample):
        """Split date `d`'s amounts in [lo, hi] (n rows, more than a page) using
        `sample` (rows of that range); yield every part, each verified."""
        amounts = [_amount(r) for r in sample]
        if len(set(amounts)) == 1:
            v = amounts[0]
            bounds = [(lo, v - CENT), (v, v), (v + CENT, hi)]
            bounds = [(a, b) for a, b in bounds
                      if not (a is not None and b is not None and a > b)
                      and not (b is not None and lo is not None and b < lo)
                      and not (a is not None and hi is not None and a > hi)]
        else:
            cuts = _cuts(amounts, max(2, math.ceil(n / (page_size * _FILL))))
            edges = [lo] + [c + CENT for c in cuts]
            bounds = list(zip(edges, cuts + [hi]))
        total = 0
        for a, b in bounds:
            if a is not None and a == b:
                sl = one_amount(d, a)
                total += sl[0]["rows"]
                yield sl
                continue
            rc, rows = ask(max_records=page_size, d_lo=d, d_hi=d, a_lo=a, a_hi=b)
            if any(_date(r) != d or not _inside(_amount(r), a, b) for r in rows):
                raise SpendingIncomplete(f"{d} check_amount {a}..{b}: a row outside the request")
            if rc <= page_size:
                if len(rows) != rc:
                    raise SpendingIncomplete(f"{d} check_amount {a}..{b}: {len(rows):,} rows of {rc:,} counted")
                total += rc
                yield emit(rows, 1, d, d, a, b)
            else:
                for sl in amount_range(d, a, b, rc, rows):
                    total += sl[0]["rows"]
                    yield sl
        if total != n:
            raise SpendingIncomplete(f"{d} check_amount {lo}..{hi}: parts hold {total:,} rows, Checkbook counts {n:,}")

    lo_d, hi_d = f"{year}-01-01", f"{year}-12-31"
    year_count, expected, written = None, None, 0
    while True:
        rc, rows = ask(max_records=page_size, d_lo=lo_d, d_hi=hi_d)
        where = f"NYCHA {year} issue_date {lo_d}..{hi_d}"
        if year_count is None:
            year_count = rc
        if expected is not None and rc != expected:
            raise SpendingIncomplete(f"{where}: Checkbook counts {rc:,}, the slices above leave {expected:,}")
        prev = None
        for r in rows:
            d = _date(r)
            if not lo_d <= d <= hi_d:
                raise SpendingIncomplete(f"{where}: issue_date {d} outside the request")
            if prev is not None and d > prev:
                raise SpendingIncomplete(f"{where}: rows not sorted by issue_date descending ({prev} then {d})")
            prev = d
        if rc <= page_size or dry_run:
            if not dry_run and len(rows) != rc:
                raise SpendingIncomplete(f"{where}: {len(rows):,} rows returned of {rc:,} counted")
            written += len(rows)
            yield emit(rows, 1, lo_d, hi_d)
            break
        if len(rows) != page_size:
            raise SpendingIncomplete(f"{where}: a short page ({len(rows):,} of {page_size:,}) with {rc:,} counted")
        d_min = _date(rows[-1])
        keep = [r for r in rows if _date(r) > d_min]
        if keep:
            written += len(keep)
            yield emit(keep, 1, d_min, hi_d)
            expected, hi_d = rc - len(keep), d_min
            continue
        # One date fills the whole page: count it, then cut it by amount.
        d_count, _ = ask(max_records=1, d_lo=d_min, d_hi=d_min)
        for sl in amount_range(d_min, None, None, d_count, rows):
            written += sl[0]["rows"]
            yield sl
        expected, hi_d = rc - d_count, _day_before(d_min)
        if hi_d < lo_d:
            if expected:
                raise SpendingIncomplete(f"NYCHA {year}: {expected:,} rows left below {lo_d}")
            break

    if dry_run:
        return
    if written != year_count:
        raise SpendingIncomplete(f"NYCHA {year}: wrote {written:,} rows, Checkbook counts {year_count:,}")
    sleep()
    final_rc, _ = parse_response(post(build_payload(max_records=1, year=year)))
    if final_rc != year_count:
        raise SpendingIncomplete(f"NYCHA {year}: fiscal_year counts {final_rc:,}, the issue_date walk "
                                 f"{year_count:,} (a reload mid-fetch?); refetch")


@records_pages("nycha_spending")
def download_spending_nycha(year: str = None, dry_run: bool = False,
                            output_file: str | None = None) -> tuple[str | None, int]:
    """Download NYCHA spending transactions for a year. Returns (csv_path|None, count).
    Raises SpendingIncomplete (and leaves no CSV) if the year does not reconcile."""
    if year is None:
        year = str(get_current_fiscal_year())
    output_file = output_file or f"/tmp/{FILE_NAME}"
    print(f"[nycha-spending] Starting download ({year}, verified slices of <= {MAX_RECORDS_PER_REQUEST:,})...")

    def post(payload: str) -> bytes:
        return checkbook_post(payload, timeout=180, label="nycha-spending").content

    total, slices, n_req, ok = 0, 0, 0, False
    try:
        with open(output_file, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=RESPONSE_COLUMNS + [SLICE_COL], extrasaction="raise")
            writer.writeheader()
            for sl, rows in fetch_year_slices(year, post, MAX_RECORDS_PER_REQUEST,
                                              spacing=REQUEST_SPACING_S, dry_run=dry_run):
                slices += 1
                n_req += sl["requests"]
                for row in rows:
                    unknown = set(row) - set(RESPONSE_COLUMNS)
                    if unknown:
                        raise SpendingIncomplete(f"unexpected response columns {sorted(unknown)}")
                    writer.writerow({**row, SLICE_COL: sl["index"]})
                total += len(rows)
                if slices % 10 == 0:
                    print(f"[nycha-spending] {year}: {slices} slices, {total:,} rows")
        if not dry_run:
            dups = cross_slice_duplicates(output_file)
            if dups:
                raise SpendingIncomplete(f"NYCHA {year}: {dups:,} full rows appear in more than one slice")
        ok = True
    except requests.exceptions.RequestException as e:
        raise SpendingIncomplete(f"NYCHA {year}: request failed after retries: {exc_str(e)}") from e
    finally:
        if not ok and os.path.exists(output_file):
            os.remove(output_file)

    print(f"[nycha-spending] Download complete: {year} {total:,} rows in {slices} slices")
    if total == 0:
        os.remove(output_file)
        return None, 0
    return output_file, total


async def run(dry_run: bool = False) -> dict:
    """Scheduler entrypoint — download current FY, upload to S3."""
    year = str(get_current_fiscal_year())
    try:
        csv_path, count = download_spending_nycha(year=year, dry_run=dry_run)
    except SpendingIncomplete as e:
        return {"status": "fail", "error": str(e), "rows": 0}
    if not csv_path or count == 0:
        return {"status": "fail", "error": "No records downloaded", "rows": 0}
    if dry_run:
        return {"status": "success", "rows": count, "dry_run": True}
    url = upload_to_s3(csv_path, FILE_NAME)
    if os.path.exists(csv_path):
        os.remove(csv_path)
    return {"status": "success", "rows": count, "s3_url": url} if url \
        else {"status": "fail", "error": "S3 upload failed", "rows": count}


if __name__ == "__main__":
    import argparse
    import sys
    ap = argparse.ArgumentParser(description="Download Checkbook NYC NYCHA Spending")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--year", type=str, default=None)
    ap.add_argument("--out", type=str, default=None, help="CSV path (default /tmp/nycha_spending_data.csv)")
    args = ap.parse_args()
    try:
        _, n = download_spending_nycha(year=args.year, dry_run=args.dry_run, output_file=args.out)
    except SpendingIncomplete as e:
        print(f"[nycha-spending] FAILED, nothing written: {exc_str(e)}")
        sys.exit(1)
    sys.exit(0 if n else 1)
