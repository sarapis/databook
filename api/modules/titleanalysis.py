"""Filtering civil service titles by how the City uses them: the ONE query behind the
`/titles` explorer, the Civil Service Reform site's "Low-paying titles" Page, the
`/get/titles/analysis` endpoint and MCP `find_titles` (docs/TITLE-EXPLORER-PLAN.md
§8-9, S1). It reads only the rollups build_title_rollups writes (`title_summary`,
`title_agency`), so every reader prints the same figure.

Pay is the Position Schedule's BUDGETED mean for full-time positions, weighted by
positions across agencies (`title_summary.positions_mean`): not pay received. A
title with no budgeted positions has no pay, so a pay filter (`min_pay`/`max_pay`)
leaves it out, and every reader says so. BESIDE it (owner decision D21, 2026-10-23),
`salaried_mean_pay`: the mean annual rate of the salaried people on the newest Civil
List whose rate is within the title's published band, part-time annual staff included
(2026-10-31: rates outside the band are left out; build_title_rollups' SALARIED MEAN PAY)
(`min_salary`/`max_salary` filter on it). Budgeted
pay stays the default pay filter and the Low-paying titles Page's threshold.

Room to grow (the agency users' three tests, in order): the title's pay band (`band_min`,
`band_max`, annual rates from the titles dataset), its levels (`levels`), and its promotion
paths reachable by exam (`promotes_to`, `promotes_to_examined`).

Only titles in the City's titles list by default (`listed`, default 1; the agency users,
2026-10-27): `listed=0` brings back the Transit Authority's, CUNY's and DOE's own codes,
labelled "Unnamed in City data · held at …" where no City dataset names them.

Size is SALARIED staff by default (`staff=salaried`: people on the Civil List whose rate
is an annual figure, build_title_rollups.SALARIED_MIN), everyone on the Civil List with
`staff=all` (part-time, hourly and per-session staff included). The agency users asked
for that default on 2026-10-23: 11,466 hourly poll-site Monitors led the list by people.

Exams (the agency users' answers, 2026-10-23): `exam_windows_5y` is one window per (title,
opened, closed), so a promotion exam and its open-competitive twin count once;
`promo_windows_5y` says how many had a promotion exam. `examined=1` keeps the titles with any
list, exam window, ended list or certification on record (`ever_examined`): the stand-in for
the competitive class, which the City does not publish. `eligibles_per_vacancy` is people who
passed (names on active lists) per vacancy named in certification requests.

Dependency-free so tests load it by path (conftest mocks `modules`).
"""
from __future__ import annotations

import importlib.util as _ilu
import os as _os
import re

# modules/orgname (an org's shown name: one owner), by its path: this module is loaded by path.
_spec = _ilu.spec_from_file_location("_orgname_ta", _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "orgname.py"))
_orgname = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_orgname)

# Sort keys a caller may name -> the column. Anything else is refused, never interpolated.
SORTS = {
    "people": "s.people", "positions": "s.positions", "agencies": "s.agencies",
    "pay": "s.positions_mean", "provisionals": "s.provisionals", "open_postings": "s.open_postings",
    "lists": "s.lists", "time_to_list": "s.ttl_median_days", "title": "s.title", "code": "s.title_code",
    "exams_5y": "s.exam_windows_5y", "placed_5y": "s.list_names_5y", "list_life": "s.list_life_days", "names_per_vacancy": "s.names_per_vacancy",
    "promo_5y": "s.promo_windows_5y", "passed_per_vacancy": "s.eligibles_per_vacancy",
    "salary": "s.salaried_mean_pay", "band": "(s.band_max - s.band_min)", "levels": "s.levels",
    "promotes_to": "s.promotes_to_examined",
}
# What "size" counts: the title_summary / title_agency column. `people` (the sort key, the
# min/max filters, the totals and each share) reads the chosen one.
STAFF = {"salaried": "salaried", "all": "people"}
MAX_LIMIT = 500
CSV_LIMIT = 5000

COLUMNS = ("title_code", "title", "held_at", "in_titles_dataset", "union_description", "people", "salaried",
           "people_agencies",
           "positions", "positions_agencies", "agencies", "positions_mean", "provisionals", "open_postings",
           "lists", "ttl_median_days", "next_exam_close", "last_exam_close",
           "exam_windows_5y", "promo_windows_5y", "ever_examined", "list_life_days", "names_per_vacancy",
           "list_eligibles", "list_names_5y", "cert_vacancies_5y", "eligibles_per_vacancy",
           "salaried_mean_pay", "levels", "band_min", "band_max", "promotes_to", "promotes_to_examined")


class FilterError(ValueError):
    """A filter the caller sent that is not one we accept; its message is safe to show."""


