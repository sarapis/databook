"""Text read from archived City PDFs by pdf-ocr, and the check of the exam notices' AI fields
against it (modules/pdftext, read_pdf_text.py; owner 2026-10-29)."""
import asyncio
import hashlib
import importlib.util
import os

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, *path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


pt = _load("pdftext", "modules", "pdftext.py")

TEXT = """> [!note]
> Parts of this text were read by machine from scanned pages and can contain errors.

NOTICE OF EXAMINATION AUTO MECHANIC (PROM) Exam No. 7513

APPLICATION FEE: \\$96.00 Fee waivers are available to eligible candidates.

THE TEST You will be given a multiple-choice test and a qualifying practical test.
[p. 2](20277513000.pdf#page=2) Multiple-choice testing is expected to begin on Thursday, January 21, 2027.
"""


def test_text_is_compared_without_page_links_escapes_case_or_dash_spacing():
    assert pt.norm("A \\$96 fee [p. 2](x.pdf#page=2) for NC – X") == "a $96 fee for nc-x"
    assert pt.norm("“multiple‑choice”") == pt.norm('"multiple‑choice"')


def test_a_value_in_the_notice_is_supported_and_one_that_is_not_is_flagged():
    ai = {"fee_usd": 96.0, "fee_waiver": True, "test_kind": "multiple-choice test and qualifying practical test",
          "test_date": "Multiple-choice testing is expected to begin on Thursday, January 21, 2027."}
    assert pt.check(ai, TEXT) == {"fee_usd": True, "fee_waiver": True, "test_kind": True, "test_date": True}
    wrong = pt.check({"fee_usd": 68.0, "test_kind": "oral test", "test_date": "The test is held on March 3, 2027."}, TEXT)
    assert wrong == {"fee_usd": False, "fee_waiver": None, "test_kind": False, "test_date": False}


def test_wording_the_model_changed_still_matches_when_every_fact_is_in_the_notice():
    notice = "You must submit your education and experience exam ... Testing runs from November 3, 2025 to July 11, 2026."
    assert pt.check({"test_kind": "education and experience test"}, notice)["test_kind"] is True, "exam = test"
    ranged = pt.check({"test_date": "Various dates between November 3, 2025 and July 11, 2026"}, notice)
    assert ranged["test_date"] is True, "a summarised range whose every date the notice prints"
    off = pt.check({"test_date": "Various dates between November 3, 2025 and July 12, 2026"}, notice)
    assert off["test_date"] is False, "one date the notice does not print is enough to flag it"


def test_a_fee_matches_only_as_a_fee_never_inside_another_number():
    assert pt.check({"fee_usd": 9.0}, "The fee is $96.00.")["fee_usd"] is False, "$9 is not $96"
    assert pt.check({"fee_usd": 96.0}, "Exam No. 7596 has 96 questions.")["fee_usd"] is False, "a bare 96 is no fee"
    assert pt.check({"fee_usd": 96.0}, "Fee: $96")["fee_usd"] is True
    assert pt.check({"fee_usd": 61.5}, "Fee: $61.50.")["fee_usd"] is True
    assert pt.check({"fee_usd": 1.0}, "a fine of up to $1,000")["fee_usd"] is False, "$1 is not $1,000"


def test_nothing_reported_is_nothing_to_check_and_an_absence_is_never_confirmed():
    c = pt.check({"fee_usd": None, "fee_waiver": False, "test_kind": "", "test_date": None}, TEXT)
    assert c == {"fee_usd": None, "fee_waiver": None, "test_kind": None, "test_date": None}


def test_a_model_cut_at_its_length_limit_still_matches_on_its_first_words():
    cut = "Multiple-choice testing is expected to begin on Thursday, January 21, 2027, at a location to be…"
    assert pt.check({"test_date": cut}, TEXT)["test_date"] is True


def test_the_readers_answer_becomes_a_row():
    out = {"kind": "derived", "fragments": {"text": "x"},
           "facts": {"title": "Auto Mechanic", "date": "2026-10-07", "description": "3 pages, partly scanned"}}
    r = pt.row(out, "ab" * 32, "c" * 40)
    assert (r["pages"], r["scanned"], r["doc_date"], r["reader"]) == (3, "partly", "2026-10-07", "pdf-ocr")
    s = pt.row({"kind": "skip", "reason": "damaged", "message": "…"}, "cd" * 32, "c" * 40)
    assert s["kind"] == "skip" and s["skip_reason"] == "damaged" and s["text"] is None and s["scanned"] is None


