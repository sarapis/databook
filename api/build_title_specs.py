"""Build `title_spec` and `title_promotion_edge` from DCAS's title specifications.

docs/TITLE-EXPLORER-PLAN.md §8 items 4-5 (step 6). The specs are 932 PDFs DCAS released
under FOIL. scripts/title-specs/extract_specs.py turned them into `api/seed/title_specs.csv`,
which is byte-identical to the title viewer's `app/public/extracted_data_full_fixed.csv`
(test_title_specs.py). scripts/title-specs/source-files.csv names every PDF by sha256.
This builder loads that CSV; it fetches nothing.

`title_spec`: one row per spec file. Columns:
- title_code: padded to 5. A managerial "M" prefix is dropped: M10007 is 10007. A blank
  code is taken from the file name.
- spec_code, title, effective_date, pages, source_file.
- duties, typical_tasks, qualifications, lines_of_promotion: the extracted text, unedited.
- stated_class: the jurisdictional class, ONLY where the spec's own text says
  "<class> Class". Stated on about a third of specs. Not shown until plan decision D12.
- managerial: the spec's header names the Managerial Service.

`title_promotion_edge`: (from_code, to_code, spec_file), from "Lines of Promotion", a block
of two columns, "From:" and "To:". The extraction's text interleaves them line by line
("From: Clerical Aide (10250) To: Principal Administrative # Office Machine Aide (11702)
Associate (10124) ..."), so the columns are read apart from the PDF, by position:
scripts/title-specs/extract_promotion_columns.py writes `seed/title_specs_promotion.csv`, one
row per spec with the block (`promotion_columns`). A column-read spec's edges are kept when
each side is "None" or names its titles by code; a side saying "None" beside a code, a side
naming something with no code, and a block the script could not split (`overflow`,
`continued`) are held for review, never guessed. A spec with no row there (the 11 scans), or
whose labels are not side by side (`unread`: stacked, so not interleaved), keeps the text
reading (`promotion`): clear only with at most one code a side.
Measured on the 922 specs with a code: interleaved (2026-10-22) 324 clear / 229 review / 369
none, 242 edges; by columns (2026-12-02) see test_the_columns_reading_measured_across_every_spec.

Dry run by default; by hand when the CSV changes:
`docker compose run --rm --no-deps -T api python build_title_specs.py --apply </dev/null`.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import datetime as dt
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from modules import dbcreds
except ImportError:                                  # pragma: no cover
    import dbcreds
try:
    from config import Config
except ImportError:
    Config = None

CSV_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seed", "title_specs.csv")
# The 11 scans the extraction found no text in, read by pdf-ocr (scripts/title-specs/
# ocr_scanned_specs.py). Each row replaces the seed's row for its file, or adds it.
OCR_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seed", "title_specs_ocr.csv")
# Each spec's Lines of Promotion read column by column from its PDF (extract_promotion_columns.py).
# Uniformed ranks (WORKSPACE-PLAN's ladder item 4): the Police ranks (Police Officer, Sergeant, Lieutenant, Captain)
# have no specification on file, so no Lines of Promotion (Fire, Correction and Sanitation do). Each step cites the City's own exam
# notice saying who may take the promotion exam (basis "notice"), or the owner's word ("owner").
# A "pending" row is a step not yet evidenced: listed for the owner, never loaded.
# The Workspace queue `title-ladder` (modules/reviewqueue.TitleLadderQueue) writes here too: a reviewer's
# reading of a specification held for review is basis "reviewed" (its `decided_for` names the spec's
# title), and "the specification states no line" is one "no-ladder" row, never loaded either.
RANKS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seed", "title_promotion_ranks.csv")
RANK_BASES = ("notice", "owner", "reviewed")
RANK_SKIPPED = ("pending", "no-ladder")
COLUMNS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seed", "title_specs_promotion.csv")
TABLES = ("title_spec", "title_promotion_edge")
CODE = re.compile(r"\(\s*(?:M\s*)?(\d{5}|\d{4}[A-Z])\s*\)")
CLASS = re.compile(r"\b(Non-?Competitive|Competitive|Exempt|Labor)\s+Class\b", re.I)


# ⚠ DOUBLE-ENCODED UTF-8. The seed CSV holds 95,749 characters that were saved as UTF-8,
# read back as Latin-1 and saved again ("Children’s" became "Childrenâ\x80\x99s", a no-break
# space "Â\xa0"): measured 2026-10-29. The CSV stays byte-identical to the title viewer's
# copy (test_the_seed_is_the_title_viewers_own_file), so the repair is here: each run that
# is a valid UTF-8 sequence read as Latin-1 is decoded once; anything else is left alone.
_MOJIBAKE = re.compile("[\xc2-\xdf][\x80-\xbf]|[\xe0-\xef][\x80-\xbf]{2}|[\xf0-\xf4][\x80-\xbf]{3}")
# DCAS's own typography, folded so search finds "full-time" and a quoted word.
_TYPO = str.maketrans({"\u2010": "-", "\u2011": "-", "\u02ba": '"', "\u02b9": "'", "\xad": None, "\ufb01": "fi"})


def _fix_one(m):
    try:
        return m.group().encode("latin-1").decode("utf-8")
    except UnicodeDecodeError:
        return m.group()


def unmangle(s):
    """Text with its double encoding undone and DCAS's hyphen and prime characters folded."""
    return _MOJIBAKE.sub(_fix_one, s or "").translate(_TYPO)


