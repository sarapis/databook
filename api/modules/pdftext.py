"""Text read from City PDFs by pdf-ocr, keyed by each PDF's SHA-256 (owner, 2026-10-29).

pdf-ocr (Symbiosis Lab, MIT; built from a pinned commit in api/Dockerfile.pdfocr) reads one
PDF into plain paragraphs, by OCR where a page has no text layer, with a link to each page
from page 2 on. The same bytes always give the same text. It runs only in the `pdf-ocr` job
image (read_pdf_text.py), on bytes Databook already fetched and archived; it makes no network
call. The text is DERIVED (Calculated), never the City's own words as published.

The first use is a CHECK ON THE MODEL that reads the Notices of Examination
(modules/examnotices): every fee, test kind and test date the model reports should appear in
the notice's own text. A value that does not is recorded as unsupported, so it can be held
for review; a value the AI mark only warns about becomes one a person is shown. The pages do
not read this yet: the first run measures how often the model's values are supported.

Dependency-free on purpose, so tests load it by path.
"""
from __future__ import annotations

import json
import re
import subprocess

READER = "pdf-ocr"
TIMEOUT_S = 600                         # a 114-page scan took 175 s in the author's corpus run

DDL = """
CREATE TABLE IF NOT EXISTS pdf_text (
    sha256          text PRIMARY KEY,       -- the PDF's exact bytes (archived under it)
    reader          text NOT NULL,          -- pdf-ocr
    reader_commit   text NOT NULL,          -- the source commit the image was built from
    kind            text NOT NULL,          -- derived | skip
    skip_reason     text,
    text            text,                   -- plain paragraphs, page links from page 2 on
    title           text,                   -- the reader's guess: never shown as the City's
    doc_date        date,
    description     text,                   -- "<n> pages[, scanned|, partly scanned]"
    pages           int,
    scanned         text,                   -- no | partly | yes
    read_at         timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS exam_notice_check (
    exam_key        text NOT NULL,
    notice_year     int  NOT NULL,
    sha256          text NOT NULL,          -- the notice bytes the check read
    prompt_version  text,                   -- the model reading it checked against
    checks          jsonb NOT NULL,         -- field -> true (in the text) | false | null (not checked)
    checked_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (exam_key, notice_year)
);
"""

CHECKED = ("fee_usd", "fee_waiver", "test_kind", "test_date")    # job_summary, requirements: paraphrased


def run(binary: str, path: str, timeout: int = TIMEOUT_S) -> dict:
    """pdf-ocr's protocol: one JSON line in, one out. Raises on any other outcome."""
    p = subprocess.run([binary], input=json.dumps({"path": path}), capture_output=True,
                       text=True, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError(f"pdf-ocr exit {p.returncode}: {(p.stderr or '').strip()[:300]}")
    out = json.loads(p.stdout.strip().splitlines()[-1])
    if out.get("kind") not in ("derived", "skip"):
        raise RuntimeError(f"pdf-ocr answered kind={out.get('kind')!r}")
    return out


def row(out: dict, sha256: str, commit: str) -> dict:
    """pdf-ocr's answer as a `pdf_text` row."""
    facts = out.get("facts") or {}
    desc = facts.get("description") or ""
    m = re.match(r"(\d+) pages?", desc)
    scanned = "partly" if "partly scanned" in desc else ("yes" if "scanned" in desc else "no")
    return {"sha256": sha256, "reader": READER, "reader_commit": commit, "kind": out["kind"],
            "skip_reason": out.get("reason"), "text": (out.get("fragments") or {}).get("text"),
            "title": facts.get("title"), "doc_date": facts.get("date"), "description": desc or None,
            "pages": int(m.group(1)) if m else None, "scanned": scanned if out["kind"] == "derived" else None}


_PAGE_LINK = re.compile(r"\[p\. \d+\]\([^)]*\)")
_QUOTES = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", " ": " "})


def norm(s: str) -> str:
    """Text as compared: no page links or markdown escapes, one kind of quote and dash,
    hyphen spacing and case ignored, whitespace collapsed."""
    s = _PAGE_LINK.sub(" ", s or "").replace("\\", "").translate(_QUOTES)
    s = re.sub(r"\s*-\s*", "-", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def _fee_in(fee: float, t: str) -> bool:
    whole = int(fee) if float(fee).is_integer() else None
    forms = [f"{fee:.2f}"] + ([str(whole)] if whole is not None else [])
    return any(re.search(rf"\$\s?{re.escape(f)}(?!\d|[.,]\d)|\b{re.escape(f)}\s?(?:dollars|usd)\b", t) for f in forms)


_MONTHS = "january|february|march|april|may|june|july|august|september|october|november|december"
_DATE = re.compile(rf"\b({_MONTHS})\s+(\d{{1,2}}),?\s+(\d{{4}})\b")


def _dates(s: str) -> set:
    return {(m, int(d), y) for m, d, y in _DATE.findall(s)}


def _test_kind_in(value: str, t: str) -> bool:
    """Every kind of test the model names, in the notice. Notices say "exam" where the model
    may say "test" (measured 2026-10-29: 37 of 48 misses), and the model joins two kinds the
    notice states apart ("a multiple-choice test" ... "a qualifying practical test")."""
    t2 = re.sub(r"\bexam(ination)?s?\b", "test", t)
    parts = [p.strip() for p in re.split(r"\band\b|,", norm(value)) if p.strip()]
    return bool(parts) and all(re.sub(r"\bexam(ination)?s?\b", "test", p) in t2 for p in parts)


def _test_date_in(value: str, t: str, head: int = 6) -> bool:
    """A test date the notice carries. When the model names full dates, EVERY one must be in
    the notice, however it worded the rest (it summarises ranges: 12 of 109, 2026-10-29).
    Otherwise its words must be, or, for a value cut at its length limit, their first `head`.
    ⚠ Never the first words alone when dates are named: "testing is expected to begin on" is
    in every notice, so that rule passed 67 of 109 values whose date had been changed."""
    v = norm(value).rstrip(".…")
    if not v:
        return False
    named = _dates(v)
    if named:
        return named <= _dates(t)
    cut = value.rstrip().endswith("…") or len(value) >= 115
    return v in t or (cut and " ".join(v.split()[:head]) in t)


def check(notice: dict, text: str) -> dict:
    """Each checked field: True if the notice's text carries it, False if not, None when the
    model reported nothing for it (nothing to check)."""
    t = norm(text)
    out = {}
    fee = notice.get("fee_usd")
    out["fee_usd"] = None if fee is None else _fee_in(float(fee), t)
    w = notice.get("fee_waiver")
    out["fee_waiver"] = ("waive" in t) if w else None      # an absence cannot be checked
    out["test_kind"] = _test_kind_in(notice["test_kind"], t) if notice.get("test_kind") else None
    out["test_date"] = _test_date_in(notice["test_date"], t) if notice.get("test_date") else None
    return out


def tally(checks: list[dict]) -> dict:
    """Per field: how many values were supported, unsupported, and not checked."""
    out = {}
    for f in CHECKED:
        vals = [c.get(f) for c in checks]
        out[f] = {"supported": vals.count(True), "unsupported": vals.count(False), "none": vals.count(None)}
    return out
