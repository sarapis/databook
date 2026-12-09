"""Build the Title Explorer's two rollups: `title_agency` and `title_summary`.

docs/TITLE-EXPLORER-PLAN.md step 2. Every title figure the explorer prints (the
title page's Overview, the `/titles` explorer, the agency lens, the MCP tools) is
computed HERE, once, after load, so all of them print the same number. A per-title
query on every request is not an option: one title's per-agency Civil List count
took 234 ms on prod (2026-10-21), and the explorer lists 2,645 titles.

Each source is read at its NEWEST period only, and each row says which:

| figure | source | period |
|---|---|---|
| `people` | `civillist` | newest CALENDAR YEAR (one row per person per year, so rows = people) |
| `salaried` | `civillist` | the same rows whose SALARY RATE is an annual figure (>= SALARIED_MIN) |
| `salaried_mean_pay` | `civillist` | the mean SALARY RATE of those salaried rows; the summary's is weighted by people |
| `levels`, `band_min`, `band_max` | `nyccivilservicetitles` | its Assignment Levels, and the lowest Minimum / highest Maximum ANNUAL rate over them |
| `promotes_to`, `promotes_to_examined` | `title_promotion_edge` (build_title_specs) | unambiguous lines; destinations with a promotion exam window in 5 years |
| `positions`, min/mean/max | `positionschedule` | newest PUBLICATION DATE (budgeted, annual dollars) |
| `positions_mean` (summary) | the agencies' means weighted by positions | budgeted pay of full-time positions, not pay received |
| `provisionals` | `provisionals_by_title` (build_provisionals) | newest report date |
| `open_postings` | `nycjobs` | open on the build date: a Job ID, open while any listing is (the MCP rule) |
| active lists | `civillistactive` | the dataset IS the active lists |
| time to list, exam windows | `exam_time_to_list` (build_time_to_list) | its last weekly build |
| `ever_examined` | any active list, exam window, terminated list or certification on record | all on record |
| `title_list` (one row per active list) | `civillistactive`, one exam number = one list | the dataset IS the active lists |
| `postings_seen`, `last_posting_closed` | `job_posting_seen` (build_job_snapshot) | since `jobs_seen_since` (2026-03-17) |

⚠ SALARIED MEAN PAY AND ROOM TO GROW (owner decision D21 and the agency users' answers, 2026-10-23
and 2026-10-27; TITLE-EXPLORER-PLAN.md §11-12). `salaried_mean_pay` is the mean annual SALARY RATE of
the salaried rows on the newest Civil List (anyone who held the title that year, part-time annual
staff included) whose rate is WITHIN the title's published band; rates outside it are left out and
counted (`salaried_outside_band`), and a title with no published annual band keeps every rate
(agency user's answer, 2026-10-31, reversing D21's "kept"; Civil Service Reform T7). Beside it,
`salaried_min_pay` / `salaried_max_pay`: the lowest and highest rate actually paid, outliers
INCLUDED, the range "of those employed". All pay at the Civil List's rate, beside, never instead
of, the Position Schedule's budgeted `positions_mean`. "Room to grow" is the agency users'
three tests, in their order: a pay band wide enough for raises (`band_min`/`band_max`: annual rates
only, so an hourly line never widens it), a title with levels (`levels`), and promotion paths reachable
by exam (`promotes_to`: unambiguous lines of promotion; `promotes_to_examined`: how many of those
destinations had a Promotion exam window in five years, by `promo_windows_5y`).

⚠ EXAM WINDOWS (agency users' answers, 2026-10-23; TITLE-EXPLORER-PLAN.md §11). A promotion
exam is usually the SAME exam as the open-competitive one, given at the same time: at source
the twins share title code, opening and closing date under different exam keys (110 such
groups, 227 windows on prod, 2026-10-23). A window is therefore one (title, opened, closed),
never one exam key, so a twin is one window; `promo_windows_5y` counts the windows that had a
Promotion exam (with or without its open-competitive twin), for research. POSTPONED and
CANCELED exams were never given and count in neither. QIE windows count.

Title codes are padded with lpad(trim(code), 5, '0') on every source (CLAUDE.md).

⚠ AGENCY IDENTITY. A `title_agency` row is one title at one ORGANISATION, never one
spelling: the Civil List, provisionals and jobs carry org ids; the Position
Schedule's agency NAME resolves through modules/agencyalias (the one owner,
exact name first, then the curated seed). A name that resolves to nothing stays a
row of its own, keyed on the upper-cased name, with `org_id` NULL.

⚠ LISTS ARE PER TITLE, NOT PER AGENCY: 359,319 of civillistactive's 407,032 rows
(open-competitive lists) carry no agency. They are summed on `title_summary` only.

Tables (a few thousand rows each; title_summary keyed on title_code, title_agency
unindexed at 6,848 rows, as org_workforce_*):
- `title_agency`: title_code, org_id, agency, people, salaried, positions, positions_min,
  positions_mean (positions-weighted), positions_max, provisionals, open_postings.
- `title_summary`: one row per title code found in any source or in the titles
  dataset. Counts, agency counts, `held_at` (the organisation holding it most, which
  names a code no City source names), lists, time to list, the next and last exam
  window, and the period each figure is from (`cl_year`, `ps_publication`,
  `prov_date`, `jobs_as_of`).

Registered in data_scheduler.POST_INGEST_HOOKS on each source; build_time_to_list
calls it after its weekly swap. By hand:
`docker compose run --rm --no-deps api python build_title_rollups.py --apply`.
Guarded by test_title_rollups.py.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import os
import sys

import asyncpg

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from modules import cityday, dbcreds, examschedule, jobpostings, titlenames
except ImportError:                                  # pragma: no cover
    import cityday
    import dbcreds
    import examschedule
    import jobpostings
    import titlenames
try:
    from config import Config
except ImportError:
    Config = None

# title_name: each code's full name where the titles dataset cuts it at 30 characters
# (modules/titlenames, 2026-10-27); title_summary.title is that full name.
TABLES = ("title_agency", "title_summary", "title_list", "title_name")


def _code(col: str) -> str:
    return f"lpad(trim({col}), 5, '0')"


def _int(col: str) -> str:
    return f"nullif(regexp_replace(coalesce({col}, ''), '[^0-9]', '', 'g'), '')::numeric"


def _mdy(col: str) -> str:
    return (f"CASE WHEN trim({col}) ~ '^\\d{{1,2}}/\\d{{1,2}}/\\d{{4}}$' "
            f"AND pg_input_is_valid(trim({col}), 'date') THEN to_date(trim({col}), 'MM/DD/YYYY') END")


# ⚠ SALARY RATE mixes annual, daily and hourly rates by pay class, and no public
# dictionary names the classes. The rate's own scale separates them: on the 2025 Civil
# List every row is under $1,000 (hourly, daily, per session: pay classes X, K, N, U, P,
# W, E, O, L) or $16,185 and over (annual), save 50 of 292,165 rows between. "Salaried"
# is a person on an annual rate: the agency users' default size (2026-10-23: count
# salaried full-time staff by default, others on request). It cannot tell part-time
# annual from full-time; the pages say "salaried", never "full-time".
SALARIED_MIN = 10000


def _rate(col: str) -> str:
    return f"nullif(regexp_replace(coalesce({col}, ''), '[^0-9.]', '', 'g'), '')::numeric"


CL_YEAR_SQL = """SELECT max("CALENDAR YEAR") FROM civillist WHERE "CALENDAR YEAR" ~ '^\\d{4}$'"""
# Each person's rate against their title's published annual band (the band as BANDS_SQL reads
# it): the mean counts only rates within it; the range paid counts every salaried rate.
_IN_BAND = "(b.band_min IS NULL OR b.band_max IS NULL OR c.rate BETWEEN b.band_min AND b.band_max)"
CL_SQL = f"""
WITH band AS (
    SELECT {_code('"Title Code"')} AS code,
           min({_rate('"Minimum Salary Rate"')}) FILTER (WHERE {_rate('"Minimum Salary Rate"')} >= {SALARIED_MIN}) AS band_min,
           max({_rate('"Maximum Salary Rate"')}) FILTER (WHERE {_rate('"Maximum Salary Rate"')} >= {SALARIED_MIN}) AS band_max
    FROM nyccivilservicetitles WHERE trim("Title Code") <> '' GROUP BY 1),
