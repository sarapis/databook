"""Provenance stage 3: every Checkbook page is hashed as fetched, and each spending
lake partition carries the ordered list of its pages (Databook plan step 5).

Checkbook is paged XML POSTs, not a file, so the evidence is per page: the
request we sent and the bytes it returned, plus one digest over them in order."""
import hashlib
import json
import os
import re
from unittest import mock

import requests

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


class _Resp:
    def __init__(self, status, content):
        self.status_code, self.content = status, content

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(f"HTTP {self.status_code}")


def _post_seq(seq):
    calls = {"n": 0}

    def fake(url, data, timeout, headers):
        r = seq[calls["n"]]
        calls["n"] += 1
        return r
    return fake


def test_a_returned_page_is_recorded_once_and_a_retried_failure_never():
    import extractors as ex
    ex.take_pages()
    good = b"<response><transaction><a>1</a></transaction></response>"
    with mock.patch("requests.post", side_effect=_post_seq([_Resp(503, b""), _Resp(200, b"<<not xml"), _Resp(200, good)])), \
            mock.patch("time.sleep", lambda s: None):
        ex.checkbook_post("<request>p1</request>", base_delay=0, label="t")
    pages = ex.take_pages()
    assert len(pages) == 1 and ex.take_pages() == []
    p = pages[0]
    assert p["request_sha256"] == hashlib.sha256(b"<request>p1</request>").hexdigest()
    assert p["response_sha256"] == hashlib.sha256(good).hexdigest() and p["bytes"] == len(good)


def test_the_digest_changes_if_any_page_changes_moves_or_goes_missing():
    import extractors as ex
    a = {"request_sha256": "1" * 64, "response_sha256": "a" * 64}
    b = {"request_sha256": "2" * 64, "response_sha256": "b" * 64}
    b2 = dict(b, response_sha256="c" * 64)
    d = ex.pages_digest
    assert len({d([a, b]), d([b, a]), d([a]), d([a, b2])}) == 4


def test_the_spending_download_writes_its_manifest_beside_the_csv(tmp_path, monkeypatch):
    import extractors as ex
    from extractors import checkbook_spending as sp
    monkeypatch.setattr(sp, "MAX_RECORDS_PER_REQUEST", 2)
    monkeypatch.setattr(sp, "REQUEST_SPACING_S", 0)
    name = f"spending_provenance_test_{os.getpid()}.csv"     # the extractor writes /tmp/<FILE_NAME>
    monkeypatch.setattr(sp, "FILE_NAME", name)
    for f in (f"/tmp/{name}", ex.manifest_path(f"/tmp/{name}")):
        if os.path.exists(f):
            os.remove(f)

    def page(count, amounts):
        tx = "".join(f"<transaction><agency>A{i}</agency><check_amount>{a}</check_amount></transaction>"
                     for i, a in enumerate(amounts))
        return (f"<response><status><result>success</result></status><result_records>"
                f"<record_count>{count}</record_count>{tx}</result_records></response>").encode()
    # 3 rows at 2/page: the top two (9, 5), keep 9; then <= 5 holds (5, 1); then the re-count.
    bodies = [page(3, ["9.00", "5.00"]), page(2, ["5.00", "1.00"]), page(3, ["9.00"])]
    with mock.patch("requests.post", side_effect=_post_seq([_Resp(200, b) for b in bodies])), \
            mock.patch("time.sleep", lambda s: None):
        csv_path, n = sp.download_spending(year="2026")
    assert n == 3
    lines = [json.loads(l) for l in open(ex.manifest_path(csv_path))]
    head, pages = lines[0], lines[1:]
    assert head["domain"] == "spending" and head["fiscal_year"] == 2026 and head["records"] == 3
    assert head["pages"] == 3 and head["bytes"] == sum(map(len, bodies))
    assert [p["response_sha256"] for p in pages] == [hashlib.sha256(b).hexdigest() for b in bodies]
    assert head["digest"] == ex.pages_digest(pages) and not head["dry_run"]
    for f in (csv_path, ex.manifest_path(csv_path)):
        os.remove(f)


def test_the_builder_puts_one_downloads_manifest_in_its_one_partition(tmp_path):
    from extractors import PARTITION_MANIFEST, carry_manifest, manifest_path
    csv = tmp_path / "s.csv"
    csv.write_text("x")
    open(manifest_path(str(csv)), "w").write('{"kind": "checkbook-pages"}\n')
    (tmp_path / "out" / "fiscal_year=2026").mkdir(parents=True)
    assert carry_manifest(str(csv), str(tmp_path / "out"), {2026: 3})
    assert (tmp_path / "out" / "fiscal_year=2026" / PARTITION_MANIFEST).read_text().startswith('{"kind"')
    assert not carry_manifest(str(csv), str(tmp_path / "out"), {2025: 1, 2026: 3})   # never a multi-FY CSV
    assert not PARTITION_MANIFEST.endswith(".parquet"), "readers glob *.parquet; the manifest must not match"


def test_no_data_caller_posts_to_checkbook_around_the_shared_client():
    """Only checkbook_post hashes pages, so a direct POST is a fetch with no evidence.
    The one exception is refresh_master_orders.checkbook_up: a deliberate one-shot
    liveness probe that loads nothing."""
    offenders, scanned = [], 0
    for root, _, files in os.walk(API):
        rel = os.path.relpath(root, API)
        if rel.split(os.sep)[0] in ("tests", "__pycache__") or rel.startswith("."):
            continue
        for f in files:
            if not f.endswith(".py"):
                continue
            path = os.path.join(root, f)
            src = open(path, encoding="utf-8").read()
            scanned += 1
            if "checkbooknyc" not in src.lower() and "API_URL" not in src:
                continue
            for m in re.finditer(r"requests\.post\(", src):
                fn = re.findall(r"\ndef (\w+)\(", src[:m.start()])
                where = f"{os.path.relpath(path, API)}:{fn[-1] if fn else '?'}"
                if where not in ("extractors/__init__.py:checkbook_post", "refresh_master_orders.py:checkbook_up"):
                    offenders.append(where)
    assert scanned > 50, f"scanned only {scanned} files: the walk is not looking"   # non-vacuity
    assert not offenders, offenders


