"""Exam details read from DCAS's Notices of Examination (owner, 2026-10-27; item 8).

The exam schedule (NYC Open Data 4ptz-hmtc) gives each application window's dates and
nothing else. The fee, the test, what the job involves and its requirements are only in
the notice, a PDF at examschedule.NOE. Google Analytics shows readers leave Databook for
those PDFs and the exam site more than for anything else.

Owner's choice: an AI model READS each notice (flash-lite, the classifiers' measured
model) and its output shows WITH THE AI MARK, beside a link to the official notice, until
a reviewer confirms it. The application dates never come from the model: they are the
exam schedule's.

`build_exam_notices.py` fetches each notice (named User-Agent; hashed and archived like
every City fetch, one `pages` provenance record per run) and asks the model only when a
notice's bytes changed. `/get/exams` attaches the result to each window (`notice`).

Dependency-free on purpose (google-genai is imported by the job), so tests load it by path.
"""
from __future__ import annotations

import datetime as dt
import json
import re

MODEL = "gemini-3.1-flash-lite"
PROMPT_VERSION = "2026-10-27.2"
UA = "Databook (databook.nyc; sarapis.org) exam-notices"
LOOKBACK_DAYS = 365                     # windows that closed within a year, and every one ahead

PROMPT = """You are reading one New York City Notice of Examination (a PDF from DCAS).
Report ONLY what the notice states. If it does not state a field, use null (or an empty list).
Never infer, never use outside knowledge, never add advice.

- fee_usd: the application fee in dollars, as a number (68.00 -> 68). null if none is stated.
- fee_waiver: true if the notice says some candidates can get the fee waived.
- test_kind: the kind of test in a few words, as the notice names it (for example
  "multiple-choice test", "education and experience test", "practical test"). null if not stated.
- test_date: when the test is held, in the notice's own words, at most 120 characters. null if not stated.
- job_summary: what the job involves, in at most 60 words, in plain English, from the
  notice's "WHAT THE JOB INVOLVES" section.
- requirements: the minimum qualifications, as at most 5 short items, each at most 300
  characters, in the notice's terms (education, experience, licences, age, residency).
  Where the notice lets a candidate qualify in ONE OF several ways, make that a single item
  that starts "One of:" and lists the ways; never list alternatives as separate items, which
  would read as if every one were required.
"""

