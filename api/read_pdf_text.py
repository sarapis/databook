"""Read archived City PDFs into `pdf_text` with pdf-ocr, and check the exam notices' AI fields
against that text (modules/pdftext; owner 2026-10-29). Two sources:

- `exam-notices`: the Notices of Examination (build_exam_notices.py), then the AI-value check.
- `eepc`: the EEPC's reports (build_eepc_reports.py), for the agency Workforce tabs.
- `exam-windows`: the notices of exams DCAS's schedule leaves out (build_notice_windows.py),
  each parsed by rule (modules/noticewindows) into `examschedule_dcas`.

Runs ONLY in the `pdf-ocr` job image (api/Dockerfile.pdfocr), which carries pdf-ocr, pdfium
and Tesseract. It fetches nothing from the City: it reads each notice's exact bytes from the
raw-file archive by the SHA-256 `build_exam_notices.py` recorded, checks they still hash to
it, and reads them. A PDF already read by this reader commit is not read again.

    docker compose run --rm --no-deps pdf-ocr python read_pdf_text.py exam-notices </dev/null
    docker compose run --rm --no-deps pdf-ocr python read_pdf_text.py exam-notices --apply </dev/null
    docker compose run --rm --no-deps pdf-ocr python read_pdf_text.py eepc --apply </dev/null
    docker compose run --rm --no-deps pdf-ocr python read_pdf_text.py exam-windows --apply </dev/null

Dry run by default: reads and checks up to --limit notices and reports, writing nothing (no
DDL either). A run that leaves no notice with text exits non-zero. Run it after the weekly
notices job, so a new notice is read while its bytes are still in the archive's buffer.
Guarded by test_pdf_text.py and test_pdf_ocr_image.py.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import hashlib
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from modules import dbcreds, examnotices, noticewindows, pdftext, rawarchive
    from modules.errfmt import exc_str
except ImportError:                                  # pragma: no cover
    import dbcreds, examnotices, noticewindows, pdftext, rawarchive  # noqa: E401
    from errfmt import exc_str
try:
    from config import Config
except ImportError:
    Config = None

NOTICES_SQL = """SELECT exam_key, notice_year, sha256, fee_usd, fee_waiver, test_kind, test_date, prompt_version
                 FROM exam_notice WHERE status = 'ok' AND sha256 IS NOT NULL ORDER BY exam_key, notice_year"""


EEPC_SQL = """SELECT DISTINCT sha256 FROM eepc_report WHERE status = 'ok' AND sha256 IS NOT NULL
               AND org_id IS NOT NULL ORDER BY sha256"""


def _read(binary: str, body: bytes) -> dict:
    with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
        f.write(body)
        f.flush()
        return pdftext.run(binary, f.name)


def _reader():
    binary, commit = os.environ.get("PDF_OCR_BIN"), os.environ.get("PDF_OCR_COMMIT")
    if not binary or not os.path.isfile(binary) or not commit:
        return None, None
    return binary, commit


async def _already_read(conn, commit: str) -> dict:
    if not await conn.fetchval("SELECT to_regclass('public.pdf_text') IS NOT NULL"):
        return {}
    return {r["sha256"]: dict(r) for r in await conn.fetch(
        "SELECT sha256, kind, text FROM pdf_text WHERE reader = $1 AND reader_commit = $2", pdftext.READER, commit)}


async def _read_all(conn, todo: list[dict], binary: str, commit: str, apply: bool, stats: dict, texts: dict,
                    label=lambda d: d["sha256"][:12]) -> None:
    """Read each PDF in `todo` (dicts with sha256) from the archive into pdf_text."""
    for n in todo:
        sha = n["sha256"]
        body = await rawarchive.read_async(sha)
        if body is None:
            stats["not_archived"] += 1
            continue
        if hashlib.sha256(body).hexdigest() != sha:
            stats["hash_mismatch"] += 1
            print(f"[pdf text] {sha[:12]}: archived bytes do not hash to their key")
            continue
        try:
            out = await asyncio.get_running_loop().run_in_executor(None, _read, binary, body)
        except Exception as e:  # noqa: BLE001 - one unreadable PDF never stops the run
            stats["failed"] += 1
            print(f"[pdf text] {label(n)}: {exc_str(e)}")
            continue
        r = pdftext.row(out, sha, commit)
        stats["read" if r["kind"] == "derived" else "skipped"] += 1
        stats["scanned"] += r["scanned"] in ("yes", "partly")
        if r["kind"] == "derived":
            texts[sha] = r["text"]
        if apply:
            await conn.execute("""
                INSERT INTO pdf_text (sha256, reader, reader_commit, kind, skip_reason, text, title, doc_date,
                    description, pages, scanned, read_at)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8::text::date, $9, $10, $11, now())
                ON CONFLICT (sha256) DO UPDATE SET reader = EXCLUDED.reader, reader_commit = EXCLUDED.reader_commit,
                    kind = EXCLUDED.kind, skip_reason = EXCLUDED.skip_reason, text = EXCLUDED.text,
                    title = EXCLUDED.title, doc_date = EXCLUDED.doc_date, description = EXCLUDED.description,
                    pages = EXCLUDED.pages, scanned = EXCLUDED.scanned, read_at = EXCLUDED.read_at""",
                r["sha256"], r["reader"], r["reader_commit"], r["kind"], r["skip_reason"], r["text"], r["title"],
                r["doc_date"], r["description"], r["pages"], r["scanned"])


async def exam_notices(conn, apply: bool = False, limit: int | None = None) -> dict:
    binary, commit = _reader()
    if not binary:
        return {"status": "fail", "error": "not the pdf-ocr image (PDF_OCR_BIN / PDF_OCR_COMMIT unset)"}
    if not await conn.fetchval("SELECT to_regclass('public.exam_notice') IS NOT NULL"):
        return {"status": "fail", "error": "exam_notice is missing: run build_exam_notices.py first"}
    if apply:
        await conn.execute(pdftext.DDL)
    notices = [dict(r) for r in await conn.fetch(NOTICES_SQL)]
    have = await _already_read(conn, commit)
    stats = {"notices": len(notices), "already_read": 0, "read": 0, "scanned": 0, "skipped": 0,
             "not_archived": 0, "hash_mismatch": 0, "failed": 0}
    texts, todo = {}, []
    for n in notices:
        prev = have.get(n["sha256"])
        if prev:
            stats["already_read"] += 1
            if prev["kind"] == "derived":
                texts[n["sha256"]] = prev["text"]
        elif n["sha256"] not in (t["sha256"] for t in todo):
            todo.append(n)
    await _read_all(conn, todo[:limit] if limit else todo, binary, commit, apply, stats, texts,
                    label=lambda n: f"{n['exam_key']} ({n['notice_year']})")
    checks = []
    for n in notices:
        text = texts.get(n["sha256"])
        if text is None:
            continue
        c = pdftext.check(n, text)
        checks.append(c)
        if apply:
            await conn.execute("""
                INSERT INTO exam_notice_check (exam_key, notice_year, sha256, prompt_version, checks, checked_at)
                VALUES ($1, $2, $3, $4, $5::jsonb, now())
                ON CONFLICT (exam_key, notice_year) DO UPDATE SET sha256 = EXCLUDED.sha256,
                    prompt_version = EXCLUDED.prompt_version, checks = EXCLUDED.checks, checked_at = EXCLUDED.checked_at""",
                n["exam_key"], n["notice_year"], n["sha256"], n["prompt_version"], json.dumps(c))
    stats["checked"] = len(checks)
    if not checks:
        return {"status": "fail", "stats": stats, "error": "no notice has text to check"}
    return {"status": "ok" if apply else "dry-run", "stats": stats, "checks": pdftext.tally(checks)}


async def eepc(conn, apply: bool = False, limit: int | None = None) -> dict:
    """The EEPC's reports with a PDF and an org (build_eepc_reports.py), each read once per
    reader commit. A run that leaves no report with text exits non-zero."""
    binary, commit = _reader()
    if not binary:
        return {"status": "fail", "error": "not the pdf-ocr image (PDF_OCR_BIN / PDF_OCR_COMMIT unset)"}
    if not await conn.fetchval("SELECT to_regclass('public.eepc_report') IS NOT NULL"):
        return {"status": "fail", "error": "eepc_report is missing: run build_eepc_reports.py first"}
    if apply:
        await conn.execute(pdftext.DDL)
    shas = [r["sha256"] for r in await conn.fetch(EEPC_SQL)]
    have = await _already_read(conn, commit)
    stats = {"reports": len(shas), "already_read": 0, "read": 0, "scanned": 0, "skipped": 0,
             "not_archived": 0, "hash_mismatch": 0, "failed": 0}
    texts = {s: have[s]["text"] for s in shas if s in have and have[s]["kind"] == "derived"}
    stats["already_read"] = sum(1 for s in shas if s in have)
    todo = [{"sha256": s} for s in shas if s not in have]
    await _read_all(conn, todo[:limit] if limit else todo, binary, commit, apply, stats, texts)
    stats["with_text"] = len(texts)
    if not texts:
        return {"status": "fail", "stats": stats, "error": "no EEPC report has text"}
    return {"status": "ok" if apply else "dry-run", "stats": stats}


WINDOW_NOTICES_SQL = """SELECT exam_key, notice_year, noe_url, sha256, fetched_at, title_code, kind, list_established
                        FROM exam_window_notice WHERE status = 'ok' AND sha256 IS NOT NULL
                        ORDER BY notice_year, exam_key"""


async def exam_windows(conn, apply: bool = False, limit: int | None = None) -> dict:
    """The notices build_notice_windows.py fetched, each read once per reader commit, then
    parsed by rule. With --apply, `examschedule_dcas` is REBUILT from every notice that
    agrees with its list (noticewindows.accept), in one transaction (a notice with no text this
    run keeps the window an earlier run gave it), and each notice's
    verdict is kept on its exam_window_notice row. A run that yields no window exits non-zero."""
    binary, commit = _reader()
    if not binary:
        return {"status": "fail", "error": "not the pdf-ocr image (PDF_OCR_BIN / PDF_OCR_COMMIT unset)"}
    if not await conn.fetchval("SELECT to_regclass('public.exam_window_notice') IS NOT NULL"):
        return {"status": "fail", "error": "exam_window_notice is missing: run build_notice_windows.py --apply first"}
    if apply:
        await conn.execute(pdftext.DDL)
        await conn.execute(noticewindows.DDL)
    notices = [dict(r) for r in await conn.fetch(WINDOW_NOTICES_SQL)]
    have = await _already_read(conn, commit)
    stats = {"notices": len(notices), "already_read": 0, "read": 0, "scanned": 0, "skipped": 0,
             "not_archived": 0, "hash_mismatch": 0, "failed": 0}
    texts = {n["sha256"]: have[n["sha256"]]["text"] for n in notices
             if n["sha256"] in have and have[n["sha256"]]["kind"] == "derived"}
    stats["already_read"] = sum(1 for n in notices if n["sha256"] in have)
    todo, seen = [], set()
    for n in notices:
        if n["sha256"] not in have and n["sha256"] not in seen:
            seen.add(n["sha256"])
            todo.append(n)
    await _read_all(conn, todo[:limit] if limit else todo, binary, commit, apply, stats, texts,
                    label=lambda n: f"{n['exam_key']} ({n['notice_year']})")
    rows, verdicts, reasons, unread = [], [], {}, []
    for n in notices:
        text = texts.get(n["sha256"])
        if text is None:
            unread.append((n["exam_key"], n["notice_year"]))
            continue
        parsed = noticewindows.parse(text, n["exam_key"])
        why = noticewindows.accept(n, parsed)
        verdicts.append((n["exam_key"], n["notice_year"], "rejected" if why else "used", why))
        if why:
            kind = noticewindows.reason_kind(why)
            reasons[kind] = reasons.get(kind, 0) + 1
            continue
        rows.append(noticewindows.schedule_row(n, parsed, fetched=(n["fetched_at"] or dt.datetime.now()).date(),
                                               sha256=n["sha256"]))
    stats.update(windows=len(rows), rejected=len(verdicts) - len(rows), reasons=reasons, unread=len(unread))
    if not rows:
        return {"status": "fail", "stats": stats, "error": "no notice gave a window"}
    if apply:
        cols = list(rows[0])
        async with conn.transaction():
            # A notice this run has no text for (a failed read, a scan, past --limit) gave no verdict:
            # its window from an earlier run stays. Every other row is rebuilt from this run's verdicts
            # (review 2026-11-20 L20: the rebuild deleted them all and dropped those windows silently).
            await conn.execute(
                'DELETE FROM examschedule_dcas WHERE ("Examination Number", notice_year) NOT IN '
                '(SELECT k, y FROM unnest($1::text[], $2::int[]) AS u(k, y))',
                [k for k, _ in unread], [y for _, y in unread])
            await conn.executemany(
                "INSERT INTO examschedule_dcas ({}) VALUES ({})".format(
                    ", ".join(f'"{c}"' if c[0].isupper() else c for c in cols),
                    ", ".join(f"${i}" for i in range(1, len(cols) + 1))),
                [tuple(r[c] for c in cols) for r in rows])
            await conn.executemany(
                "UPDATE exam_window_notice SET parse_status = $3, parse_reason = $4 WHERE exam_key = $1 AND notice_year = $2",
                verdicts)
    return {"status": "ok" if apply else "dry-run", "stats": stats}


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", choices=["exam-notices", "eepc", "exam-windows"])
    ap.add_argument("--apply", action="store_true", help="write pdf_text and exam_notice_check (default: dry run)")
    ap.add_argument("--limit", type=int, help="read at most this many new PDFs")
    args = ap.parse_args()
    cfg = getattr(Config, "db", {}) if Config else {}
    import asyncpg
    conn = await asyncpg.connect(**dbcreds.settings(cfg))
    try:
        job = {"exam-notices": exam_notices, "eepc": eepc, "exam-windows": exam_windows}[args.source]
        res = await job(conn, apply=args.apply, limit=args.limit)
    finally:
        await conn.close()
    for k, v in res.items():
        print(f"{k:8s}: {v}")
    if res["status"] == "fail":
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