def test_tally_counts_each_outcome_per_field():
    t = pt.tally([{"fee_usd": True, "test_kind": False}, {"fee_usd": False}, {"fee_usd": None}])
    assert t["fee_usd"] == {"supported": 1, "unsupported": 1, "none": 1}
    assert t["test_kind"] == {"supported": 0, "unsupported": 1, "none": 2}


# ── the job ───────────────────────────────────────────────────────────────────

BODY = b"%PDF-1.7 a notice"
SHA = hashlib.sha256(BODY).hexdigest()


class _Conn:
    """Enough of asyncpg for the job: the two tables it reads, and a log of every write."""

    def __init__(self, notices, have=()):
        self.notices, self.have, self.writes = notices, list(have), []

    async def fetchval(self, sql, *a):
        return "pdf_text" not in sql or bool(self.have)

    async def fetch(self, sql, *a):
        return self.have if "FROM pdf_text" in sql else self.notices

    async def execute(self, sql, *a):
        self.writes.append(sql.split()[0:3])


def _job(monkeypatch, tmp_path, archived=BODY):
    job = _load("read_pdf_text_job", "read_pdf_text.py")
    job.pdftext = pt
    reads = []

    async def read_async(sha):
        reads.append(sha)
        return archived

    job.rawarchive.read_async = read_async
    monkeypatch.setattr(job, "_read", lambda binary, body: {
        "kind": "derived", "fragments": {"text": TEXT}, "facts": {"description": "2 pages, partly scanned"}})
    binary = tmp_path / "pdf-ocr"
    binary.write_text("")
    monkeypatch.setenv("PDF_OCR_BIN", str(binary))
    monkeypatch.setenv("PDF_OCR_COMMIT", "c" * 40)
    return job, reads


NOTICE = {"exam_key": "7513", "notice_year": 2027, "sha256": SHA, "fee_usd": 96.0, "fee_waiver": True,
          "test_kind": "multiple-choice test", "test_date": None, "prompt_version": "2026-10-27.2"}


def test_a_dry_run_reads_and_checks_but_writes_nothing(monkeypatch, tmp_path):
    job, reads = _job(monkeypatch, tmp_path)
    conn = _Conn([NOTICE])
    res = asyncio.run(job.exam_notices(conn, apply=False))
    assert res["status"] == "dry-run" and res["stats"]["read"] == 1 and res["stats"]["checked"] == 1
    assert res["checks"]["fee_usd"]["supported"] == 1 and reads == [SHA]
    assert conn.writes == [], "CLAUDE.md: dry runs touch nothing, DDL included"


def test_apply_writes_the_text_and_the_check(monkeypatch, tmp_path):
    job, _ = _job(monkeypatch, tmp_path)
    conn = _Conn([NOTICE])
    res = asyncio.run(job.exam_notices(conn, apply=True))
    assert res["status"] == "ok"
    assert [w[:3] for w in conn.writes] == [["CREATE", "TABLE", "IF"], ["INSERT", "INTO", "pdf_text"],
                                            ["INSERT", "INTO", "exam_notice_check"]]


def test_bytes_that_no_longer_hash_to_their_key_are_never_read(monkeypatch, tmp_path):
    job, _ = _job(monkeypatch, tmp_path, archived=b"%PDF-1.7 something else")
    res = asyncio.run(job.exam_notices(_Conn([NOTICE]), apply=True))
    assert res["stats"]["hash_mismatch"] == 1 and res["status"] == "fail", "nothing checked is a failed run"


def test_a_pdf_this_reader_commit_already_read_is_not_read_again(monkeypatch, tmp_path):
    job, reads = _job(monkeypatch, tmp_path)
    conn = _Conn([NOTICE], have=[{"sha256": SHA, "kind": "derived", "text": TEXT}])
    res = asyncio.run(job.exam_notices(conn, apply=False))
    assert reads == [] and res["stats"]["already_read"] == 1 and res["stats"]["checked"] == 1


def test_outside_the_pdf_ocr_image_the_job_refuses(monkeypatch, tmp_path):
    job, _ = _job(monkeypatch, tmp_path)
    monkeypatch.delenv("PDF_OCR_BIN")
    res = asyncio.run(job.exam_notices(_Conn([NOTICE]), apply=True))
    assert res["status"] == "fail" and "pdf-ocr image" in res["error"]
