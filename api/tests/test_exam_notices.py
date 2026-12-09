"""Exam details read from DCAS's Notices of Examination (modules/examnotices, build_exam_notices;
owner 2026-10-27, item 8). An AI model reads each notice; its output shows WITH THE AI MARK
beside a link to the official notice; the application dates are never the model's."""
import datetime as dt
import importlib.util
import os
import re

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(API)
_spec = importlib.util.spec_from_file_location("examnotices", os.path.join(API, "modules", "examnotices.py"))
en = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(en)


def _w(key, year, closed, url=True):
    return {"exam_key": key, "notice_year": year, "application_period_end_date": closed + "T00:00:00.000",
            "noe_url": f"https://a856-exams.nyc.gov/OASysWeb/noe/{year}{key}000.pdf" if url else None}


def test_targets_are_open_ahead_or_recent_windows_one_per_notice():
    today = dt.date(2026, 10, 27)
    got = en.targets([_w("6301", 2026, "2025-10-29"), _w("6301", 2026, "2025-10-29"),   # twin: one notice
                      _w("7005", 2027, "2026-11-30"), _w("1234", 2023, "2023-01-01"),   # ahead; too old
                      _w("5555", 2026, "2026-09-01", url=False)], today)                # no address
    assert [(t["exam_key"], t["notice_year"]) for t in got] == [("6301", 2026), ("7005", 2027)]


def test_the_models_answer_is_bounded():
    c = en.clean({"fee_usd": "68.00", "fee_waiver": True, "test_kind": "  multiple-choice   test ",
                  "requirements": ["a" * 300, "", "b", "c", "d", "e", "f"], "job_summary": None})
    assert c["fee_usd"] == 68.0 and c["fee_waiver"] is True and c["test_kind"] == "multiple-choice test"
    assert len(c["requirements"]) == 5 and len(c["requirements"][0]) <= 350, "five items, each bounded"
    long = en.clean({"requirements": ["One of: " + "a degree in public health, " * 20]})["requirements"][0]
    assert len(long) <= 350 and long.endswith("…"), "a cut item says it was cut"
    assert en.clean({"fee_usd": 6800})["fee_usd"] is None, "a fee no City exam charges is a misread"
    assert en.clean({"fee_waiver": "yes"})["fee_waiver"] is None


def test_each_window_carries_its_notice_and_the_tier_travels_with_it():
    wins = [{"exam_key": "6301", "notice_year": 2026}, {"exam_key": "9999", "notice_year": 2026}, {"exam_key": "1"}]
    out = en.attach(wins, [{"exam_key": "6301", "notice_year": 2026, "fee_usd": 68, "requirements": ["High school diploma"],
                            "tier": "ai", "model": en.MODEL, "extracted_at": dt.datetime(2026, 10, 27, 12)}])
    assert out[0]["notice"]["fee_usd"] == 68.0 and out[0]["notice"]["provenance"]["tier"] == "ai"
    assert out[0]["notice"]["provenance"]["read_at"] == "2026-10-27"
    assert out[1]["notice"] is None and out[2]["notice"] is None


def test_a_page_that_is_not_a_pdf_is_not_a_notice():
    assert en.is_pdf(b"%PDF-1.7\n...") and not en.is_pdf(b"<!DOCTYPE html>") and not en.is_pdf(b"")