cl AS (
    SELECT {_code('"TITLE CODE"')} AS code, nullif(trim("wegov-org-id"), '') AS org_id,
           upper(trim("AGENCY NAME")) AS agency, {_rate('"SALARY RATE"')} AS rate
    FROM civillist WHERE "CALENDAR YEAR" = $1 AND trim("TITLE CODE") <> '')
SELECT c.code, c.org_id, c.agency, count(*)::int AS people,
       count(*) FILTER (WHERE c.rate >= {SALARIED_MIN})::int AS salaried,
       count(*) FILTER (WHERE c.rate >= {SALARIED_MIN} AND {_IN_BAND})::int AS salaried_in_band,
       sum(c.rate) FILTER (WHERE c.rate >= {SALARIED_MIN} AND {_IN_BAND}) AS salaried_pay,
       min(c.rate) FILTER (WHERE c.rate >= {SALARIED_MIN}) AS salaried_min,
       max(c.rate) FILTER (WHERE c.rate >= {SALARIED_MIN}) AS salaried_max
FROM cl c LEFT JOIN band b ON b.code = c.code
GROUP BY 1, 2, 3
"""

PS_PUB_SQL = 'SELECT max("PUBLICATION DATE") FROM positionschedule'
# Mean is positions-weighted, so an agency's units combine into the agency's own mean.
PS_SQL = f"""
SELECT {_code('"TITLE CODE"')} AS code, trim("AGENCY NAME") AS agency,
       max(trim("TITLE CODE NAME")) AS name,
       sum({_int('"POSITIONS"')})::int AS positions,
       min({_int('"MINMUM SALARY"')}) AS pmin,
       sum({_int('"POSITIONS"')} * {_int('"MEAN SALARY"')}) AS pmean_x_n,
       max({_int('"MAXMUM SALARY"')}) AS pmax
FROM positionschedule
WHERE "PUBLICATION DATE" = $1 AND trim("TITLE CODE") <> ''
GROUP BY 1, 2
"""

PROV_DATE_SQL = "SELECT max(report_date) FROM provisionals_by_title"
PROV_SQL = """
SELECT title_code AS code, org_id, upper(trim(agency_name)) AS agency,
       sum(total)::int AS provisionals, max(title_description) AS title
FROM provisionals_by_title WHERE report_date = $1
GROUP BY 1, 2, 3
"""

# The one rule for an open posting (modules/jobpostings, shared with a title's Job
# Opportunities tab, whose total is this count): a posting is a Job ID; it is open while
# any of its listings is, and one with no Post Until date is open.
JOBS_SQL = f"""
WITH l AS (
    SELECT "Job ID" AS job_id, {jobpostings.TITLE_CODE_SQL} AS code, nullif(trim("wegov-org-id"), '') AS org_id,
           upper(trim("Agency")) AS agency, trim("Civil Service Title") AS title,
           {jobpostings.UNTIL_SQL} AS until, {jobpostings.NO_UNTIL_SQL} AS no_until
    FROM nycjobs WHERE trim(coalesce("Title Code No", '')) <> ''),
p AS (
    SELECT job_id, code, org_id, max(agency) AS agency, max(title) AS title
    FROM l GROUP BY job_id, code, org_id
    HAVING {jobpostings.open_having('$1')})
SELECT code, org_id, max(agency) AS agency, count(*)::int AS open_postings, max(title) AS title
FROM p GROUP BY code, org_id
"""

JOBS_PUBLISHED_SQL = "SELECT last_source_updated_at::date FROM dataset_registry WHERE table_name = 'nycjobs'"

LISTS_SQL = f"""
-- ⚠ "List No" is a CANDIDATE's place on the list, not a list: one list is one exam
-- number (counting (exam, list no) pairs read 3,721 lists for 10251, its eligibles).
SELECT {_code('"List Title Code"')} AS code, count(DISTINCT trim("Exam No"))::int AS lists,
       count(*)::int AS eligibles, max({_mdy('"Established Date"')}) AS newest_established,
       max(greatest({_mdy('"Anniversary Date"')}, {_mdy('"Extension Date"')})) AS latest_expiry,
       max(trim("List Title Desc")) AS title