SCHEMA = {
    "type": "object",
    "properties": {
        "fee_usd": {"type": "number", "nullable": True},
        "fee_waiver": {"type": "boolean", "nullable": True},
        "test_kind": {"type": "string", "nullable": True},
        "test_date": {"type": "string", "nullable": True},
        "job_summary": {"type": "string", "nullable": True},
        "requirements": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["requirements"],
}

DDL = """
CREATE TABLE IF NOT EXISTS exam_notice (
    exam_key        text NOT NULL,
    notice_year     int  NOT NULL,
    noe_url         text NOT NULL,
    status          text NOT NULL,          -- ok | missing (no PDF at the address) | failed
    sha256          text,                   -- the notice's exact bytes (archived under it)
    fetched_at      timestamptz,
    fee_usd         numeric(8,2),
    fee_waiver      boolean,
    test_kind       text,
    test_date       text,
    job_summary     text,
    requirements    jsonb NOT NULL DEFAULT '[]'::jsonb,
    tier            text NOT NULL DEFAULT 'ai',   -- ai until a reviewer confirms (reviewed)
    model           text,
    prompt_version  text,
    extracted_at    timestamptz,
    PRIMARY KEY (exam_key, notice_year)
)
"""

READ_SQL = """SELECT exam_key, notice_year, status, sha256, fee_usd, fee_waiver, test_kind, test_date,
                     job_summary, requirements, tier, model, extracted_at
              FROM exam_notice WHERE status = 'ok'"""

# Each notice's check against its own text (read_pdf_text.py, modules/pdftext; owner
# 2026-10-29): field -> true (in the notice's text) | false | null. Read apart from the
# notices so a database without the table still serves every notice, unchecked.
CHECKS_SQL = "SELECT exam_key, notice_year, sha256, checks FROM exam_notice_check"
CHECKED = ("fee_usd", "fee_waiver", "test_kind", "test_date")


def _d(v):
    s = (v or "")[:10]
    try:
        return dt.date.fromisoformat(s) if s else None
    except ValueError:
        return None


def targets(windows: list[dict], today: dt.date) -> list[dict]:
    """The windows worth reading: open, ahead, or closed within LOOKBACK_DAYS, with a
    notice address. One per (exam key, notice year): a promotion twin shares its notice."""
    since = today - dt.timedelta(days=LOOKBACK_DAYS)
    seen, out = set(), []
    for w in windows:
        closed = _d(w.get("application_period_end_date"))
        if not w.get("noe_url") or not w.get("exam_key") or not w.get("notice_year"):
            continue
        if closed is not None and closed < since:
            continue
        k = (w["exam_key"], int(w["notice_year"]))
        if k not in seen:
            seen.add(k)
            out.append({"exam_key": k[0], "notice_year": k[1], "noe_url": w["noe_url"]})
    return out


def _text(v, limit):
    """Whitespace collapsed; cut at `limit` with an ellipsis, never silently mid-word."""
    s = " ".join(str(v or "").split())
    if not s:
        return None
    return s if len(s) <= limit else s[:limit - 1].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def clean(extracted: dict) -> dict:
    """The model's answer, bounded: a fee outside $0-$1,000 is dropped (no City exam fee
    is near it; a misread is likelier), strings trimmed, at most five requirements."""
    fee = extracted.get("fee_usd")
    try:
        fee = round(float(fee), 2) if fee is not None else None
    except (TypeError, ValueError):
        fee = None
    if fee is not None and not (0 <= fee <= 1000):
        fee = None
    reqs = [r for r in (_text(x, 350) for x in (extracted.get("requirements") or [])) if r][:5]
    waiver = extracted.get("fee_waiver")
    return {"fee_usd": fee, "fee_waiver": waiver if isinstance(waiver, bool) else None,
            "test_kind": _text(extracted.get("test_kind"), 80), "test_date": _text(extracted.get("test_date"), 120),
            "job_summary": _text(extracted.get("job_summary"), 600), "requirements": reqs}


def _checks(v) -> dict:
    if isinstance(v, str):                       # jsonb arrives as a string (see _list)
        try:
            v = json.loads(v)
        except ValueError:
            return {}
    return v if isinstance(v, dict) else {}


def attach(windows: list[dict], notices: list[dict], checks: list[dict] = ()) -> list[dict]:
    """Each /get/exams window with its notice's details (`notice`), or None. The tier
    travels with it, so a page draws the mark the data says (provenance-mark's rule).

    Where the notice's own text was read (exam_notice_check, for the SAME bytes the model
    read), a value the text does not carry is HELD: removed here, so no page, band or MCP
    answer shows it, and named in `provenance.held` for the review queue. `checked` says
    the remaining values were each found in the notice's text by a machine check.
    `text_sha256` is the key to the notice's text (/get/exams/notice-text/{sha256})."""
    by = {(n["exam_key"], int(n["notice_year"])): n for n in notices}
    ck = {(c["exam_key"], int(c["notice_year"])): c for c in checks or ()}

    def _list(v):
        # ⚠ asyncpg returns jsonb as a JSON STRING (no codec is registered): a string here
        # reached the page as `requirements` and its .map() threw, so the exams page drew
        # no cards (2026-10-28, live for minutes). Always a list of strings.
        if isinstance(v, str):
            try:
                v = json.loads(v)
            except ValueError:
                return []
        return [str(x) for x in v] if isinstance(v, list) else []
    for w in windows:
        k = (w.get("exam_key"), int(w["notice_year"])) if w.get("notice_year") else None
        n = by.get(k) if k else None
        if not n:
            w["notice"] = None
            continue
        c = ck.get(k)
        c = _checks(c["checks"]) if c and c.get("sha256") and c["sha256"] == n.get("sha256") else None
        tier = n.get("tier") or "ai"
        # A reviewer HELD this notice (the exam-notices queue): every value the model
        # read is hidden, the notice's own text stays. A machine check holds per field.
        held = list(CHECKED) + ["job_summary", "requirements"] if tier == "held" else \
            [f for f in CHECKED if c and c.get(f) is False]
        w["notice"] = {
            "fee_usd": float(n["fee_usd"]) if n.get("fee_usd") is not None else None,
            "fee_waiver": n.get("fee_waiver"), "test_kind": n.get("test_kind"), "test_date": n.get("test_date"),
            "job_summary": n.get("job_summary"), "requirements": _list(n.get("requirements")),
            "text_sha256": n.get("sha256") if c is not None else None,
            "provenance": {"tier": tier, "model": n.get("model"),
                           "read_at": str(n.get("extracted_at") or "")[:10],
                           "source": "DCAS Notice of Examination",
                           "checked": c is not None, "held": held},
        }
        for f in held:
            w["notice"][f] = [] if f == "requirements" else None
    return windows


PDF_MAGIC = re.compile(rb"^%PDF-")


def is_pdf(body: bytes) -> bool:
    """The notice address answers 200 with the site's app shell when no notice exists."""
    return bool(PDF_MAGIC.match(body[:8] if body else b""))
