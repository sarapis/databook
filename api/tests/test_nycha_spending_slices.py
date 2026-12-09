"""The NYCHA Spending extractor fetches a year in verified slices: down the issue_date
axis, and a date bigger than a page cut into check_amount ranges (2026-10-09).

The fake answers the way Checkbook's Spending_NYCHA does (NYCComptroller/Checkbook,
checkbook_api config/spending_nycha.json): rows sorted by `-issue_date, -document_id,
invoice_number, invoice_line_number, distribution_line_number`; `fiscal_year` is the
issue date's calendar year; a range criterion is BETWEEN (or >= / <= with one bound);
`record_count` counts the whole match. The old extractor paged by offset across the
year and returned a partial year as a success on a request error."""
import random
import re
from decimal import Decimal

import pytest

from extractors import checkbook_spending_nycha as ny
from extractors.checkbook_spending import SpendingIncomplete


def _row(i, date, amount, doc=None):
    return {"line": i, "year": date[:4], "issue_date": date, "document_id": doc or f"D{i:06d}",
            "check_amount": f"{Decimal(amount):.2f}", "vendor": "V"}


class FakeNycha:
    def __init__(self, rows, reload_after=None):
        self.rows = rows
        self.requests = []
        self.reload_after = reload_after    # (n requests, row to add): data changes mid-fetch

    def _ranges(self, payload, name):
        m = re.search(rf"<name>{name}</name><type>range</type>(?:<start>([^<]+)</start>)?(?:<end>([^<]+)</end>)?", payload)
        return (m.group(1), m.group(2)) if m else None

    def __call__(self, payload):
        self.requests.append(payload)
        if self.reload_after and len(self.requests) == self.reload_after[0]:
            self.rows = self.rows + [self.reload_after[1]]
        frm = int(re.search(r"<records_from>(\d+)</records_from>", payload).group(1))
        mx = int(re.search(r"<max_records>(\d+)</max_records>", payload).group(1))
        out = self.rows
        fy = re.search(r"<name>fiscal_year</name><type>value</type><value>(\d+)</value>", payload)
        if fy:
            out = [r for r in out if r["issue_date"][:4] == fy.group(1)]
        d = self._ranges(payload, "issue_date")
        if d:
            out = [r for r in out if (d[0] is None or r["issue_date"] >= d[0]) and (d[1] is None or r["issue_date"] <= d[1])]
        a = self._ranges(payload, "check_amount")
        if a:
            out = [r for r in out if (a[0] is None or Decimal(r["check_amount"]) >= Decimal(a[0]))
                   and (a[1] is None or Decimal(r["check_amount"]) <= Decimal(a[1]))]
        # -issue_date, -document_id, then the line: Python sorts stably, so sort by the minor key first
        out = sorted(out, key=lambda r: r["line"])
        out = sorted(out, key=lambda r: r["document_id"], reverse=True)
        out = sorted(out, key=lambda r: r["issue_date"], reverse=True)
        page = out[frm - 1: frm - 1 + mx]
        tx = "".join("<transaction>" + "".join(f"<{k}>{v}</{k}>" for k, v in r.items() if k != "line")
                     + "</transaction>" for r in page)
        return (f"<response><status><result>success</result></status><result_records>"
                f"<record_count>{len(out)}</record_count><nycha_spending_transactions>{tx}"
                f"</nycha_spending_transactions></result_records></response>").encode()


def _year(n_small=120, big_days=("2025-04-01", "2025-06-02"), big=90, seed=5):
    """Small dates spread over the year, plus 'the 1st of the month' dates far over a
    page, with repeated amounts and negatives, like the real feed."""
    rnd = random.Random(seed)
    rows, i = [], 0
    for _ in range(n_small):
        rows.append(_row(i, f"2025-{rnd.randint(1, 12):02d}-{rnd.randint(1, 28):02d}",
                         rnd.choice(["-12.50", "0.00", "100.00", f"{rnd.randint(1, 900000) / 100:.2f}"])))
        i += 1
    for d in big_days:
        for _ in range(big):
            rows.append(_row(i, d, rnd.choice(["-2397.00", "1618.20", "1618.20", "2397.00", f"{rnd.randint(1, 500000) / 100:.2f}"])))
            i += 1
    return rows


def _fetch(fake, page=10, year="2025"):
    return list(ny.fetch_year_slices(year, fake, page))


def _ids(rows):
    return sorted((r["document_id"], r["check_amount"], r["issue_date"]) for r in rows)


def test_a_year_with_dates_far_over_a_page_is_fetched_whole_and_once():
    rows = _year()
    got = _fetch(FakeNycha(rows))
    assert _ids(r for _, rs in got for r in rs) == _ids(rows), "every row exactly once: no gap, no overlap"
    assert any(sl["a_lo"] is not None or sl["a_hi"] is not None for sl, _ in got), "the big dates were cut by amount"
    for sl, rs in got:   # each slice holds only rows inside its own bounds
        for r in rs:
            assert sl["d_lo"] <= r["issue_date"] <= sl["d_hi"]
            a = Decimal(r["check_amount"])
            assert (sl["a_lo"] is None or a >= sl["a_lo"]) and (sl["a_hi"] is None or a <= sl["a_hi"])