# ---- slice 3b: every Checkbook domain -------------------------------------------

def test_every_checkbook_download_is_decorated_with_its_lake_domain():
    import re as _re
    want = {"checkbook_spending": "spending", "checkbook_budget": "budget", "checkbook_revenue": "revenue",
            "checkbook_budget_nycha": "nycha_budget", "checkbook_revenue_nycha": "nycha_revenue",
            "checkbook_spending_nycha": "nycha_spending", "checkbook_contracts_nycha": "nycha_contracts",
            "checkbook_payroll": "payroll", "checkbook_contracts": "contracts"}
    got = {}
    for f in os.listdir(os.path.join(API, "extractors")):
        if f.startswith("checkbook_") and f.endswith(".py"):
            m = _re.search(r'@records_pages\("(\w+)"\)\ndef download_', open(os.path.join(API, "extractors", f)).read())
            got[f[:-3]] = m.group(1) if m else None
    assert got == want
    import build_budget_revenue_parquet as b
    assert {d for d in want.values() if d in b.DOMAINS} == set(b.DOMAINS), "a merged domain has no extractor domain"


def test_the_decorator_writes_this_downloads_pages_beside_the_csv_and_by_year(tmp_path, monkeypatch):
    import extractors as ex
    monkeypatch.setattr(ex, "PROVENANCE_DIR", str(tmp_path / "prov"))
    ex._PAGES.append({"label": "stale", "request_sha256": "0" * 64, "response_sha256": "0" * 64, "bytes": 1,
                      "fetched_at": "x"})                                   # left over from an earlier fetch
    out = tmp_path / "d.csv"

    @ex.records_pages("budget")
    def download(year=None, dry_run=False):
        ex._record_page("<request>1</request>", _Resp(200, b"<r/>"), "budget")
        out.write_text("year\n2025\n")
        return str(out), 1
    download(year="2025")
    m = ex.read_manifest(ex.manifest_path(str(out)))
    assert m["summary"]["fiscal_year"] == 2025 and m["summary"]["domain"] == "budget" and len(m["pages"]) == 1
    assert ex.read_manifest(str(tmp_path / "prov" / "budget" / "FY2025.jsonl")) == m

    @ex.records_pages("budget")
    def nothing(year=None, dry_run=False):
        return None, 0
    assert nothing(year="2024") == (None, 0) and not (tmp_path / "prov" / "budget" / "FY2024.jsonl").exists()


def _write(tmp_path, name, fy, rows, prov_dir, domain="budget"):
    import extractors as ex
    csv = tmp_path / name
    csv.write_text("year,agency_name,adopted_amount\n" + "".join(f"{fy},A{i},{i}\n" for i in range(rows)))
    pages = [{"label": domain, "request_sha256": f"{fy:064d}", "response_sha256": f"{rows:064d}", "bytes": rows,
              "fetched_at": "t"}]
    ex.write_page_manifest(ex.manifest_path(str(csv)), pages, domain=domain, fiscal_year=fy, records=rows)
    return str(csv)


def test_a_merged_file_carries_each_years_evidence_and_retained_years_keep_theirs(tmp_path, monkeypatch):
    import extractors as ex
    import build_budget_revenue_parquet as b
    monkeypatch.setattr(ex, "PROVENANCE_DIR", str(tmp_path / "none"))
    old = b.build("budget", [_write(tmp_path, "b24.csv", 2024, 2, None), _write(tmp_path, "b25.csv", 2025, 3, None)],
                  str(tmp_path / "v1"))
    p1 = b.read_provenance(old)
    assert sorted(p1) == ["2024", "2025"] and p1["2025"]["summary"]["records"] == 3
    # The next refresh re-pulls 2025 only (5 rows now) and merges 2024 from the live file.
    new = b.build("budget", [_write(tmp_path, "b25b.csv", 2025, 5, None)], str(tmp_path / "v2"), merge_existing=old)
    p2 = b.read_provenance(new)
    assert sorted(p2) == ["2024", "2025"]
    assert p2["2024"] == p1["2024"], "a retained year keeps the evidence it was loaded with"
    assert p2["2025"]["summary"]["records"] == 5, "a refreshed year carries the new download's pages"


def test_a_manifest_for_another_domain_or_year_is_never_attached(tmp_path, monkeypatch):
    import extractors as ex
    import build_budget_revenue_parquet as b
    monkeypatch.setattr(ex, "PROVENANCE_DIR", str(tmp_path / "prov"))
    _write(tmp_path / "..", "stray.csv", 2023, 1, None)            # not an input
    os.makedirs(tmp_path / "prov" / "budget")
    ex.write_page_manifest(str(tmp_path / "prov" / "budget" / "FY2019.jsonl"), [], domain="budget", fiscal_year=2019)
    csv = _write(tmp_path, "rev.csv", 2025, 1, None, domain="revenue")   # wrong domain beside a budget CSV
    out = b.build("budget", [csv], str(tmp_path / "o"))
    assert b.read_provenance(out) == {}