FROM civillistactive WHERE trim(coalesce("List Title Code", '')) <> ''
GROUP BY 1
"""

# One row per ACTIVE LIST of a title: a list is one exam number (as LISTS_SQL counts it),
# so these rows' `names` sum to the summary's `list_eligibles` and their count is `lists`.
# A list whose agency is "OPEN COMPETITIVE" is open to the public; the others are an
# agency's promotional lists (the title page's Getting in timeline and Exams tab).
TITLE_LIST_SQL = f"""
SELECT {_code('"List Title Code"')} AS title_code, nullif(trim("Exam No"), '') AS exam_no,
       bool_or(upper(trim(coalesce("List Agency Desc", ''))) = 'OPEN COMPETITIVE') AS open_competitive,
       count(DISTINCT nullif(trim("List Agency Desc"), ''))::int AS list_agencies,
       min({_mdy('"Published Date"')}) AS published, min({_mdy('"Established Date"')}) AS established,
       max(greatest({_mdy('"Anniversary Date"')}, {_mdy('"Extension Date"')})) AS latest_expiry,
       count(*)::int AS names,
       -- Credits each name claims (a credit column is blank when not claimed): the Candidates tab.
       count(*) FILTER (WHERE trim(coalesce("Residency Credit", '')) <> '')::int AS residency,
       count(*) FILTER (WHERE trim(coalesce("Veteran Credit", '')) <> '')::int AS veteran,
       count(*) FILTER (WHERE trim(coalesce("Parent Lgy Credit", '')) <> ''
                           OR trim(coalesce("Sibling Lgy Credit", '')) <> '')::int AS legacy
FROM civillistactive WHERE trim(coalesce("List Title Code", '')) <> ''
GROUP BY 1, 2
"""

# How far each list's certifications reached (list_certification, build_list_outcomes): per
# title and exam, the certifications on record, the latest, and the highest list number any of
# them sent. `reached` is NULL until build_list_outcomes has run with that column (2026-10-27).
LIST_CERTS_SQL = """
SELECT title_code, exam_key, count(DISTINCT cert_issue_no)::int AS certs, max(certified) AS last_certified,
       floor(max(reached))::int AS reached
FROM list_certification WHERE title_code IS NOT NULL AND exam_key IS NOT NULL
GROUP BY 1, 2
"""


def with_certifications(list_rows, cert_rows):
    """Each active list with its certifications (certs, last_certified, reached). A list
    and its certifications meet on (title code, exam key): the active-lists dataset prints
    the raw exam number, the certifications its padded key (examschedule.exam_key). Pure."""
    by = {(r["title_code"], r["exam_key"]): r for r in cert_rows}
    out = []
    for r in list_rows:
        c = by.get((r["title_code"], examschedule.exam_key(r.get("exam_no")))) or {}
        out.append({**r, "certs": c.get("certs") or 0, "last_certified": c.get("last_certified"),
                    "reached": c.get("reached")})
    return out


# Every NYC Jobs posting Databook has seen for a title (build_job_snapshot: the source
# holds only live postings, so "the last posting" needs the snapshot). `last_closed` is
# the newest Post Until already past on the build date.
POSTINGS_SEEN_SQL = """
SELECT title_code AS code, count(*)::int AS postings_seen, max(posted) AS last_posted,
       max(post_until) FILTER (WHERE post_until < $1) AS last_closed
FROM job_posting_seen WHERE title_code IS NOT NULL GROUP BY 1
"""
SEEN_SINCE_SQL = "SELECT min(posted) FROM job_posting_seen"

TTL_SQL = """
SELECT title_code AS code, exam_key, kind, days, opened, closed FROM exam_time_to_list
WHERE coalesce(title_code, '') <> ''
"""

# How long a title's lists last: each (exam, title) list's first establishment to its
# last termination, from build_list_outcomes' aggregates (no names).
LIFE_SQL = """
SELECT title_code AS code, count(*)::int AS lists_terminated,
       percentile_disc(0.5) WITHIN GROUP (ORDER BY terminated - established)::int AS life_days
FROM (SELECT exam_key, title_code, min(established) AS established, max(terminated) AS terminated
      FROM list_terminated WHERE title_code IS NOT NULL AND established IS NOT NULL AND terminated IS NOT NULL
      GROUP BY 1, 2) x
GROUP BY 1
"""

# Names placed on the title's lists in five years (an agency user, 2026-11-14): every list
# ESTABLISHED since $1, still active (civillistactive, one row per name per list) or since
# ended (list_terminated, build_list_outcomes' aggregate `names`). NAMES, not people: a
# person on an open-competitive list and a promotion list is two names. An active list
# shows the names on it now, so a name appointed and removed may no longer be counted.
PLACED_ACTIVE_SQL = f"""
SELECT {_code('"List Title Code"')} AS code, count(*)::int AS names
FROM civillistactive WHERE trim(coalesce("List Title Code", '')) <> '' AND {_mdy('"Established Date"')} >= $1
GROUP BY 1
"""
PLACED_TERMINATED_SQL = """
SELECT title_code AS code, sum(names)::int AS names
FROM list_terminated WHERE title_code IS NOT NULL AND established >= $1
GROUP BY 1
"""

# Certifications in the last five years: each certification counted once per title
# (its figures are the certification's own, repeated on each row at source).
CERT_SQL = """
SELECT title_code AS code, count(*)::int AS certs, sum(no_certified)::int AS names, sum(no_vacancies)::int AS vacancies
FROM (SELECT DISTINCT ON (title_code, cert_issue_no) title_code, cert_issue_no, no_certified, no_vacancies
      FROM list_certification WHERE certified >= $1 AND title_code IS NOT NULL
      ORDER BY title_code, cert_issue_no) x