def _int(v, name, lo=0, hi=10**9):
    if v in (None, ""):
        return None
    try:
        n = int(float(v))
    except (TypeError, ValueError):
        raise FilterError(f"{name} must be a number")
    if not lo <= n <= hi:
        raise FilterError(f"{name} must be between {lo:,} and {hi:,}")
    return n


def _bool(v):
    return str(v).strip().lower() in ("1", "true", "yes", "on") if v not in (None, "") else False


def parse(args: dict) -> dict:
    """The filters from a query string (or tool arguments), validated."""
    f = {
        "q": (str(args.get("q") or "").strip()[:80]) or None,
        "duties": (str(args.get("duties") or "").strip()[:80]) or None,
        "agency": _int(args.get("agency"), "agency", 1, 10**12),
        "not_at_agency": _bool(args.get("not_at_agency")),
        "union": (str(args.get("union") or "").strip()[:80]) or None,
        "min_people": _int(args.get("min_people"), "min_people"),
        "max_people": _int(args.get("max_people"), "max_people"),
        "min_pay": _int(args.get("min_pay"), "min_pay"),
        "max_pay": _int(args.get("max_pay"), "max_pay"),
        "min_salary": _int(args.get("min_salary"), "min_salary"),
        "max_salary": _int(args.get("max_salary"), "max_salary"),
        "min_agencies": _int(args.get("min_agencies"), "min_agencies"),
        "single_agency": _bool(args.get("single_agency")),
        "has_postings": _bool(args.get("has_postings")),
        "has_list": _bool(args.get("has_list")),
        "no_exam_5y": _bool(args.get("no_exam_5y")),
        "examined": _bool(args.get("examined")),
        "listed": _bool(args.get("listed", "1")),
        "in_use": _bool(args.get("in_use", "1")),
    }
    staff = str(args.get("staff") or "salaried").strip().lower()
    if staff not in STAFF:
        raise FilterError(f"staff must be one of: {', '.join(STAFF)}")
    f["staff"] = staff
    sort = str(args.get("sort") or "people").strip().lower()
    if sort not in SORTS:
        raise FilterError(f"sort must be one of: {', '.join(SORTS)}")
    f["sort"] = sort
    f["dir"] = "ASC" if str(args.get("dir") or "").lower() == "asc" else "DESC"
    f["limit"] = _int(args.get("limit"), "limit", 1, CSV_LIMIT) or 50
    f["offset"] = _int(args.get("offset"), "offset", 0, 10**6) or 0
    return f


def size(f: dict, alias: str = "s") -> str:
    """The column that counts a title's people under the chosen `staff`."""
    return f"{alias}.{STAFF[f.get('staff') or 'salaried']}"


def order_by(f: dict) -> str:
    col = size(f) if f["sort"] == "people" else SORTS[f["sort"]]
    return f"{col} {f['dir']} NULLS LAST, s.title_code"


def where(f: dict) -> tuple[str, list]:
    """(SQL condition over title_summary `s`, params). Every value is a bound parameter."""
    cond, params = [], []

    def p(v):
        params.append(v)
        return f"${len(params)}"

    if f.get("q"):
        t = f["q"]
        if re.fullmatch(r"[0-9A-Za-z]{4,5}", t) and any(c.isdigit() for c in t):
            cond.append(f"(s.title_code = {p(t.upper().rjust(5, '0'))} OR s.title ILIKE {p('%' + t + '%')})")
        else:
            cond.append(f"s.title ILIKE {p('%' + t + '%')}")
    # Words in the title's DCAS specification (build_title_specs): duties, typical tasks
    # or qualification requirements. A title with no released spec cannot match.
    if f.get("duties"):
        w = p('%' + f["duties"] + '%')
        cond.append(f"EXISTS (SELECT 1 FROM title_spec t WHERE t.title_code = s.title_code AND "
                    f"(t.duties ILIKE {w} OR t.typical_tasks ILIKE {w} OR t.qualifications ILIKE {w}))")
    if f.get("agency"):
        used = (f"EXISTS (SELECT 1 FROM title_agency a WHERE a.title_code = s.title_code AND a.org_id = {p(f['agency'])} "
                "AND (coalesce(a.people, 0) > 0 OR coalesce(a.positions, 0) > 0))")
        cond.append(f"NOT {used} AND s.agencies > 0" if f.get("not_at_agency") else used)
    if f.get("union"):
        cond.append(f"s.union_description ILIKE {p('%' + f['union'] + '%')}")
    if f.get("min_people") is not None:
        cond.append(f"coalesce({size(f)}, 0) >= {p(f['min_people'])}")
    if f.get("max_people") is not None:
        cond.append(f"coalesce({size(f)}, 0) <= {p(f['max_people'])}")
    # ⚠ A pay filter needs a pay: a title with no budgeted positions has none and is left out.
    if f.get("min_pay") is not None:
        cond.append(f"s.positions_mean >= {p(f['min_pay'])}")
    if f.get("max_pay") is not None:
        cond.append(f"s.positions_mean < {p(f['max_pay'])}")
    # The Civil List's salaried mean: a title with no salaried staff has none and is left out.
    if f.get("min_salary") is not None:
        cond.append(f"s.salaried_mean_pay >= {p(f['min_salary'])}")
    if f.get("max_salary") is not None:
        cond.append(f"s.salaried_mean_pay < {p(f['max_salary'])}")
    if f.get("min_agencies") is not None:
        cond.append(f"s.agencies >= {p(f['min_agencies'])}")
    if f.get("single_agency"):
        cond.append("s.agencies = 1")
    if f.get("has_postings"):
        cond.append("coalesce(s.open_postings, 0) > 0")
    if f.get("has_list"):
        cond.append("coalesce(s.lists, 0) > 0")
    if f.get("no_exam_5y"):
        cond.append("coalesce(s.exam_windows_5y, 0) = 0")
    # Examined at all (any list, exam window, ended list or certification on record): the
    # stand-in for the competitive class, which the City does not publish.
    if f.get("examined"):
        cond.append("s.ever_examined")
    # Only codes in the City's titles list (the default): the ones DCAS classifies and examines
    # (the DOE, CUNY and Transit codes it omits are mostly examined, if at all, by those employers).
    if f.get("listed"):
        cond.append("s.in_titles_dataset")
    if f.get("in_use"):
        cond.append("(coalesce(s.people, 0) > 0 OR coalesce(s.positions, 0) > 0)")
    return (" AND ".join(cond) or "TRUE"), params