def _ws(s):
    return re.sub(r"\s+", " ", unmangle(s)).strip()


# ⚠ PAGE BREAKS. The extraction runs each page's running header and footer into the text
# ("... performs enforcement duties. C - X CODE NO. 70112 THE SANITATION SERVICE [010]
# R 03.21.2007 P AGE 2 OF 2 SANITATION WORKER (continued)"): measured 2026-10-26 in 730 of
# 932 typical-tasks fields, 407 qualifications, 158 duties and 6 lines of promotion. A
# header runs from the class marker ("C - X", "NC - X, PART I", "C - XI"; sometimes absent)
# through CODE NO. to "(continued)", then any "<section> (continued)" labels; a footer is a
# revision date and "PAGE n OF n". After _body, 72 of those 1,301 fields keep a header
# with no "(continued)" to end it, left as they are rather than cut by guess.
_HEADER = re.compile(r"(?:\bN?C\s*\S{0,3}\s*[XVI]{1,4}\b.{0,160}?)?C\s?O\s?D\s?E\s+NO\..{0,400}?\(\s*continued\s*\)"
                     r"(?:\s*[A-Z][^().]{0,60}?\(\s*continued\s*\))*", re.S)
_FOOTER = re.compile(r"\s*(?:\bR\.?\s*)?\b\d{1,2}\.\d{1,2}\.\d{4}\s+P\s?AGE\s+\d+\s+OF\s+\d+\b"
                     r"|\s*\bP\s?AGE\s+\d+\s+OF\s+\d+\b(?:\s+R\.?\s*\d{1,2}\.\d{1,2}\.\d{4}\b)?", re.I)


def _body(s):
    """One spec section's text without the page breaks' running headers and footers."""
    s = _HEADER.sub(" ", _ws(s))
    s = _FOOTER.sub(" ", s)
    s = re.sub(r"^\s*(?:[A-Z][^().]{0,60}?)?\(\s*continued\s*\)\s*", "", s)   # a field that starts mid-page
    return _ws(s)


def title_code(spec_code, file_name):
    c = re.sub(r"^[A-Z]\s*", "", (spec_code or "").strip().upper())
    if not c:
        c = os.path.splitext(os.path.basename(file_name or ""))[0].upper()
        c = re.sub(r"^[A-Z]\s*", "", c)
    return c.rjust(5, "0") if re.fullmatch(r"[0-9A-Z]{1,5}", c or "") else None


def effective(s):
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", (s or "").strip())
    if not m:
        return None
    try:
        return dt.date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
    except ValueError:
        return None


def stated_class(raw):
    m = CLASS.search(_ws(raw))
    if not m:
        return None
    k = m.group(1).lower().replace("-", "")
    return {"noncompetitive": "Non-competitive", "competitive": "Competitive",
            "exempt": "Exempt", "labor": "Labor"}[k]