GROUP BY 1
"""

# Any certification ever on record (ever_examined); CERT_SQL's are the last five years only.
EVER_CERT_SQL = """
SELECT DISTINCT title_code AS code FROM list_certification WHERE title_code IS NOT NULL
"""

# exam_time_to_list.kind values that were never given (prod 2026-10-23: POSTPONED 23,
# CANCELED 23, Canceled 5). Compared case-folded.
NOT_GIVEN = ("postponed", "canceled", "cancelled")


def _given(w) -> bool:
    return (w.get("kind") or "").strip().lower() not in NOT_GIVEN


def _promotion(w) -> bool:
    return (w.get("kind") or "").strip().lower() == "promotion"


# Longer names for the cut ones (modules/titlenames owns the rule). Every publication of the
# Position Schedule, every provisionals report and exam: a title's full name does not change.
NAME_SOURCES = {
    "provisionals": f"""SELECT DISTINCT {_code('"Title Code"')} AS code, trim("Title Description") AS name
                        FROM provisionals WHERE length(trim("Title Description")) > {30}""",
    "positionschedule": f"""SELECT DISTINCT {_code('"TITLE CODE"')} AS code, trim("TITLE CODE NAME") AS name
                            FROM positionschedule WHERE length(trim("TITLE CODE NAME")) > {30}""",
    "examschedule": f"""SELECT DISTINCT {_code('"Title Code"')} AS code, trim("Examination Title") AS name
                        FROM examschedule WHERE length(trim("Examination Title")) > {30}""",
    # build_title_specs: title_code is already padded; the title carries its header (titlenames.HEADED).
    "title_spec": """SELECT DISTINCT title_code AS code, trim(title) AS name
                     FROM title_spec WHERE length(trim(title)) > 30""",
}
# Each source table's name in titlenames.CODED.
NAME_SOURCE_KEY = {"title_spec": "spec"}
# Researched full names, each with the page it came from (titlenames: first, still held to the rule).
CURATED_NAMES_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seed", "title_full_names.csv")


def curated_names(path=CURATED_NAMES_CSV):
    """{padded code: [full name]} from the curated file; a row without a source URL is ignored."""
    import csv
    out: dict[str, list] = {}
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            code, name, url = (r.get("title_code") or "").strip(), (r.get("full_name") or "").strip(), (r.get("source_url") or "").strip()
            if code and name and url.startswith(("https://", "http://")):
                out.setdefault(code.rjust(5, "0"), []).append(name)
    return out
PAYROLL_NAMES_SQL = """SELECT DISTINCT trim("Title Description") AS name FROM payrolldata
                       WHERE length(trim("Title Description")) > 30"""


TITLES_SQL = f"""
SELECT DISTINCT ON ({_code('"Title Code"')}) {_code('"Title Code"')} AS code,
       trim("Title Description") AS title, trim("Union Description") AS union_description,
       trim("Bargaining Unit Description") AS bargaining_unit
FROM nyccivilservicetitles WHERE trim("Title Code") <> ''
ORDER BY {_code('"Title Code"')}, "Assignment Level"
"""


# A title's levels and its pay band, from the City's titles dataset (one row per code and
# Assignment Level). Only ANNUAL rates (>= SALARIED_MIN) make the band: some lines publish an
# hourly or daily rate, which on one axis with a yearly one says nothing (App\Custom\TitleRates).
BANDS_SQL = f"""
SELECT {_code('"Title Code"')} AS code,
       count(DISTINCT nullif(trim("Assignment Level"), ''))::int AS levels,
       min({_rate('"Minimum Salary Rate"')}) FILTER (WHERE {_rate('"Minimum Salary Rate"')} >= {SALARIED_MIN}) AS band_min,
       max({_rate('"Maximum Salary Rate"')}) FILTER (WHERE {_rate('"Maximum Salary Rate"')} >= {SALARIED_MIN}) AS band_max