def rows_sql(f: dict, limit: int | None = None) -> tuple[str, list]:
    cond, params = where(f)
    n = len(params)
    sql = (f"SELECT {', '.join('s.' + c for c in COLUMNS)} FROM title_summary s WHERE {cond} "
           f"ORDER BY {order_by(f)} LIMIT ${n + 1} OFFSET ${n + 2}")
    return sql, params + [limit or f["limit"], f["offset"]]


def totals_sql(f: dict) -> tuple[str, list]:
    """Totals over the matching titles, and each one's share of the City's Civil List people
    under the same `staff`. The denominator follows `listed` like the titles do (agency user's
    answer, 2026-10-31; Civil Service Reform T2): with the Transit Authority's, CUNY's and the
    DOE's own codes hidden (the default), they are in neither the totals nor the shares' base."""
    cond, params = where(f)
    col = STAFF[f.get("staff") or "salaried"]
    base = " WHERE in_titles_dataset" if f.get("listed") else ""
    sql = (f"SELECT count(*)::int AS titles, coalesce(sum(s.{col}), 0)::int AS people, "
           f"coalesce(sum(s.positions), 0)::int AS positions, "
           f"(SELECT coalesce(sum({col}), 0)::int FROM title_summary{base}) AS all_people, "
           f"count(*) FILTER (WHERE s.positions_mean IS NULL)::int AS without_pay, "
           f"count(*) FILTER (WHERE coalesce(s.exam_windows_5y, 0) = 0)::int AS without_exam_5y, "
           f"max(s.cl_year) AS cl_year, max(s.ps_publication) AS ps_publication, "
           f"max(s.prov_date) AS prov_date, max(s.jobs_as_of) AS jobs_as_of "
           f"FROM title_summary s WHERE {cond}")
    return sql, params


def agencies_sql(f: dict, top: int = 10) -> tuple[str, list]:
    """The agencies employing the most people in the matching titles (title_agency: one row
    per title x organisation)."""
    cond, params = where(f)
    col = size(f, "a")
    sql = (f"SELECT a.org_id, a.agency, sum({col})::int AS people, count(*)::int AS titles "
           f"FROM title_agency a JOIN title_summary s USING (title_code) "
           f"WHERE {cond} AND coalesce({col}, 0) > 0 "
           f"GROUP BY 1, 2 ORDER BY 3 DESC, 2 LIMIT ${len(params) + 1}")
    return sql, params + [top]


# The agencies the explorer's picker offers: every organisation with people or
# budgeted positions in any title, largest first.
# The agency is named by the register's shown name, read live (a board is "Manhattan Community
# Board 8", owner 2026-12-04), the rollup's stored text only for an org the register lacks.
AGENCY_OPTIONS_SQL = (
    "SELECT t.org_id, " + _orgname.sql("w", "t.agency") + " AS agency, t.people, t.titles FROM ("
    "SELECT org_id, max(agency) AS agency, coalesce(sum(people), 0)::int AS people, "
    "count(*)::int AS titles FROM title_agency WHERE org_id IS NOT NULL "
    "AND (coalesce(people, 0) > 0 OR coalesce(positions, 0) > 0) GROUP BY org_id) t "
    "LEFT JOIN wegov_orgs w ON w.id::bigint = t.org_id::bigint ORDER BY 2")