def test_no_request_pages_by_offset_unless_one_amount_on_one_date_overflows_a_page():
    fake = FakeNycha(_year())
    _fetch(fake)
    paged = [p for p in fake.requests if "<records_from>1</records_from>" not in p]
    assert paged, "the fixture's 1618.20 on 2025-04-01 overflows a page of 10"
    for p in paged:   # an offset is only ever used inside ONE date and ONE amount
        d = re.search(r"<name>issue_date</name><type>range</type><start>([^<]+)</start><end>([^<]+)</end>", p)
        a = re.search(r"<name>check_amount</name><type>range</type><start>([^<]+)</start><end>([^<]+)</end>", p)
        assert d and d.group(1) == d.group(2) and a and a.group(1) == a.group(2)


def test_one_amount_on_one_date_bigger_than_a_page_is_paged_on_its_own_and_counted():
    rows = _year(n_small=20, big_days=()) + [_row(10_000 + k, "2025-05-01", "1618.20") for k in range(23)]
    fake = FakeNycha(rows)
    got = _fetch(fake, page=10)
    assert _ids(r for _, rs in got for r in rs) == _ids(rows)
    assert any("<records_from>11</records_from>" in p for p in fake.requests)


def test_a_dominant_top_amount_still_narrows_the_range():
    # the sample is all one value but the top: quantile cuts would all land on it
    rows = [_row(k, "2025-03-03", "5.00") for k in range(9)] + [_row(100, "2025-03-03", "1.00")] \
        + [_row(200 + k, "2025-03-03", "5.00") for k in range(9)]
    got = _fetch(FakeNycha(rows), page=10)
    assert _ids(r for _, rs in got for r in rs) == _ids(rows)


def test_rows_identical_in_every_column_are_kept_as_often_as_published():
    rows = _year(n_small=30, big_days=("2025-02-01",), big=25)
    rows += [dict(_row(50_000 + k, "2025-02-01", "77.00", doc="SAME")) for k in range(3)]
    got = _fetch(FakeNycha(rows))
    assert sum(1 for _, rs in got for r in rs if r["document_id"] == "SAME") == 3


def test_a_reload_mid_fetch_refuses_the_year():
    rows = _year()
    fake = FakeNycha(rows, reload_after=(4, _row(99_999, "2025-01-15", "5.00")))
    with pytest.raises(SpendingIncomplete):
        _fetch(fake)


def test_a_server_that_ignores_the_sort_is_caught():
    class Unsorted(FakeNycha):
        def __call__(self, payload):
            body = super().__call__(payload).decode()
            txs = re.findall(r"<transaction>.*?</transaction>", body)
            return body.replace("".join(txs), "".join(reversed(txs))).encode()
    with pytest.raises(SpendingIncomplete, match="not sorted"):
        _fetch(Unsorted(_year()))


def test_a_request_error_mid_year_leaves_no_csv(tmp_path, monkeypatch):
    import requests
    calls = {"n": 0}
    fake = FakeNycha(_year())

    def post(payload, **kw):
        calls["n"] += 1
        if calls["n"] == 3:
            raise requests.exceptions.ConnectionError("refused")
        return type("R", (), {"content": fake(payload)})()
    monkeypatch.setattr(ny, "checkbook_post", post)
    monkeypatch.setattr(ny, "MAX_RECORDS_PER_REQUEST", 10)
    monkeypatch.setattr(ny, "REQUEST_SPACING_S", 0)
    out = tmp_path / "n.csv"
    with pytest.raises(SpendingIncomplete, match="request failed"):
        ny.download_spending_nycha.__wrapped__(year="2025", output_file=str(out)) \
            if hasattr(ny.download_spending_nycha, "__wrapped__") else \
            ny.download_spending_nycha(year="2025", output_file=str(out))
    assert not out.exists()


def test_a_whole_download_writes_every_row_and_the_builder_accepts_it(tmp_path, monkeypatch):
    import build_nycha_spending_parquet as b
    import duckdb
    rows = _year()
    fake = FakeNycha(rows)
    monkeypatch.setattr(ny, "checkbook_post", lambda payload, **kw: type("R", (), {"content": fake(payload)})())
    monkeypatch.setattr(ny, "MAX_RECORDS_PER_REQUEST", 10)
    monkeypatch.setattr(ny, "REQUEST_SPACING_S", 0)
    monkeypatch.setattr(b, "CHUNK_ROWS", 17)
    path, n = ny.download_spending_nycha(year="2025", output_file=str(tmp_path / "n.csv"))
    assert n == len(rows)
    b.build(path, str(tmp_path / "out"), only_fy=2025, expected_rows=n)
    got = duckdb.sql(f"SELECT document_id, check_amount FROM read_parquet('{tmp_path}/out/fiscal_year=2025/*.parquet')").fetchall()
    assert sorted((d, f"{a:.2f}") for d, a in got) == sorted((r["document_id"], r["check_amount"]) for r in rows)


def test_a_row_added_below_the_walk_is_caught_at_the_next_slice_not_at_the_end():
    rows = _year()
    fake = FakeNycha(rows, reload_after=(2, _row(99_998, "2025-01-03", "5.00")))
    with pytest.raises(SpendingIncomplete, match="the slices above leave"):
        _fetch(fake)


def test_a_reload_after_the_last_slice_is_caught_by_the_closing_recount():
    clean = FakeNycha(_year())
    _fetch(clean)
    last = len(clean.requests)              # the closing fiscal_year recount is the last request
    # a row dated inside the already-fetched newest range: no slice can see it
    fake = FakeNycha(_year(), reload_after=(last, _row(99_997, "2025-12-31", "5.00")))
    with pytest.raises(SpendingIncomplete, match="fiscal_year counts"):
        _fetch(fake)