FROM nyccivilservicetitles WHERE trim("Title Code") <> ''
GROUP BY 1
"""

# The unambiguous lines of promotion build_title_specs reads from the specifications.
EDGES_SQL = "SELECT DISTINCT from_code, to_code FROM title_promotion_edge"


def _median(xs):
    xs = sorted(x for x in xs if x is not None)
    n = len(xs)
    if not n:
        return None
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def _key(org_id, agency):
    """One agency: its org id when it has one, else its upper-cased name."""
    return f"org:{int(org_id)}" if org_id not in (None, "") else f"name:{(agency or '').strip().upper()}"


def merge(*, today: dt.date, titles, cl, ps, ps_orgs, prov, jobs, lists, ttl, org_names,
          cl_year, ps_publication, prov_date, life=None, certs=None, certs_ever=None,
          postings=None, seen_since=None, full_names=None, bands=None,
          edges=None, placed=None, jobs_published=None) -> tuple[list[dict], list[dict]]:
    """The two tables' rows from each source's aggregate rows. Pure: tested on fixtures.

    `ps_orgs` is {Position Schedule agency name: org id} (agencyalias.resolve_many);
    `org_names` is {org id: the name its own page uses} (agencyalias.org_names)."""
    agency: dict[tuple, dict] = {}

    def row(code, org_id, name):
        oid = int(org_id) if org_id not in (None, "") else None
        k = (code, _key(oid, name))
        if k not in agency:
            agency[k] = {"title_code": code, "org_id": oid, "agency": org_names.get(oid) if oid else None,
                         "_name": (name or "").strip(), "people": None, "salaried": None, "_salaried_pay": None,
                         "_in_band": None, "_sal_min": None, "_sal_max": None,
                         "positions": None,
                         "positions_min": None, "_mean_x_n": None, "positions_max": None,
                         "provisionals": None, "open_postings": None}
        return agency[k]

    def add(r, f, v):
        if v is not None:
            r[f] = (r[f] or 0) + v

    for s in cl:
        r = row(s["code"], s["org_id"], s["agency"])
        add(r, "people", s["people"])
        add(r, "salaried", s.get("salaried"))
        add(r, "_salaried_pay", s.get("salaried_pay"))
        add(r, "_in_band", s.get("salaried_in_band"))
        for f, pick in (("_sal_min", min), ("_sal_max", max)):
            v = s.get("salaried_min" if f == "_sal_min" else "salaried_max")
            if v is not None:
                r[f] = v if r[f] is None else pick(r[f], v)
    for s in ps:
        r = row(s["code"], ps_orgs.get((s["agency"] or "").strip()), s["agency"])
        add(r, "positions", s["positions"])
        add(r, "_mean_x_n", s["pmean_x_n"])
        if s["pmin"] is not None:
            r["positions_min"] = s["pmin"] if r["positions_min"] is None else min(r["positions_min"], s["pmin"])
        if s["pmax"] is not None:
            r["positions_max"] = s["pmax"] if r["positions_max"] is None else max(r["positions_max"], s["pmax"])
    for s in prov:
        add(row(s["code"], s["org_id"], s["agency"]), "provisionals", s["provisionals"])
    for s in jobs:
        add(row(s["code"], s["org_id"], s["agency"]), "open_postings", s["open_postings"])

    out_agency = []
    for r in agency.values():
        n, x = r.pop("_mean_x_n"), r["positions"]
        r["positions_mean"] = round(float(n) / x, 2) if x and n else None
        pay = r.pop("_salaried_pay")
        r["_salaried_pay"] = pay           # kept for the summary's people-weighted mean, dropped below
        # Within the band only (salaried_in_band): see the module's SALARIED MEAN PAY.
        r["salaried_mean_pay"] = round(float(pay) / r["_in_band"], 2) if r["_in_band"] and pay else None
        # An org's own page name; else the source's own spelling (never re-cased).
        name = r.pop("_name")
        r["agency"] = r["agency"] or name or None
        out_agency.append(r)

    names = {c: t["title"] for c, t in titles.items()}
    for src in (prov, jobs, lists.values()):
        for s in src:
            if s.get("title"):
                names.setdefault(s["code"], s["title"])
    ps_names = {s["code"]: s.get("name") for s in ps if s.get("name")}

    by_code: dict[str, dict] = {}
    for r in out_agency:
        by_code.setdefault(r["title_code"], []).append(r)
    by_ttl: dict[str, list] = {}
    for w in ttl:
        by_ttl.setdefault(w["code"], []).append(w)

    life, certs, certs_ever, postings, bands = life or {}, certs or {}, set(certs_ever or ()), postings or {}, bands or {}
    five = today.replace(year=today.year - 5, day=min(today.day, 28))   # as _gather's
    summary = []
    for code in sorted(set(titles) | set(by_code) | set(lists) | set(by_ttl)):
        rs = by_code.get(code, [])
        t = titles.get(code) or {}
        lst = lists.get(code) or {}
        wins = by_ttl.get(code, [])
        # Never-given exams (POSTPONED, CANCELED) are not windows: never the next exam or
        # the last one. Time to list (`closed`) keeps every window, as the title's Exams tab
        # and the Time to hire method count them (/get/titles/{id}/time-to-list).
        given = [w for w in wins if _given(w)]
        closed = [w for w in wins if w["closed"] and w["closed"] < today]
        ahead = sorted((w for w in given if w["closed"] and w["closed"] >= today), key=lambda w: (w["opened"] or w["closed"]))
        last_given = max((w["closed"] for w in given if w["closed"] and w["closed"] < today), default=None)

        # One window per (opened, closed): a promotion exam and its open-competitive twin
        # are one window.
        recent = [w for w in given if w["closed"] and w["closed"] >= five]
        vacancies = (certs.get(code) or {}).get("vacancies")

        def total(f):
            vals = [r[f] for r in rs if r[f] is not None]
            return sum(vals) if vals else None

        # Budgeted mean pay across the City: each agency's positions-weighted mean,
        # weighted again by its positions (never a mean of the agencies' means).
        paid = [(r["positions_mean"], r["positions"]) for r in rs if r["positions_mean"] is not None and r["positions"]]
        city_mean = round(sum(m * n for m, n in paid) / sum(n for _, n in paid), 2) if paid else None
        # The Civil List's salaried mean: every salaried person's rate over every salaried
        # person, so it is weighted by people (never a mean of the agencies' means).
        sal_n = sum(r["_in_band"] or 0 for r in rs)          # within the band (SALARIED MEAN PAY)
        sal_pay = sum(float(r["_salaried_pay"] or 0) for r in rs)
        mins = [r["_sal_min"] for r in rs if r["_sal_min"] is not None]
        maxes = [r["_sal_max"] for r in rs if r["_sal_max"] is not None]
        band = bands.get(code) or {}

        # The organisation holding the title most: names a code no City source names
        # (the Transit Authority's and CUNY's codes: 648 of them on 2026-10-23).
        top = max(rs, key=lambda r: (r["people"] or 0, r["positions"] or 0), default=None)
        summary.append({
            "title_code": code,
            # The full name where the titles dataset cut it (title_name), else as published.
            "title": (full_names or {}).get(code) or names.get(code) or ps_names.get(code),
            "held_at": top["agency"] if top else None,
            "in_titles_dataset": code in titles,
            "union_description": t.get("union_description"),
            "bargaining_unit": t.get("bargaining_unit"),
            "people": total("people"),
            "salaried": total("salaried"),
            "people_agencies": sum(1 for r in rs if r["people"]),
            "positions": total("positions"),
            "positions_agencies": sum(1 for r in rs if r["positions"]),
            "positions_mean": city_mean,
            "salaried_mean_pay": round(sal_pay / sal_n, 2) if sal_n and sal_pay else None,
            "salaried_outside_band": (total("salaried") or 0) - sal_n if total("salaried") else None,
            "salaried_min_pay": float(min(mins)) if mins else None,
            "salaried_max_pay": float(max(maxes)) if maxes else None,
            "levels": band.get("levels") or None,
            "band_min": band.get("band_min"),
            "band_max": band.get("band_max"),
            "agencies": sum(1 for r in rs if r["people"] or r["positions"]),
            "provisionals": total("provisionals"),
            "open_postings": total("open_postings"),
            "lists": lst.get("lists"),
            "list_eligibles": lst.get("eligibles"),
            "list_newest_established": lst.get("newest_established"),
            "list_latest_expiry": lst.get("latest_expiry"),
            "ttl_median_days": _median([w["days"] for w in closed]),
            "ttl_windows": sum(1 for w in closed if w["days"] is not None),
            "ttl_closed_windows": len(closed),
            # Application windows that closed in the last five years, or are open now: one per
            # (opened, closed), so a promotion exam and its open-competitive twin are ONE window.
            "exam_windows_5y": len({(w["opened"], w["closed"]) for w in recent}),
            # ... of which had a Promotion exam (alone or beside its twin): a flag for research.
            "promo_windows_5y": len({(w["opened"], w["closed"]) for w in recent if _promotion(w)}),
            # Examined at all: the honest stand-in for the competitive class until DCAS
            # publishes jurisdictional class (the agency users' note, 2026-10-23).
            "ever_examined": bool(lst.get("lists") or given or (life.get(code) or {}).get("lists_terminated")
                                  or (certs.get(code) or {}).get("certs") or code in certs_ever),
            "list_life_days": (life.get(code) or {}).get("life_days"),
            "lists_terminated": (life.get(code) or {}).get("lists_terminated"),
            "list_names_5y": (placed or {}).get(code),
            "certs_5y": (certs.get(code) or {}).get("certs"),
            "cert_names_5y": (certs.get(code) or {}).get("names"),
            "cert_vacancies_5y": (certs.get(code) or {}).get("vacancies"),
            "names_per_vacancy": (round((certs[code]["names"] or 0) / certs[code]["vacancies"], 1)
                                  if vacancies else None),
            # People who PASSED (names on the title's active lists) per vacancy, which the agency
            # users asked for over names certified. A vacancy is one the agencies named when
            # they asked DCAS for names (certification requests, 5 years): neither postings
            # while a list was active nor hires (hires are not published).
            "eligibles_per_vacancy": (round(lst["eligibles"] / vacancies, 1)
                                      if vacancies and lst.get("eligibles") is not None else None),
            "next_exam_open": ahead[0]["opened"] if ahead else None,
            "next_exam_close": ahead[0]["closed"] if ahead else None,
            "last_exam_close": last_given,
            # Postings Databook has seen since `jobs_seen_since` (job_posting_seen), so a title
            # with nothing open can say when its last posting closed.
            "postings_seen": (postings.get(code) or {}).get("postings_seen") or 0,
            "last_posting_closed": (postings.get(code) or {}).get("last_closed"),
            "jobs_seen_since": seen_since,
            "cl_year": cl_year, "ps_publication": ps_publication, "prov_date": prov_date, "jobs_as_of": jobs_published or today,
        })
    # Promotion paths reachable by exam: a code's unambiguous destinations, and how many of them
    # had a promotion exam window in five years (each destination's own promo_windows_5y).
    promo = {r["title_code"]: r["promo_windows_5y"] for r in summary}
    ups: dict[str, set] = {}
    for e in edges or ():
        ups.setdefault(e["from_code"], set()).add(e["to_code"])
    for r in summary:
        to = ups.get(r["title_code"], set())
        r["promotes_to"] = len(to)
        r["promotes_to_examined"] = sum(1 for c in to if promo.get(c))
    for r in out_agency:
        for k in ("_salaried_pay", "_in_band", "_sal_min", "_sal_max"):
            r.pop(k, None)
    return out_agency, summary


AGENCY_COLS = ("title_code", "org_id", "agency", "people", "salaried", "salaried_mean_pay", "positions", "positions_min",
               "positions_mean", "positions_max", "provisionals", "open_postings")
SUMMARY_COLS = ("title_code", "title", "held_at", "in_titles_dataset", "union_description", "bargaining_unit",
                "people", "salaried", "people_agencies", "positions", "positions_agencies", "positions_mean", "agencies",
                "salaried_mean_pay", "salaried_outside_band", "salaried_min_pay", "salaried_max_pay",
                "levels", "band_min", "band_max", "promotes_to", "promotes_to_examined",
                "provisionals", "open_postings", "lists", "list_eligibles", "list_newest_established",
                "list_latest_expiry", "ttl_median_days", "ttl_windows", "ttl_closed_windows",
                "next_exam_open", "next_exam_close", "last_exam_close",
                "exam_windows_5y", "promo_windows_5y", "ever_examined", "list_life_days", "lists_terminated",
                "list_names_5y", "certs_5y", "cert_names_5y", "cert_vacancies_5y", "names_per_vacancy", "eligibles_per_vacancy",
                "postings_seen", "last_posting_closed", "jobs_seen_since",
                "cl_year", "ps_publication", "prov_date", "jobs_as_of")
LIST_COLS = ("title_code", "exam_no", "open_competitive", "list_agencies", "published", "established",
             "latest_expiry", "names", "residency", "veteran", "legacy", "certs", "last_certified", "reached")
_DDL = {
    "title_agency": """CREATE TABLE title_agency_new (
        title_code text NOT NULL, org_id bigint, agency text, people int, salaried int, salaried_mean_pay numeric(12,2),
        positions int,
        positions_min numeric, positions_mean numeric, positions_max numeric,
        provisionals int, open_postings int, built_at timestamptz NOT NULL DEFAULT now())""",
    "title_summary": """CREATE TABLE title_summary_new (
        title_code text PRIMARY KEY, title text, held_at text, in_titles_dataset boolean NOT NULL,
        union_description text, bargaining_unit text,
        people int, salaried int, people_agencies int, positions int, positions_agencies int, positions_mean numeric(12,2),
        agencies int, salaried_mean_pay numeric(12,2), salaried_outside_band int,
        salaried_min_pay numeric(12,2), salaried_max_pay numeric(12,2), levels int, band_min numeric, band_max numeric,
        promotes_to int NOT NULL DEFAULT 0, promotes_to_examined int NOT NULL DEFAULT 0,
        provisionals int, open_postings int, lists int, list_eligibles int,
        list_newest_established date, list_latest_expiry date,
        ttl_median_days numeric, ttl_windows int, ttl_closed_windows int,
        next_exam_open date, next_exam_close date, last_exam_close date,
        exam_windows_5y int, promo_windows_5y int, ever_examined boolean NOT NULL DEFAULT false,
        list_life_days int, lists_terminated int, list_names_5y int, certs_5y int, cert_names_5y int,
        cert_vacancies_5y int, names_per_vacancy numeric(8,1), eligibles_per_vacancy numeric(10,1),
        postings_seen int NOT NULL DEFAULT 0, last_posting_closed date, jobs_seen_since date,
        cl_year int, ps_publication date, prov_date date, jobs_as_of date,
        built_at timestamptz NOT NULL DEFAULT now())""",
    "title_name": titlenames.DDL,
    "title_list": """CREATE TABLE title_list_new (
        title_code text NOT NULL, exam_no text, open_competitive boolean NOT NULL, list_agencies int,
        published date, established date, latest_expiry date, names int NOT NULL,
        residency int, veteran int, legacy int,
        certs int NOT NULL DEFAULT 0, last_certified date, reached int,
        built_at timestamptz NOT NULL DEFAULT now())""",
}


class _Pg:
    """The `select_safe` shape modules/agencyalias and orgfilter take, over one asyncpg conn."""
    def __init__(self, conn):
        self.conn = conn

    async def select_safe(self, sql, params=()):
        return [dict(r) for r in await self.conn.fetch(sql, *(params or []))]


JOB_LISTINGS_SQL = "SELECT count(*) FROM nycjobs WHERE trim(coalesce(\"Title Code No\", '')) <> ''"


def open_postings_refusal(listings: int, open_postings: int) -> str | None:
    """Why a build must not swap in, judged by its open postings, else None. NYC Jobs always carries
    open postings, so a copy WITH listings and none open is a misread (a Post Until in a new format
    parses to nothing, and an unparseable date is not open: modules/jobpostings), never a City with
    no jobs. It zeroed every title's badge with nothing said (review 2026-11-20 L21)."""
    if listings and not open_postings:
        return f"no open posting among {listings} NYC Jobs listings: is Post Until in a new format?"
    return None