# The agency lens (an org's Workforce tab): the civil service titles one organisation
# uses, with its own people, positions and budgeted pay in each, the title's people
# City-wide and how many agencies share it. $1 = the org id.
AGENCY_LENS_SQL = (
    "SELECT a.title_code, s.title, s.in_titles_dataset, a.people, a.positions, a.positions_mean, "
    "s.people AS city_people, s.agencies, "
    "CASE WHEN s.people > 0 THEN round(100.0 * coalesce(a.people, 0) / s.people, 1) END AS share_of_title_pct "
    "FROM title_agency a JOIN title_summary s USING (title_code) "
    "WHERE a.org_id = $1::bigint AND (coalesce(a.people, 0) > 0 OR coalesce(a.positions, 0) > 0) "
    "ORDER BY a.people DESC NULLS LAST, a.positions DESC NULLS LAST, a.title_code LIMIT $2")
AGENCY_LENS_TOTALS_SQL = (
    "SELECT count(*)::int AS titles, count(*) FILTER (WHERE s.agencies = 1)::int AS only_here, "
    "coalesce(sum(a.people), 0)::int AS people, max(s.cl_year) AS cl_year, max(s.ps_publication) AS ps_publication "
    "FROM title_agency a JOIN title_summary s USING (title_code) "
    "WHERE a.org_id = $1::bigint AND (coalesce(a.people, 0) > 0 OR coalesce(a.positions, 0) > 0)")


# A title's specification and its lines of promotion (build_title_specs). The newest
# spec when a code has several. $1 = the padded title code.
SPEC_SQL = ("SELECT title, effective_date, pages, duties, typical_tasks, qualifications, lines_of_promotion, "
            "stated_class, managerial, source_file, read_by FROM title_spec WHERE title_code = $1 "
            "ORDER BY effective_date DESC NULLS LAST LIMIT 1")
# Only edges read unambiguously from the spec (build_title_specs.promotion); each with the
# destination's figures from title_summary, so a path shows openings and exams.
# `source`/`source_url` via to_jsonb: a table built before the rank steps (no such columns) reads
# them as NULL, i.e. a specification's line, instead of failing the profile.
_EDGE_SOURCE = "coalesce(to_jsonb(e)->>'source', 'spec') AS source, to_jsonb(e)->>'source_url' AS source_url, "
PROMOTES_TO_SQL = ("SELECT e.to_code AS title_code, coalesce(s.title, e.to_code) AS title, " + _EDGE_SOURCE + "s.people, s.open_postings, "
                   "s.next_exam_close, s.lists, s.positions_mean FROM title_promotion_edge e "
                   "LEFT JOIN title_summary s ON s.title_code = e.to_code WHERE e.from_code = $1 ORDER BY s.people DESC NULLS LAST")
PROMOTES_FROM_SQL = ("SELECT e.from_code AS title_code, coalesce(s.title, e.from_code) AS title, " + _EDGE_SOURCE + "s.people "
                     "FROM title_promotion_edge e LEFT JOIN title_summary s ON s.title_code = e.from_code "
                     "WHERE e.to_code = $1 ORDER BY s.people DESC NULLS LAST")


def share(people, all_people):
    return round(100.0 * people / all_people, 1) if all_people else None


# Promotion exams given on their own dates (agency user's answer, 2026-10-31; Civil Service
# Reform T3): the windows where EVERY exam given is a promotion exam, so there is no
# open-competitive twin. A window is one (title, opened, closed), as build_title_rollups counts
# them; a postponed or canceled exam was never given and is no part of one (its NOT_GIVEN);
# windows that closed in the last five years or are open now, as exam_windows_5y.
NOT_GIVEN = ("postponed", "canceled", "cancelled")
PROMOTION_ALONE_SQL = f"""
SELECT w.title_code, s.title, w.opened, w.closed,
       array_agg(DISTINCT w.exam_key ORDER BY w.exam_key) AS exam_keys
FROM exam_time_to_list w LEFT JOIN title_summary s ON s.title_code = w.title_code
WHERE coalesce(w.title_code, '') <> '' AND w.closed >= $1
  AND lower(trim(coalesce(w.kind, ''))) NOT IN ({", ".join(repr(k) for k in NOT_GIVEN)})
GROUP BY 1, 2, 3, 4
HAVING bool_and(lower(trim(coalesce(w.kind, ''))) = 'promotion')
ORDER BY w.closed DESC, w.title_code
"""
