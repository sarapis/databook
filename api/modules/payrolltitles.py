"""Payroll by title: which civil-service title code a payroll title STRING is, at one agency.

NYC Open Data's Citywide Payroll (k397-673e, `payrolldata`) carries no title code, only a
title string, and its strings are not the Civil List's (`civillist` "TITLE CODE" +
"wegov-service-title-desc"). Measured 2026-12-02: 10251 is "CLERICAL ASSOCIATE MOST MAYORAL AG"
in payroll; 13632 "COMPUTER SPECIALIST (SOFTWARE)" is only "COMPUTER SPECIALIST"; Police
Officer's detectives are their own strings AND their own Civil List codes (7021B, 7021C). A
payroll figure under a title code therefore needs this crosswalk (WHERE-I-WORK-PLAN §3.1, step 4).

THIS MODULE OWNS THE RULES (pure stdlib, tested by path); build_payroll_title_crosswalk.py
gathers the evidence and writes the tables; routers/title_payroll.py serves the figures.

The evidence for one (payroll title string, org), strongest first, each recorded as `method`:

  people       the SAME PEOPLE: payroll rows joined to the newest Civil List on the agency's
               code (payroll's Payroll Number = the Civil List's AGENCY CODE) + first initial +
               middle initial + last name, keys unique on BOTH sides only. Confirmed when at
               least MIN_MATCHED of its people are found, they are at least MIN_COVERAGE of its
               people, and at least MIN_SHARE of them hold ONE code. `exact+people` when the
               string also names that code exactly.
  exact        the string equals ONE code's Civil List description (after `clean`).
  normalized   equal after folding punctuation and "&" (`norm`) to ONE code's description.
  prefix       the string is the START of ONE code's description (payroll truncates long
               titles). ⚠ Never confirmed on its own: it goes to review with its candidate.

⚠⚠ NEVER GUESSED. A string whose text names more than one code, whose matched people split
between codes, or whose few matched people disagree with its text, is `status='review'` with
the reason, never in the crosswalk. Only `status='confirmed'` rows ever reach a figure.
"""
from __future__ import annotations

import re

# The people rule's thresholds (measured 2026-12-02 on FY2026 x Civil List 2025: the three
# plan titles' strings hold 89-99.7% of their matched people in one code; see the PR).
MIN_MATCHED = 5        # fewer matched people than this is no people evidence at all
MIN_SHARE = 0.8        # of the matched people, the share that must hold the one code
MIN_COVERAGE = 0.5     # of the string's payroll people, the share that must be matched

# ⚠ THE MINIMUM CELL, the pay spread's (modules/payspread.MIN_CELL, PR #1525; WHERE-I-WORK-PLAN
# §9 Q4): fewer than 10 people at a title (City-wide or at one agency) returns NO figures, not
# even the count, which would itself be the small cell.
MIN_CELL = 10

CONFIRMED, REVIEW, UNMATCHED = "confirmed", "review", "unmatched"
STATUSES = (CONFIRMED, REVIEW, UNMATCHED)

# The two tables build_payroll_title_crosswalk.py writes and routers/title_payroll.py reads.
CROSSWALK_TABLE, PAY_TABLE = "payroll_title_crosswalk", "payroll_title_pay"


def pay_row_sql(table: str = PAY_TABLE) -> str:
    """One title code's figures: $1 the code, $2 an org id (text) or NULL for City-wide.
    Served by idx_payroll_title_pay_code_org (data_scheduler.TABLE_INDEXES)."""
    return (f"SELECT * FROM {table} WHERE title_code = $1 AND "
            "(CASE WHEN $2::text IS NULL THEN citywide ELSE NOT citywide AND org_id = $2::text END)")


def in_review_sql(table: str = CROSSWALK_TABLE) -> str:
    """How many (string, org) cases hold this code as their candidate, in review ($1, $2 as above)."""
    return (f"SELECT count(*)::int AS n FROM {table} WHERE title_code = $1 AND status = '{REVIEW}' "
            "AND ($2::text IS NULL OR org_id = $2::text)")


def clean(s) -> str:
    """A title string as both sources compare it: upper case, trimmed, single spaces."""
    return re.sub(r"\s+", " ", str(s or "")).strip().upper()


def norm(s) -> str:
    """`clean`, then "&" read as AND and every other punctuation mark as a space."""
    t = clean(s).replace("&", " AND ")
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9 ]", " ", t)).strip()


# A prefix counts only from this length: payroll cuts long titles mid-word ("… MOST MAYORAL AG"),
# while a short string ("CLERK") is the start of dozens of titles.
PREFIX_MIN = 20