class _Rollback(Exception):
    def __init__(self, result: dict):
        self.result = result


async def _gather(conn, today: dt.date) -> dict:
    from modules import agencyalias
    cl_year = await conn.fetchval(CL_YEAR_SQL)
    pub = await conn.fetchval(PS_PUB_SQL)
    prov_date = await conn.fetchval(PROV_DATE_SQL) \
        if await conn.fetchval("SELECT to_regclass('public.provisionals_by_title') IS NOT NULL") else None
    rows = lambda rs: [dict(r) for r in rs]                       # noqa: E731
    cl = rows(await conn.fetch(CL_SQL, cl_year)) if cl_year else []
    ps = rows(await conn.fetch(PS_SQL, pub)) if pub else []
    prov = rows(await conn.fetch(PROV_SQL, prov_date)) if prov_date else []
    jobs = rows(await conn.fetch(JOBS_SQL, today))
    lists = {r["code"]: dict(r) for r in await conn.fetch(LISTS_SQL)}
    ttl = rows(await conn.fetch(TTL_SQL)) \
        if await conn.fetchval("SELECT to_regclass('public.exam_time_to_list') IS NOT NULL") else []
    titles = {r["code"]: dict(r) for r in await conn.fetch(TITLES_SQL)}
    has = lambda t: conn.fetchval("SELECT to_regclass($1) IS NOT NULL", f"public.{t}")   # noqa: E731
    life = {r["code"]: dict(r) for r in await conn.fetch(LIFE_SQL)} if await has("list_terminated") else {}
    five = today.replace(year=today.year - 5, day=min(today.day, 28))
    certs = {r["code"]: dict(r) for r in await conn.fetch(CERT_SQL, five)} if await has("list_certification") else {}
    placed: dict[str, int] = {}
    for r in await conn.fetch(PLACED_ACTIVE_SQL, five):
        placed[r["code"]] = placed.get(r["code"], 0) + (r["names"] or 0)
    if await has("list_terminated"):
        for r in await conn.fetch(PLACED_TERMINATED_SQL, five):
            placed[r["code"]] = placed.get(r["code"], 0) + (r["names"] or 0)
    certs_ever = {r["code"] for r in await conn.fetch(EVER_CERT_SQL)} if await has("list_certification") else set()
    postings = {r["code"]: dict(r) for r in await conn.fetch(POSTINGS_SEEN_SQL, today)} if await has("job_posting_seen") else {}
    seen_since = await conn.fetchval(SEEN_SINCE_SQL) if await has("job_posting_seen") else None
    bands = {r["code"]: dict(r) for r in await conn.fetch(BANDS_SQL)}
    edges = rows(await conn.fetch(EDGES_SQL)) if await has("title_promotion_edge") else []
    pg = _Pg(conn)
    ps_orgs = await agencyalias.resolve_many(pg, [s["agency"] for s in ps])
    ids = {int(s["org_id"]) for s in cl + prov + jobs if s.get("org_id") not in (None, "")} | set(ps_orgs.values())
    org_names = await agencyalias.org_names(pg, ids)
    ps_date = dt.datetime.strptime(pub, "%Y%m%d").date() if pub and len(pub) == 8 and pub.isdigit() else None
    coded: dict[str, dict] = {code: {"curated": names} for code, names in curated_names().items()}
    for table, sql in NAME_SOURCES.items():
        if await has(table):
            for r in await conn.fetch(sql):
                coded.setdefault(r["code"], {}).setdefault(NAME_SOURCE_KEY.get(table, table), []).append(r["name"])
    payroll = [r["name"] for r in await conn.fetch(PAYROLL_NAMES_SQL)] if await has("payrolldata") else []
    name_rows = titlenames.build({c: t["title"] for c, t in titles.items() if t.get("title")}, coded, payroll)
    full_names = {code: full for code, _pub, full, source in name_rows if source != "titles"}
    # `jobs_as_of` is the date the City last published NYC Jobs (dataset_registry's
    # last_source_updated_at), never the date this build ran: Open Data republishes it about
    # weekly, and the build date read as the data's (owner, 2026-11-17: "NYC Jobs, Nov 16" over
    # a copy whose newest posting was Nov 10). Open postings still drop a listing past its
    # Post Until date by the build day (JOBS_SQL's $1).
    jobs_published = await conn.fetchval(JOBS_PUBLISHED_SQL) if await has("dataset_registry") else None
    return dict(today=today, jobs_published=jobs_published, titles=titles, full_names=full_names, name_rows=name_rows, cl=cl, ps=ps, ps_orgs=ps_orgs, prov=prov, jobs=jobs, lists=lists,
                ttl=ttl, org_names=org_names, cl_year=int(cl_year) if cl_year else None,
                ps_publication=ps_date, prov_date=prov_date, life=life, certs=certs, certs_ever=certs_ever,
                postings=postings, seen_since=seen_since, bands=bands, edges=edges, placed=placed)


