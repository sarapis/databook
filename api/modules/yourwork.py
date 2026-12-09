"""Where I work, the staff part of the Work tab (docs/WHERE-I-WORK-PLAN.md, WORKSPACE-PLAN §4): the
pure shaping behind GET /get/work/{title_code}/{org_id} and the Civil List finder (routers/work.py).

Every part is taken from the endpoint that OWNS its figure (CLAUDE.md "a figure has one owner"):
the title's rollups (/get/titles/{c}/profile, build_title_rollups), its pay spread and time to list,
the agency's budget stages (routers/budget_stages), its workforce (build_org_workforce) and its
profile, licences and web estate. Nothing is recomputed here; each part is cut down to what the page
shows, and a part that could not be read is `{"available": False}`, never a 0 or an empty list.

The person's own salary rate never comes here (WHERE-I-WORK-PLAN §2): the app places it on the bands.
"""
from __future__ import annotations

import re

# The finder (WHERE-I-WORK-PLAN §2, owner 2026-11-10): one agency, the newest Civil List year, a last
# name. The City publishes names as initials and a last name ("J R BREFERE"), so the last name is
# matched as a whole word (`\m…\M`, served by the name's trigram index), never as a fragment.
FIND_LIMIT = 40
NAME_RE = re.compile(r"^[A-Za-z][A-Za-z' -]{0,38}[A-Za-z]$")


def last_name(raw) -> str | None:
    """A last name as the finder may search it, upper-cased, or None. Letters, spaces, hyphens and
    apostrophes only (nothing a pattern could read as an operator), 2 to 40 characters."""
    v = re.sub(r"\s+", " ", str(raw or "").strip())
    return v.upper() if NAME_RE.match(v) else None


def initial(raw) -> str | None:
    """A first initial (the City publishes first names as one letter), or None."""
    v = str(raw or "").strip()
    return v[0].upper() if v[:1].isascii() and v[:1].isalpha() else None


def find_sql(rate_expr: str, with_initial: bool = False) -> str:
    """$1 org id, $2 Civil List year, $3 the last name (already checked by `last_name`); with
    `with_initial`, $4 the first initial, which narrows a common name (72 Smiths at DSS in 2025)."""
    return (
        f'SELECT trim("EMPLOYEE NAME") AS name, lpad(trim("TITLE CODE"), 5, \'0\') AS title_code, '
        f'"wegov-service-title-desc" AS title, {rate_expr} AS rate, "PAY CLASS" AS pay_class '
        'FROM civillist WHERE "wegov-org-id" = $1 AND "CALENDAR YEAR" = $2 '
        "AND \"EMPLOYEE NAME\" ~* ('\\m' || $3 || '\\M') "
        + ('AND upper(left(ltrim("EMPLOYEE NAME"), 1)) = $4 ' if with_initial else '')
        + f'ORDER BY 1, 2 LIMIT {FIND_LIMIT + 1}')


def found(rows, year) -> dict:
    """The finder's answer: the rows as the public Civil List shows them, capped, and whether more
    matched (the person then narrows nothing: they use the title picker instead)."""
    rows = list(rows or [])
    out = [{"name": r.get("name"), "title_code": r.get("title_code"), "title": r.get("title"),
            "rate": float(r["rate"]) if r.get("rate") is not None else None, "pay_class": r.get("pay_class")}
           for r in rows[:FIND_LIMIT]]
    return {"year": year, "rows": out, "more": len(rows) > FIND_LIMIT}


# ── the page's parts ─────────────────────────────────────────────────────────

def _off(reason: str) -> dict:
    return {"available": False, "reason": reason}


def job(profile, org_id, pay) -> dict:
    """My job: the title City-wide, this title at this agency, and the City-wide pay spread."""
    if not isinstance(profile, dict) or not profile.get("available") or not profile.get("summary"):
        return {"available": False, "title": None, "here": None, "pay_city": _off("not read")}
    s = profile["summary"]
    here = next((a for a in profile.get("agencies") or [] if str(a.get("org_id")) == str(org_id)), None)
    return {
        "available": True,
        "title": {"name": s.get("title"), "union": s.get("bargaining_unit") or s.get("union_description"),
                  "levels": s.get("levels"), "band": [s.get("band_min"), s.get("band_max")]
                  if s.get("band_min") is not None and s.get("band_max") is not None else None},
        "city": {"people": s.get("people"), "agencies": s.get("people_agencies"), "positions": s.get("positions"),
                 "provisionals": s.get("provisionals"), "cl_year": s.get("cl_year"), "ps_publication": s.get("ps_publication"),
                 "prov_date": s.get("prov_date")},
        # The agency's row absent is a FACT (the title is not in its newest Civil List or Position
        # Schedule), so it is None with `here_read` True, never zeros.
        "here": ({"people": here.get("people"), "positions": here.get("positions"),
                  "positions_mean": here.get("positions_mean"), "provisionals": here.get("provisionals"),
                  "open_postings": here.get("open_postings")} if here else None),
        "pay_city": (pay if isinstance(pay, dict) and pay.get("available") else _off("not read")),
    }


