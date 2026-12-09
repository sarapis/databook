"""The Spending extractor fetches a fiscal year in disjoint check_amount slices, each
one request, verified against Checkbook's own record_count (2026-10-09).

The fake below answers the way Checkbook's API does (NYCComptroller/Checkbook,
checkbook_api config/spending.json + SQL_AbstractRangeBasedOperatorHandler):
rows sorted by `-check_amount, -disbursement_line_item_id`, a range criterion is
BETWEEN (or >= / <= with one bound), and `record_count` counts the whole match.
"""
import csv
import os
import re
from decimal import Decimal

import pytest

from extractors import checkbook_spending as sp


def _row(i, amount, payee="P", doc="D"):
    return {"line_id": i, "check_amount": f"{Decimal(amount):.2f}", "payee_name": payee,
            "document_id": f"{doc}{i}", "fiscal_year": "2010"}


class FakeCheckbook:
    def __init__(self, rows, page_cap=None):
        self.rows = rows
        self.requests = []
        self.page_cap = page_cap

    def _match(self, payload):
        start = re.search(r"<start>([^<]+)</start>", payload)
        end = re.search(r"<end>([^<]+)</end>", payload)
        lo = Decimal(start.group(1)) if start else None
        hi = Decimal(end.group(1)) if end else None
        out = [r for r in self.rows
               if (lo is None or Decimal(r["check_amount"]) >= lo)
               and (hi is None or Decimal(r["check_amount"]) <= hi)]
        return sorted(out, key=lambda r: (-Decimal(r["check_amount"]), -r["line_id"]))

    def __call__(self, payload):
        self.requests.append(payload)
        frm = int(re.search(r"<records_from>(\d+)</records_from>", payload).group(1))
        mx = int(re.search(r"<max_records>(\d+)</max_records>", payload).group(1))
        match = self._match(payload)
        page = match[frm - 1: frm - 1 + mx]
        tx = "".join("<transaction>" + "".join(f"<{k}>{v}</{k}>" for k, v in r.items() if k != "line_id")
                     + "</transaction>" for r in page)
        return (f"<response><status><result>success</result></status><result_records>"
                f"<record_count>{len(match)}</record_count><spending_transactions>{tx}"
                f"</spending_transactions></result_records></response>").encode()


def _collect(fake, page=5, **kw):
    out = []
    for sl, rows in sp.fetch_year_slices("2010", fake, page, **kw):
        out.append((sl, rows))
    return out


def _amounts(n, seed=7):
    import random
    rnd = random.Random(seed)
    return [rnd.choice(["-3.50", "0.00", "1.00", "1.00", "2.25", "10.00", "99.99", "1000.00"])
            if i % 3 else f"{rnd.randint(-500, 50000) / 100:.2f}" for i in range(n)]


def test_a_year_over_the_page_size_splits_into_slices_that_cover_every_row_once():
    rows = [_row(i, a) for i, a in enumerate(_amounts(137))]
    fake = FakeCheckbook(rows)
    got = _collect(fake, page=10)
    assert len(got) > 1, "137 rows at 10/page must take several slices"
    assert all(len(r) <= 10 * sl["requests"] for sl, r in got), "one request per slice, ties aside"
    fetched = sorted(r["document_id"] for _, rs in got for r in rs)
    assert fetched == sorted(r["document_id"] for r in rows), "every row exactly once: no gap, no overlap"
    # slices are disjoint amount intervals, in descending order
    for (a, _), (b, _) in zip(got, got[1:]):
        assert a["lo"] is not None and b["hi"] is not None and b["hi"] <= a["lo"]


def test_every_row_lies_inside_the_slice_it_was_fetched_in():
    rows = [_row(i, a) for i, a in enumerate(_amounts(90, seed=3))]
    for sl, rs in _collect(FakeCheckbook(rows), page=8):
        for r in rs:
            a = Decimal(r["check_amount"])
            assert sl["hi"] is None or a <= sl["hi"]
            if sl["lo"] is not None:
                assert a >= sl["lo"] if sl["lo_inclusive"] else a > sl["lo"]


def test_one_amount_bigger_than_a_page_is_paged_on_its_own_and_counted():
    rows = [_row(i, "5.00") for i in range(23)] + [_row(100 + i, "7.00") for i in range(3)] \
        + [_row(200 + i, "1.00") for i in range(4)]
    fake = FakeCheckbook(rows)
    got = _collect(fake, page=5)
    tie = [sl for sl, _ in got if sl["lo"] == sl["hi"] == Decimal("5.00")]
    assert tie and tie[0]["rows"] == 23 and tie[0]["requests"] == 5
    assert sorted(r["document_id"] for _, rs in got for r in rs) == sorted(r["document_id"] for r in rows)


def test_identical_rows_inside_one_slice_are_kept():
    """Checkbook does publish repeated lines (same payee, amount, document): keep them."""
    rows = [dict(_row(i, "12.00"), document_id="SAME") for i in range(3)] + [_row(10, "1.00")]
    got = _collect(FakeCheckbook(rows), page=10)
    assert sum(len(r) for _, r in got) == 4