async def build(conn, apply: bool = False, today: dt.date | None = None) -> dict:
    """Gather, merge, write `*_new` and swap, in ONE transaction: a dry run, a refused
    build or an error rolls it all back (CLAUDE.md: dry runs touch nothing)."""
    for dep in ("civillist", "positionschedule", "nycjobs", "civillistactive", "nyccivilservicetitles"):
        if not await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", f"public.{dep}"):
            return {"status": "fail", "error": f"{dep} is missing"}
    # New York's day, not the container's UTC one: open postings and exam windows are judged
    # against it (modules/cityday; review 2026-11-20 L22).
    today = today or cityday.today()
    src = await _gather(conn, today)
    name_rows = src.pop("name_rows")
    agency_rows, summary_rows = merge(**src)
    list_rows = [dict(r) for r in await conn.fetch(TITLE_LIST_SQL)]
    if await conn.fetchval("SELECT to_regclass('public.list_certification') IS NOT NULL"):
        has_reached = await conn.fetchval(
            "SELECT count(*) > 0 FROM information_schema.columns WHERE table_name = 'list_certification' AND column_name = 'reached'")
        cert_sql = LIST_CERTS_SQL if has_reached else LIST_CERTS_SQL.replace("floor(max(reached))::int", "NULL::int")
        list_rows = with_certifications(list_rows, [dict(r) for r in await conn.fetch(cert_sql)])
    else:
        list_rows = with_certifications(list_rows, [])
    counts = {"title_agency": len(agency_rows), "title_summary": len(summary_rows), "title_list": len(list_rows),
              "title_name": len(name_rows)}
    stats = {"titles_with_people": sum(1 for s in summary_rows if s["people"]),
             "titles_with_positions": sum(1 for s in summary_rows if s["positions"]),
             "job_listings": int(await conn.fetchval(JOB_LISTINGS_SQL) or 0),
             "agency_rows_without_org": sum(1 for r in agency_rows if r["org_id"] is None),
             # Totals, so a build can be checked against each source's own count.
             **{f: sum(s[f] or 0 for s in summary_rows) for f in ("people", "salaried", "positions", "provisionals", "open_postings")},
             "positions_without_org": sum(r["positions"] or 0 for r in agency_rows if r["org_id"] is None),
             "cl_year": src["cl_year"], "ps_publication": str(src["ps_publication"]),
             "prov_date": str(src["prov_date"]),
             # title_list and the summary read the same rows: these must agree.
             "list_names": sum(r["names"] for r in list_rows),
             "summary_list_eligibles": sum(s["list_eligibles"] or 0 for s in summary_rows),
             # Cut names completed, by source (modules/titlenames), and the cut ones left as published.
             "names_completed": {src_: sum(1 for r in name_rows if r[3] == src_)
                                 for src_ in ("provisionals", "positionschedule", "examschedule", "payroll")},
             "names_still_cut": sum(1 for r in name_rows if r[3] == "titles" and len(r[1] or "") == titlenames.CUT)}
    try:
        async with conn.transaction():
            await conn.execute("SET LOCAL statement_timeout = 0")
            for t in TABLES:
                await conn.execute(f"DROP TABLE IF EXISTS {t}_new")
                await conn.execute(_DDL[t])
            await conn.copy_records_to_table("title_agency_new", columns=list(AGENCY_COLS),
                                             records=[tuple(r[c] for c in AGENCY_COLS) for r in agency_rows])
            await conn.copy_records_to_table("title_summary_new", columns=list(SUMMARY_COLS),
                                             records=[tuple(r[c] for c in SUMMARY_COLS) for r in summary_rows])
            await conn.copy_records_to_table("title_list_new", columns=list(LIST_COLS),
                                             records=[tuple(r[c] for c in LIST_COLS) for r in list_rows])
            await conn.copy_records_to_table("title_name_new", columns=["title_code", "published", "full_name", "source"],
                                             records=name_rows)
            # A job that builds nothing must fail, never swap an empty table in (CLAUDE.md).
            empty = [t for t, n in counts.items() if not n]
            if empty or not stats["titles_with_people"] or not stats["titles_with_positions"]:
                raise _Rollback({"status": "fail", "rows": counts, "stats": stats,
                                 "error": f"built nothing for: {', '.join(empty) or 'people or positions'}"})
            why = open_postings_refusal(stats["job_listings"], stats["open_postings"])
            if why:
                raise _Rollback({"status": "fail", "rows": counts, "stats": stats, "error": why})
            if stats["list_names"] != stats["summary_list_eligibles"]:
                raise _Rollback({"status": "fail", "rows": counts, "stats": stats,
                                 "error": "title_list's names disagree with title_summary's list_eligibles"})
            for t in TABLES:
                if await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", f"public.{t}"):
                    live = await conn.fetchval(f"SELECT count(*) FROM {t}")
                    if live and counts[t] < live * 0.5:
                        raise _Rollback({"status": "fail", "rows": counts, "stats": stats,
                                         "error": f"refusing swap: {t} {counts[t]} vs {live} live"})
            if not apply:
                raise _Rollback({"status": "dry-run", "rows": counts, "stats": stats})
            for t in TABLES:
                await conn.execute(f"DROP TABLE IF EXISTS {t}")
                await conn.execute(f"ALTER TABLE {t}_new RENAME TO {t}")
            # No GRANT: the schema's default privileges give databook_mcp SELECT on
            # every table the api or postgres creates (split-postgres-roles-phase2.sh).
    except _Rollback as r:
        return r.result
    for t in TABLES:
        await conn.execute(f"ANALYZE {t}")
    return {"status": "ok", "rows": counts, "stats": stats}