class TextIndex:
    """The Civil List's descriptions, indexed once for `candidates` (1,600 strings x 2,500 codes)."""

    def __init__(self, descs):
        """`descs`: (code, description) pairs, or a {code: description} dict. A code may
        appear with several descriptions; a description may name several codes."""
        items = descs.items() if isinstance(descs, dict) else descs
        self.by_clean, self.by_norm, self.norms = {}, {}, []
        for code, d in items:
            if not code or not clean(d):
                continue
            self.by_clean.setdefault(clean(d), set()).add(code)
            self.by_norm.setdefault(norm(d), set()).add(code)
        self.norms = sorted(self.by_norm.items())

    def candidates(self, title) -> tuple:
        """(method, codes) from the title's TEXT alone: the first rule that finds any code,
        (None, ()) when none does."""
        c, n = clean(title), norm(title)
        if not c:
            return None, ()
        if c in self.by_clean:
            return "exact", tuple(sorted(self.by_clean[c]))
        if n in self.by_norm:
            return "normalized", tuple(sorted(self.by_norm[n]))
        if len(n) >= PREFIX_MIN:
            pre = set()
            for d, codes in self.norms:
                if len(d) > len(n) and d.startswith(n):
                    pre |= codes
            if pre:
                return "prefix", tuple(sorted(pre))
        return None, ()


def text_candidates(title, descs) -> tuple:
    """`TextIndex(descs).candidates(title)`, for one string."""
    return TextIndex(descs).candidates(title)


def decide(people: int, code_counts: dict, text_method, text_codes) -> dict:
    """The crosswalk's verdict for one (payroll title string, org).

    people       distinct payroll people under the string at the org
    code_counts  {Civil List code: matched people holding it}
    text_*       `text_candidates`' answer for the string
    Returns {status, method, title_code, matched, share, reason}; `title_code` is the
    candidate (also on review rows, so a reviewer sees what the rules would have said)."""
    matched = sum(code_counts.values())
    top_code, top_n = (None, 0)
    if code_counts:
        top_code, top_n = sorted(code_counts.items(), key=lambda kv: (-kv[1], kv[0]))[0]
    share = (top_n / matched) if matched else None
    coverage = (matched / people) if people else 0.0
    text_codes = tuple(text_codes or ())
    out = {"matched": matched, "share": share}

    def verdict(status, method, code, reason):
        return {**out, "status": status, "method": method, "title_code": code, "reason": reason}

    if matched >= MIN_MATCHED:
        if share >= MIN_SHARE and coverage >= MIN_COVERAGE:
            method = "exact+people" if (text_method == "exact" and top_code in text_codes) else "people"
            return verdict(CONFIRMED, method, top_code,
                           f"{top_n} of {matched} matched people hold {top_code} ({matched} of {people} matched)")
        if share < MIN_SHARE:
            return verdict(REVIEW, "people", top_code,
                           f"matched people split: {top_n} of {matched} hold {top_code}")
        # Enough matched people agree, but they are a minority of the string's people: they
        # may not be typical of it. Only the text can then confirm, and only if they agree.

    if not text_codes:
        if matched:
            return verdict(REVIEW, "people", top_code,
                           f"no title text matches; only {matched} of {people} people matched")
        return verdict(UNMATCHED, None, None, "no title text matches and no person matched")
    if len(text_codes) > 1:
        return verdict(REVIEW, text_method, None,
                       f"{text_method} text names {len(text_codes)} codes: {', '.join(text_codes[:6])}")
    code = text_codes[0]
    agree = code_counts.get(code, 0)
    if matched and agree < MIN_SHARE * matched:
        return verdict(REVIEW, text_method, code,
                       f"{text_method} text names {code}, but {matched - agree} of {matched} matched people hold another code")
    if text_method == "prefix":
        return verdict(REVIEW, "prefix", code, f"the string is only the start of {code}'s title")
    return verdict(CONFIRMED, text_method, code,
                   f"{text_method} text names {code}" + (f"; {agree} of {matched} matched people agree" if matched else ""))


def figures(row, *, title_code: str, org_id=None, in_review: int = 0) -> dict:
    """The endpoint's payload from one `payroll_title_pay` row (None: no confirmed mapping).

    Under MIN_CELL people: no figures and no count (the count is the small cell)."""
    base = {"title_code": title_code, **({"org_id": org_id} if org_id is not None else {}),
            "in_review": int(in_review or 0)}
    if not row:
        return {"available": False, "reason": "no confirmed payroll title", **base}
    as_of = {"fiscal_year": row.get("fiscal_year"), "civil_list_year": row.get("cl_year"),
             "built_at": row.get("built_at")}
    if int(row.get("people") or 0) < MIN_CELL:
        return {"available": False, "reason": f"fewer than {MIN_CELL} people", "as_of": as_of, **base}

    def f(k):
        v = row.get(k)
        return float(v) if v is not None else None
    cl_people, covered = int(row.get("cl_people") or 0), int(row.get("cl_covered") or 0)
    return {"available": True, **base, "as_of": as_of,
            "people": int(row["people"]),
            "median_annual_base": f("median_annual_base"),
            "annual_records": int(row.get("annual_records") or 0),
            "regular": f("regular"), "overtime": f("overtime"), "other": f("other"),
            "total_pay": f("total_pay"),
            "strings": int(row.get("strings") or 0),
            "coverage": {"civil_list_people": cl_people, "covered_people": covered,
                         "share": (covered / cl_people) if cl_people else None}}