def promotion(text):
    """('clear' | 'review' | None, from_codes, to_codes) for one spec's Lines of Promotion."""
    t = _ws(text)
    m = re.search(r"From\s*:(.*?)To\s*:(.*)$", t, re.I)
    if not m:
        return None, [], []
    fr, to = m.group(1), m.group(2)
    fc, tc = CODE.findall(fr), CODE.findall(to)
    to_none, fr_none = to.strip().lower().startswith("none"), fr.strip().lower().startswith("none")
    if (to_none and tc) or (fr_none and fc) or len(fc) > 1 or len(tc) > 1:
        return "review", fc, tc
    return "clear", fc, tc


# A side that states no title: "None", "None.", "* None" (a footnote mark), "To be determined", "N/A".
_NONE_SIDE = re.compile(r"^[\s*#†]*(?:none|n/?a|to be determined)\b", re.I)
# Several codes in one parenthesis: "(51012, 51014, 51015)" (10032.pdf).
_CODE_LIST = re.compile(r"\(\s*((?:\d{5}\s*,\s*)+\d{5})\s*\)")


def _side_codes(text):
    t = _ws(text)
    codes = CODE.findall(t)
    for m in _CODE_LIST.finditer(t):
        codes += re.findall(r"\d{5}", m.group(1))
    return t, codes


def promotion_columns(layout, from_text, to_text):
    """('clear' | 'review', from_codes, to_codes) for one spec's two columns, read apart.

    Clear when each side is "None" (or blank) or names its titles by code. Held when the
    block was not split (`layout` other than "columns"), when a side says "None" beside a
    code ("None (Maturation from Quality Assurance Specialist Trainee (34170))": a line, but
    not a promotion), or when a side names something with no code at all (a typo'd
    "(346l5)", a title left uncoded): its edges would be a partial ladder shown as whole."""
    if layout != "columns":
        return "review", [], []
    (ft, fc), (tt, tc) = _side_codes(from_text), _side_codes(to_text)
    for t, c in ((ft, fc), (tt, tc)):
        if _NONE_SIDE.match(t) and c:
            return "review", fc, tc
        if t and not c and not _NONE_SIDE.match(t):
            return "review", fc, tc
    return "clear", fc, tc


def load_columns(path=COLUMNS_PATH):
    """{file name: (layout, from, to)} from the column reading; {} when it is absent."""
    if not path or not os.path.exists(path):
        return {}
    return {r["File Name"]: (r["Layout"], r["From"], r["To"]) for r in _read(path)}


def _duties(text, qualifications):
    """The duties section alone. On 148 specs (2026-10-26) the extraction ran the rest of the
    spec into it: its Qualification Requirements, then the Lines of Promotion, each also in
    its own field (the tail repeated the qualifications field on all 148). Cut there."""
    d = _body(text)
    m = re.search(r"\bQualification Requirements\b", d)
    return _ws(d[:m.start()]) if m and qualifications else d


def _qualifications(text, promotion_field):
    """The qualifications alone. On 189 specs (2026-11-17) the extraction ran the Lines of
    Promotion into them ("... equivalent. Lines of Promotion None. This class of positions is
    ..."); every one also has its own Lines of Promotion field, so the tail is cut there."""
    q = _body(text)
    m = re.search(r"\bLines of Promotion\b", q)
    return _ws(q[:m.start()]) if m and promotion_field else q