async def rebuild_title_rollups_hook(conn):
    res = await build(conn, apply=True)
    print(f"[title rollups] {res['status']}: {res.get('rows')} {res.get('stats')}")
    if res["status"] == "fail":
        raise RuntimeError(f"title rollups build failed: {res.get('error')}")
    # /titles' dashboard_data.json reads these tables (generate_dashboard): regenerate
    # it now, AFTER the swap, so the page never repeats the previous build's figures.
    from generate_dashboard import generate as generate_titles_dashboard
    await generate_titles_dashboard(conn)
    return res


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="swap the new tables in (default: dry run)")
    args = ap.parse_args()
    cfg = getattr(Config, "db", {}) if Config else {}
    conn = await asyncpg.connect(**dbcreds.settings(cfg))
    try:
        res = await build(conn, apply=args.apply)
        # A hand run swaps the tables too, so it regenerates /titles' dashboard_data.json
        # exactly as the hook does (found 2026-10-21: the first hand run left the file at
        # its 10-13 build until generate_dashboard.py was run by hand).
        if args.apply and res["status"] == "ok":
            from generate_dashboard import generate as generate_titles_dashboard
            await generate_titles_dashboard(conn)
    finally:
        await conn.close()
    print(f"status : {res['status']}")
    if res.get("error"):
        print(f"error  : {res['error']}")
    print(f"rows   : {res.get('rows')}")
    print(f"stats  : {res.get('stats')}")
    if res["status"] == "fail":
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