def _src(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


def test_the_job_names_itself_and_a_dry_run_touches_nothing():
    job = _src("api", "build_exam_notices.py")
    assert '"User-Agent": examnotices.UA' in job and en.UA.startswith("Databook (databook.nyc")
    # Before any write or model call, the dry run has returned: DDL, inserts and the client
    # are each behind `apply` (CLAUDE.md: dry runs touch nothing).
    assert "if apply:\n        await conn.execute(examnotices.DDL)" in job
    assert "if not apply:\n                continue" in job
    assert "archive=apply" in job and 'await log.record(conn, "exam_notice"' in job
    assert 'return {"status": "fail", "stats": stats, "error": "no notice could be fetched"}' in job


def test_the_exams_endpoint_attaches_notices_and_survives_before_the_first_run():
    main = _src("api", "main.py")
    i = main.index("async def get_exam_windows")
    fn = main[i:main.index("@app.get('/get/exams/notice-text", i)]
    # Notices and checks each have their own guard (the title context, 2026-11-14, adds a third).
    assert "examnotices.attach(wins, notices, checks)" in fn and fn.count("except asyncpg.exceptions.UndefinedTableError") >= 2, \
        "the checks are read apart from the notices, so no checks table still serves every notice"


def test_the_exams_page_marks_the_notice_ai_and_escapes_every_model_string():
    v = _src("app", "resources", "views", "jobs_exams.blade.php")
    assert '<x-db.provenance-mark tier="ai"' in v and "@include('sub.analysis-tag')" in v
    body = v[v.index("function noticeHtml"):v.index("function noticeHtml") + 1600]
    for field in ("test_kind", "job_summary", "test_date"):
        assert f"escHtml(n.{field})" in body, field
    assert "escHtml(q)" in body, "each requirement is escaped"


def test_requirements_stored_as_jsonb_reach_the_page_as_a_list():
    """asyncpg returns jsonb as a JSON string: the page's .map() threw on it and drew no exam
    cards (2026-10-28). attach() always serves a list, and the page only maps an array."""
    out = en.attach([{"exam_key": "6301", "notice_year": 2026}],
                    [{"exam_key": "6301", "notice_year": 2026, "requirements": '["Citizenship.", "One of: a; b"]'}])
    assert out[0]["notice"]["requirements"] == ["Citizenship.", "One of: a; b"]
    assert en.attach([{"exam_key": "1", "notice_year": 1}], [{"exam_key": "1", "notice_year": 1, "requirements": "{bad"}])[0]["notice"]["requirements"] == []
    page = _src("app", "resources", "views", "jobs_exams.blade.php")
    assert "Array.isArray(n.requirements)" in page and "n.requirements.map" not in page


# ── the check against each notice's own text (read_pdf_text.py, modules/pdftext; 2026-10-29) ──

SHA = "ab" * 32
_N = {"exam_key": "7513", "notice_year": 2027, "sha256": SHA, "fee_usd": 96, "fee_waiver": True,
      "test_kind": "multiple-choice test", "test_date": "January 21, 2027", "requirements": []}


def _one(checks, notice=_N):
    return en.attach([{"exam_key": "7513", "notice_year": 2027}], [dict(notice)], checks)[0]["notice"]


def test_a_value_the_notice_does_not_carry_is_held_from_every_reader():
    n = _one([{"exam_key": "7513", "notice_year": 2027, "sha256": SHA,
               "checks": '{"fee_usd": false, "fee_waiver": true, "test_kind": true, "test_date": null}'}])
    assert n["fee_usd"] is None, "held: removed in attach, so no page, band or MCP answer shows it"
    assert n["test_kind"] == "multiple-choice test" and n["test_date"] == "January 21, 2027"
    assert n["provenance"]["checked"] is True and n["provenance"]["held"] == ["fee_usd"]
    assert n["text_sha256"] == SHA


def test_a_check_of_other_bytes_is_no_check_at_all():
    n = _one([{"exam_key": "7513", "notice_year": 2027, "sha256": "cd" * 32, "checks": {"fee_usd": False}}])
    assert n["fee_usd"] == 96.0, "the check read an older notice: it says nothing about this one"
    assert n["provenance"]["checked"] is False and n["provenance"]["held"] == [] and n["text_sha256"] is None


def test_without_checks_every_notice_still_shows_unchecked():
    n = _one([])
    assert n["fee_usd"] == 96.0 and n["provenance"]["checked"] is False and n["text_sha256"] is None


def test_the_notice_text_endpoint_serves_only_exam_notices_by_a_real_sha():
    main = _src("api", "main.py")
    i = main.index("@app.get('/get/exams/notice-text/{sha256}'")
    fn = main[i:main.index("\n@app.", i + 10)]          # the whole function, to the next route
    assert 're.fullmatch(r"[0-9a-f]{64}", sha256' in fn, "anything else is a 404, never a query"
    assert "EXISTS (SELECT 1 FROM exam_notice n WHERE n.sha256 = t.sha256" in fn, "never any other PDF's text"
    assert "'tier': 'derived'" in fn and "except asyncpg.exceptions.UndefinedTableError" in fn
    assert "if format == 'text':" in fn and "PlainTextResponse" in fn
    assert main.index("'/get/exams/notice-text/{sha256}'") < main.index("@app.get('/get/exams/now'"), \
        "declared before any route it could shadow or be shadowed by"


def test_the_exams_page_shows_the_notice_text_escaped_and_marked_calculated():
    v = _src("app", "resources", "views", "jobs_exams.blade.php")
    assert '<template id="examNoticeTextMark">\n\t<x-db.provenance-mark tier="derived"' in v
    assert "prov.checked ? NOTICE_MARK_CHECKED : NOTICE_MARK" in v
    fn = v[v.index("function noticeTextHtml"):v.index("function noticeTextHtml") + 700]
    assert "escHtml(para" in fn, "the text is escaped before any link is made"
    assert "/^[0-9a-f]{64}$/.test(n.text_sha256)" in v, "the key reaches an attribute only when it is a hash"


def test_the_mcp_answer_says_when_its_values_were_checked():
    import importlib.util as ilu
    s = ilu.spec_from_file_location("examlookup", os.path.join(API, "modules", "examlookup.py"))
    el = ilu.module_from_spec(s)
    s.loader.exec_module(el)
    w = {"exam_number": "7513", "exam_title": "Auto Mechanic", "application_period_start": "2026-10-07",
         "application_period_end_date": "2026-10-27", "notice": {"fee_usd": 96.0, "provenance": {"checked": True}}}
    assert "found in the notice's own text by a machine check" in el.line(w, dt.date(2026, 10, 29))
    w["notice"]["provenance"]["checked"] = False
    assert "machine check" not in el.line(w, dt.date(2026, 10, 29))


# ── the exam-notices review queue (modules/reviewqueue.ExamNoticeQueue; 2026-10-29) ──

import asyncio  # noqa: E402

_rs = importlib.util.spec_from_file_location("reviewqueue_x", os.path.join(API, "modules", "reviewqueue.py"))
rq = importlib.util.module_from_spec(_rs)
_rs.loader.exec_module(rq)


class _QConn:
    def __init__(self, rows, updated=True):
        self.rows, self.updated, self.calls = rows, updated, []

    async def fetchval(self, sql, *a):
        return True

    async def fetch(self, sql, *a):
        self.calls.append(sql)
        return self.rows

    async def fetchrow(self, sql, *a):
        self.calls.append((sql, a))
        return {"exam_key": a[0]} if self.updated else None


def _row(key, sha, checks, **kw):
    r = {"exam_key": key, "notice_year": 2027, "noe_url": f"https://a856-exams.nyc.gov/OASysWeb/noe/2027{key}000.pdf",
         "sha256": sha, "fee_usd": 96, "fee_waiver": True, "test_kind": "multiple-choice test", "test_date": None,
         "job_summary": "Repairs engines.", "requirements": '["A licence."]', "model": en.MODEL,
         "extracted_at": dt.datetime(2026, 10, 28), "checks": checks, "checked_sha": sha}
    r.update(kw)
    return r


def test_the_queue_lists_unconfirmed_notices_with_the_failed_checks_first():
    q = rq.REGISTRY["exam-notices"]
    assert q.kind == "data" and q.record_in_database and not q.safe_by_construction, \
        "the model's values are published (marked AI) before anyone looks: say so"
    rows = [_row("7001", "a" * 64, '{"fee_usd": true, "test_kind": true}'),
            _row("7002", "b" * 64, '{"fee_usd": false, "test_kind": true}'),
            _row("7003", "c" * 64, None, checked_sha=None)]
    items = asyncio.run(q.fetch(_QConn(rows)))
    assert [i.item_id for i in items][0] == "7002-2027-" + "b" * 12, "a value the text lacks is looked at first"
    first = items[0]
    assert first.confidence == "low" and any("NOT in the notice's text" in r["check"] for r in first.records)
    assert any(e.kind == "link" and e.href.endswith("20277002000.pdf") for e in first.evidence), "the notice itself"
    words = next(e for e in first.evidence if e.label == "The notice's own words")
    assert words.href == "https://api.databook.nyc/get/exams/notice-text/" + "b" * 64 + "?format=text", \
        "the api's host (a relative /get/ path 404s on databook.nyc), as plain text for a reader"
    unchecked = next(i for i in items if i.item_id.startswith("7003"))
    assert unchecked.confidence == "medium" and not any(e.label == "The notice's own words" for e in unchecked.evidence)
    conn = _QConn(rows)
    asyncio.run(q.fetch(conn))
    assert "WHERE n.status = 'ok' AND n.tier = 'ai'" in conn.calls[-1], "only notices nobody has confirmed"


def test_a_decision_marks_exactly_the_bytes_it_named_and_refuses_changed_ones():
    q = rq.REGISTRY["exam-notices"]
    c = _QConn([])
    out = asyncio.run(q.apply_live(c, rq.Decision(item_id="7002-2027-" + "b" * 12, verb=rq.ACCEPT, actor="person:1")))
    sql, args = c.calls[-1]
    assert out == {"applied": True, "tier": "reviewed"} and args == ("7002", 2027, "b" * 12, "reviewed")
    assert "left(sha256, 12) = $3" in sql, "never a notice whose bytes the reviewer did not see"
    asyncio.run(q.apply_live(c, rq.Decision(item_id="7002-2027-" + "b" * 12, verb=rq.REJECT, actor="person:1")))
    assert c.calls[-1][1][3] == "held"
    import pytest
    with pytest.raises(ValueError, match="changed since"):
        asyncio.run(q.apply_live(_QConn([], updated=False),
                                 rq.Decision(item_id="7002-2027-" + "b" * 12, verb=rq.ACCEPT, actor="person:1")))


def test_a_held_notice_shows_none_of_the_models_values_and_keeps_its_text():
    n = _one([{"exam_key": "7513", "notice_year": 2027, "sha256": SHA, "checks": {"fee_usd": True}}],
             notice=dict(_N, tier="held", job_summary="x", requirements=["y"]))
    assert n["fee_usd"] is None and n["test_kind"] is None and n["job_summary"] is None and n["requirements"] == []
    assert n["text_sha256"] == SHA and n["provenance"]["tier"] == "held"
    r = _one([], notice=dict(_N, tier="reviewed"))
    assert r["fee_usd"] == 96.0 and r["provenance"]["tier"] == "reviewed"


def test_the_page_draws_the_reviewed_mark_for_a_confirmed_notice():
    v = _src("app", "resources", "views", "jobs_exams.blade.php")
    assert '<template id="examNoticeMarkReviewed">\n\t<x-db.provenance-mark tier="reviewed"' in v
    assert "prov.tier === 'reviewed' ? NOTICE_MARK_REVIEWED" in v
    assert "(bits.length || more) ?" in v, "the mark travels with every model value, summary included"