def parse(rows, columns=None):
    """`columns`: {file: (layout, from, to)}; None loads the seed's, {} reads the text only."""
    columns = load_columns() if columns is None else columns
    specs, edges, counts = [], set(), {"clear": 0, "review": 0, "none": 0, "no_code": 0, "by_columns": 0}
    for r in rows:
        code = title_code(r.get("Title Code"), r.get("File Name"))
        if not code:
            counts["no_code"] += 1
            continue
        specs.append({
            "title_code": code, "spec_code": (r.get("Title Code") or "").strip() or None,
            "title": _ws(r.get("Job Title")) or None, "effective_date": effective(r.get("Effective Date")),
            "pages": int(r["Num Pages"]) if (r.get("Num Pages") or "").strip().isdigit() else None,
            "duties": _duties(r.get("Duties and Responsibilities"), _body(r.get("Qualification Requirements"))) or None,
            "typical_tasks": _body(r.get("Examples of Typical Tasks")) or None,
            "qualifications": _qualifications(r.get("Qualification Requirements"), _body(r.get("Lines of Promotion"))) or None,
            "lines_of_promotion": _body(r.get("Lines of Promotion")) or None,
            "stated_class": stated_class(r.get("Raw Text")),
            "managerial": "MANAGERIAL" in (r.get("Header 2") or "").upper() or (r.get("Title Code") or "").strip().upper().startswith("M"),
            "source_file": (r.get("File Name") or "").strip() or None,
            # Who read the text: NULL for the extraction, "pdf-ocr <commit>" for a scan.
            "read_by": (r.get("Read By") or "").strip() or None,
        })
        # A scan's text was read by pdf-ocr, not from these PDF words: it keeps the text reading.
        # "unread": the labels are not side by side (stacked, 31640.pdf), so the text is not
        # interleaved and its own reading stands.
        col = None if specs[-1]["read_by"] else columns.get(specs[-1]["source_file"])
        if col and col[0] != "unread":
            counts["by_columns"] += 1
            kind, fc, tc = promotion_columns(*col)
        else:
            kind, fc, tc = promotion(_body(r.get("Lines of Promotion")))
        counts[kind or "none"] += 1
        # The reading, kept: the `title-ladder` queue lists the specs held for review with it.
        specs[-1].update(ladder=kind or "none",
                         ladder_from=" ".join(c.rjust(5, "0") for c in fc) or None,
                         ladder_to=" ".join(c.rjust(5, "0") for c in tc) or None,
                         ladder_from_text=_ws(col[1]) or None if col and col[0] != "unread" else None,
                         ladder_to_text=_ws(col[2]) or None if col and col[0] != "unread" else None)
        if kind == "clear":
            for f in fc:
                if f.rjust(5, "0") != code:
                    edges.add((f.rjust(5, "0"), code, specs[-1]["source_file"]))
            for t in tc:
                if t.rjust(5, "0") != code:
                    edges.add((code, t.rjust(5, "0"), specs[-1]["source_file"]))
    # One row per (from, to): two specs can state the same line; the first file is kept.
    seen = {}
    for f, t, src in sorted(edges):
        seen.setdefault((f, t), src)
    return specs, [(f, t, src) for (f, t), src in seen.items()], counts


def load_ranks(path=RANKS_PATH):
    """The evidenced rank steps: [(from, to, basis, source_url)]. A row with a bad code, an unknown
    basis or (for a notice) no City URL fails the build: the list is hand-kept, so a typo is loud."""
    out = []
    if not path or not os.path.exists(path):
        return out
    for i, r in enumerate(_read(path), start=2):
        f, t, basis = (r.get("from_code") or "").strip(), (r.get("to_code") or "").strip(), (r.get("basis") or "").strip()
        url = (r.get("source_url") or "").strip() or None
        if basis in RANK_SKIPPED:
            continue
        if not (re.fullmatch(r"\d{5}|\d{4}[A-Z]", f) and re.fullmatch(r"\d{5}|\d{4}[A-Z]", t)) or f == t or basis not in RANK_BASES:
            raise ValueError(f"title_promotion_ranks.csv line {i}: bad row {r!r}")
        if basis == "notice" and not (url or "").startswith("https://a856-exams.nyc.gov/"):
            raise ValueError(f"title_promotion_ranks.csv line {i}: a notice row needs the notice's URL")
        out.append((f, t, basis, url))
    return out


def with_ranks(edges, ranks):
    """The spec edges as (from, to, spec_file, source, source_url), with the rank steps added; a
    rank step that a spec also states keeps the spec's row (the specification is the authority)."""
    out = {(f, t): (f, t, src, "spec", None) for f, t, src in edges}
    for f, t, basis, url in ranks:
        out.setdefault((f, t), (f, t, None, basis, url))
    return sorted(out.values())