def step(r: dict, up: bool) -> dict:
    """One ladder step as the page draws it (titleanalysis.PROMOTES_TO_SQL / PROMOTES_FROM_SQL)."""
    out = {"title_code": r.get("title_code"), "title": r.get("title"), "people": r.get("people"),
           "source": r.get("source") or "spec", "source_url": r.get("source_url")}
    if up:
        out["next_exam_close"] = r.get("next_exam_close")
    return out


def career(profile, ttl) -> dict:
    """My career: the ladder (only where the spec was read clearly), the spec's own words, the exam
    schedule's dates for the title, its lists and the time to list."""
    if not isinstance(profile, dict) or not profile.get("available") or not profile.get("summary"):
        return {"available": False}
    s, spec = profile["summary"], profile.get("spec") or None
    lists = profile.get("lists")
    return {
        "available": True,
        # Each ladder step with where it came from: a specification's line ("spec", the default for a
        # table built before the rank steps) or a City exam notice ("notice", with its URL).
        "promotes_to": [step(r, True) for r in profile.get("promotes_to") or []],
        "promotes_from": [step(r, False) for r in profile.get("promotes_from") or []],
        # The spec's own "Lines of promotion" text, machine-read (the page marks it so).
        "spec": ({"lines_of_promotion": spec.get("lines_of_promotion"), "effective_date": spec.get("effective_date"),
                  "source_file": spec.get("source_file")} if spec else None),
        "exams": {"next_open": s.get("next_exam_open"), "next_close": s.get("next_exam_close"),
                  "last_close": s.get("last_exam_close"), "windows_5y": s.get("exam_windows_5y"),
                  "promotion_windows_5y": s.get("promo_windows_5y")},
        "lists": ({"active": len(lists), "eligibles": sum(int(r.get("names") or 0) for r in lists),
                   "newest_established": max((r.get("established") for r in lists if r.get("established")), default=None)}
                  if isinstance(lists, list) else _off("not read")),
        "time_to_list": ({"median_days": ttl.get("median_days"), "joined": ttl.get("joined"),
                          "closed_windows": ttl.get("closed_windows")}
                         if isinstance(ttl, dict) and ttl.get("available") else _off("not read")),
    }


def agency(org_id, org, budget, workforce) -> dict:
    """My agency: its name and head, the budget at each stage, and the three headcounts, each with
    its own meaning and source (WHERE-I-WORK-PLAN §3.3: they disagree, and are never one number)."""
    row = ((org or {}).get("rows") or [None])[0] if isinstance(org, dict) else None
    out = {"org_id": str(org_id), "name": (row or {}).get("name"), "type": (row or {}).get("type"),
           "head": ({"name": row.get("derived_head_name"), "title": row.get("derived_head_title")}
                    if row and row.get("derived_head_name") else None),
           "head_read": row is not None}
    if isinstance(budget, dict) and budget.get("available") and budget.get("stages"):
        out["budget"] = {"available": True, "fiscal_year": budget.get("fiscal_year"), "source": budget.get("source"),
                         "stages": {k: {"total": v.get("total"), "positions": v.get("positions"),
                                        "published": v.get("publication_date")}
                                    for k, v in budget["stages"].items() if isinstance(v, dict)}}
    else:
        out["budget"] = _off("not read")
    adopted = ((out["budget"].get("stages") or {}).get("Adopted") or {}) if out["budget"]["available"] else {}
    wf = workforce if isinstance(workforce, dict) and workforce.get("available") else None
    cl = (wf or {}).get("civil_list") or []
    fy = (wf or {}).get("fiscal_years") or []
    out["headcount"] = {
        "omb_adopted_positions": ({"fiscal_year": out["budget"].get("fiscal_year"), "positions": adopted.get("positions")}
                                  if adopted.get("positions") is not None else None),
        "civil_list": {"year": cl[-1].get("calendar_year"), "people": cl[-1].get("people")} if cl else None,
        "payroll": ({"fiscal_year": fy[-1].get("fiscal_year"), "people": fy[-1].get("people"),
                     "overtime": fy[-1].get("ot"), "gross": fy[-1].get("gross")} if fy else None),
        "workforce_read": wf is not None,
    }
    return out


def systems(lic, estate) -> dict:
    """What the agency pays for (never what this person uses): its software contracts and publishers,
    and its websites. Rankings stay on the Digital tab (FamilyRank), which the page links to."""
    s = (lic or {}).get("summary") if isinstance(lic, dict) and lic.get("available") else None
    e = estate if isinstance(estate, dict) and estate.get("available") else None
    return {
        "licences": ({"available": True, "contracts": s.get("contracts"), "publishers": s.get("families"),
                      "vendors": s.get("vendors")} if isinstance(s, dict) else _off("not read")),
        "web_estate": ({"available": True, "hosts": len(e.get("hosts") or []),
                        "scanned": (e.get("scan") or {}).get("scanned")} if e else _off("not read")),
    }