def test_a_count_that_moves_between_slices_refuses_the_year():
    rows = [_row(i, a) for i, a in enumerate(_amounts(60, seed=5))]
    fake = FakeCheckbook(rows)
    calls = {"n": 0}

    def flaky(payload):
        calls["n"] += 1
        if calls["n"] == 3:                    # a reload lands mid-fetch: one row vanishes
            fake.rows = fake.rows[:-1]
        return fake(payload)
    with pytest.raises(sp.SpendingIncomplete, match="Checkbook counts"):
        _collect(flaky, page=6)


def test_a_count_that_moves_by_the_end_refuses_the_year():
    rows = [_row(i, "3.00") for i in range(4)]
    fake = FakeCheckbook(rows)

    def grows(payload):
        if "<max_records>1</max_records>" in payload:      # the closing re-count
            fake.rows = fake.rows + [_row(99, "2.00")]
        return fake(payload)
    with pytest.raises(sp.SpendingIncomplete, match="moved during the fetch"):
        _collect(grows, page=10)


def test_a_short_page_or_a_missing_count_refuses_the_year():
    class Short(FakeCheckbook):
        def __call__(self, payload):
            body = super().__call__(payload).decode()
            return re.sub(r"<transaction>.*?</transaction>", "", body, count=1).encode()
    with pytest.raises(sp.SpendingIncomplete):
        _collect(Short([_row(i, "1.00") for i in range(3)]), page=10)
    with pytest.raises(sp.SpendingIncomplete, match="record_count"):
        sp.parse_response(b"<response><status><result>success</result></status></response>")


def test_a_server_that_stops_sorting_by_amount_is_caught():
    class Unsorted(FakeCheckbook):
        def _match(self, payload):
            return list(reversed(super()._match(payload)))
    with pytest.raises(sp.SpendingIncomplete, match="not sorted"):
        _collect(Unsorted([_row(i, f"{i}.00") for i in range(30)]), page=5)


def test_the_duplicate_check_catches_a_row_planted_in_two_slices(tmp_path):
    p = tmp_path / "s.csv"
    cols = sp.RESPONSE_COLUMNS + [sp.SLICE_COL]
    with open(p, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        base = {c: "" for c in sp.RESPONSE_COLUMNS}
        w.writerow({**base, "check_amount": "5.00", "document_id": "A", sp.SLICE_COL: 1})
        w.writerow({**base, "check_amount": "5.00", "document_id": "A", sp.SLICE_COL: 1})   # same slice: real repeat
        w.writerow({**base, "check_amount": "4.00", "document_id": "B", sp.SLICE_COL: 2})
    assert sp.cross_slice_duplicates(str(p)) == 0
    with open(p, "a", newline="") as f:
        csv.DictWriter(f, fieldnames=cols).writerow(
            {**{c: "" for c in sp.RESPONSE_COLUMNS}, "check_amount": "4.00", "document_id": "B", sp.SLICE_COL: 3})
    assert sp.cross_slice_duplicates(str(p)) == 1


def _fake_post_bytes(fake):
    class R:
        def __init__(self, c):
            self.content = c
    return lambda payload, **kw: R(fake(payload))


def test_download_writes_the_year_and_a_refused_year_leaves_no_csv(tmp_path, monkeypatch):
    rows = [{**_row(i, a), "fiscal_year": "2010"} for i, a in enumerate(_amounts(40, seed=11))]
    monkeypatch.setattr(sp, "MAX_RECORDS_PER_REQUEST", 7)
    monkeypatch.setattr(sp, "REQUEST_SPACING_S", 0)
    fake = FakeCheckbook(rows)
    monkeypatch.setattr(sp, "checkbook_post", _fake_post_bytes(fake))
    out = tmp_path / "s.csv"
    path, n = sp.download_spending(year="2010", output_file=str(out))
    assert n == 40 and path == str(out)
    with open(out) as f:
        written = list(csv.DictReader(f))
    assert sorted(r["document_id"] for r in written) == sorted(r["document_id"] for r in rows)
    assert len(fake.requests) >= 40 // 7 + 1

    fake.rows = rows

    def lying(payload, **kw):                    # Checkbook claims one more row than it serves
        body = fake(payload).decode()
        body = re.sub(r"<record_count>(\d+)</record_count>", lambda m: f"<record_count>{int(m.group(1)) + 1}</record_count>", body)
        return type("R", (), {"content": body.encode()})()
    monkeypatch.setattr(sp, "checkbook_post", lying)
    out2 = tmp_path / "refused.csv"
    with pytest.raises(sp.SpendingIncomplete):
        sp.download_spending(year="2010", output_file=str(out2))
    assert not out2.exists(), "a refused year must leave nothing for the builder to read"


def test_the_payload_bounds_the_amount_only_when_asked():
    p = sp.build_payload("2010", 20000)
    assert "<name>check_amount</name>" not in p and "<value>2010</value>" in p
    p = sp.build_payload("2010", 20000, end=Decimal("-0.04"))
    assert "<end>-0.04</end>" in p and "<start>" not in p
    p = sp.build_payload("2010", 20000, records_from=20001, start=Decimal("5.00"), end=Decimal("5.00"))
    assert "<start>5.00</start><end>5.00</end>" in p and "<records_from>20001</records_from>" in p


def test_the_extractor_never_pages_a_year_by_offset():
    """records_from moves only inside one exact amount (a tie bigger than a page)."""
    src = open(sp.__file__).read()
    assert src.count("records_from=offset") == 1
    assert "offset += page_size" in src and "start=a_min, end=a_min" in src