SPEC_COLS = ("title_code", "spec_code", "title", "effective_date", "pages", "duties", "typical_tasks",
             "qualifications", "lines_of_promotion", "stated_class", "managerial", "source_file", "read_by",
             "ladder", "ladder_from", "ladder_to", "ladder_from_text", "ladder_to_text")
DDL = {
    "title_spec": """CREATE TABLE title_spec_new (
        title_code text NOT NULL, spec_code text, title text, effective_date date, pages int,
        duties text, typical_tasks text, qualifications text, lines_of_promotion text,
        stated_class text, managerial boolean, source_file text, read_by text,
        ladder text, ladder_from text, ladder_to text, ladder_from_text text, ladder_to_text text,
        built_at timestamptz NOT NULL DEFAULT now())""",
    "title_promotion_edge": """CREATE TABLE title_promotion_edge_new (
        from_code text NOT NULL, to_code text NOT NULL, spec_file text,
        source text NOT NULL DEFAULT 'spec', source_url text, built_at timestamptz NOT NULL DEFAULT now())""",
}


class _Rollback(Exception):
    def __init__(self, result):
        self.result = result


def _read(path):
    csv.field_size_limit(10 ** 9)
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as fh:
        return list(csv.DictReader(fh))


def load_rows(path=CSV_PATH, ocr_path=OCR_PATH):
    """The seed's rows, each scan read by pdf-ocr laid over the seed's row for its file."""
    rows = _read(path)
    ocr = {r["File Name"]: r for r in _read(ocr_path)} if ocr_path and os.path.exists(ocr_path) else {}
    out = [ocr.pop(r.get("File Name"), r) for r in rows]
    return out + list(ocr.values())


async def build(conn, apply: bool = False, rows=None, ranks=()) -> dict:
    specs, edges, counts = parse(rows if rows is not None else load_rows())
    spec_edges = len(edges)
    edges = with_ranks(edges, load_ranks() if rows is None else ranks)
    res = {"rows": {"title_spec": len(specs), "title_promotion_edge": len(edges)}, "lines": counts,
           "edges": {"spec": spec_edges, "ranks": len(edges) - spec_edges},
           "codes": len({s["title_code"] for s in specs}),
           "stated_class": sum(1 for s in specs if s["stated_class"])}
    try:
        async with conn.transaction():
            for t in TABLES:
                await conn.execute(f"DROP TABLE IF EXISTS {t}_new")
                await conn.execute(DDL[t])
            await conn.copy_records_to_table("title_spec_new", columns=list(SPEC_COLS),
                                             records=[tuple(s[c] for c in SPEC_COLS) for s in specs])
            await conn.copy_records_to_table("title_promotion_edge_new", columns=["from_code", "to_code", "spec_file", "source", "source_url"],
                                             records=edges)
            if not specs or not edges:
                raise _Rollback({"status": "fail", "error": "built no specs or no edges", **res})
            for t in TABLES:
                if await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", f"public.{t}"):
                    live = await conn.fetchval(f"SELECT count(*) FROM {t}")
                    if live and res["rows"][t] < live * 0.5:
                        raise _Rollback({"status": "fail", "error": f"refusing swap: {t} {res['rows'][t]} vs {live} live", **res})
            if not apply:
                raise _Rollback({"status": "dry-run", **res})
            for t in TABLES:
                await conn.execute(f"DROP TABLE IF EXISTS {t}")
                await conn.execute(f"ALTER TABLE {t}_new RENAME TO {t}")
            # No GRANT: the schema's default privileges give databook_mcp SELECT on
            # every table the api or postgres creates (split-postgres-roles-phase2.sh).
    except _Rollback as r:
        return r.result
    return {"status": "ok", **res}


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="swap the new tables in (default: dry run)")
    args = ap.parse_args()
    import asyncpg
    cfg = getattr(Config, "db", {}) if Config else {}
    conn = await asyncpg.connect(**dbcreds.settings(cfg))
    try:
        res = await build(conn, apply=args.apply)
    finally:
        await conn.close()
    for k, v in res.items():
        print(f"{k:13s}: {v}")
    if res["status"] == "fail":
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
