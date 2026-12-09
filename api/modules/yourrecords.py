"""Your records in City open data, on the Work tab (docs/WORKSPACE-PLAN.md §4, owner 2026-12-01: "show
them everything public about themselves"): the person picks the rows that are theirs from the Civil
List, payroll, the eligible lists and the City Record's personnel notices, and the page shows them
together, each under its source.

Pure: names, the find and read SQL, and the shaping. The router is routers/work.py.

⚠ Matching is by NAME and names repeat, so this never guesses: the finder returns every row with
exactly that name (first name, or first initial where the City publishes only that, and last name)
for the person to choose from, and a row is read back only by the key the person picked. The keys
are the row's own published columns (the datasets have no row id), so a key keeps working across
reloads and simply finds nothing if the City withdraws the row. Nothing here is logged or cached.
"""
from __future__ import annotations

import json
import re

FIND_LIMIT = 60          # per source; a common name beyond it is narrowed by the agency
READ_LIMIT = 100         # keys per read

SOURCES = {
    "civil_list": {"label": "Civil List", "dataset": "ye3c-m4ga",
                   "url": "https://data.cityofnewyork.us/d/ye3c-m4ga"},
    "payroll": {"label": "Payroll", "dataset": "k397-673e",
                "url": "https://data.cityofnewyork.us/d/k397-673e"},
    "eligible_list": {"label": "Eligible lists", "dataset": "vx8i-nprf",
                      "url": "https://data.cityofnewyork.us/d/vx8i-nprf"},
    "personnel_notice": {"label": "City Record personnel notices", "dataset": "dg92-zbpx",
                         "url": "https://data.cityofnewyork.us/d/dg92-zbpx"},
}

_NAME = re.compile(r"^[A-Za-z][A-Za-z' -]{0,38}[A-Za-z]$|^[A-Za-z]$")


def name_part(raw) -> str | None:
    """One name as searched, upper-cased: letters, spaces, hyphens, apostrophes; else None."""
    v = re.sub(r"\s+", " ", str(raw or "").strip())
    return v.upper() if _NAME.match(v) else None


def _re(v: str) -> str:
    """A checked name as a literal inside a regular expression (only ' and - and space remain,
    none special outside brackets, but escaped anyway)."""
    return re.escape(v)


def patterns(first: str, last: str) -> dict:
    """The exact-name patterns per source, served by each table's name trigram index (published
    names can carry stray spaces). Civil List names are the first INITIAL, an optional middle
    initial and the last name."""
    return {"full": rf"^\s*{_re(first)}\s+{_re(last)}\s*$",
            "civil_list": rf"^\s*{_re(first[0])}( +[A-Z])? +{_re(last)}\s*$",
            # City Record publishes "Employee Name: LAST,FIRST M." inside the notice's text.
            "personnel": rf"Employee Name: *{_re(last)} *, *{_re(first)}\M",
            "terms": f"{last} {first}"}


def find_params(source: str, pats: dict, org: str | None) -> tuple:
    """The finder's parameters for one source, in its SQL's order ($1 pattern, then the agency;
    the personnel notices' indexed words are $2 and their agency $3)."""
    tail = (org,) if org else ()
    if source == "personnel_notice":
        return (pats["personnel"], pats["terms"]) + tail
    return (pats["civil_list" if source == "civil_list" else "full"],) + tail


def pattern_of_key(source: str, key: dict) -> str:
    """The exact-name pattern that finds a kept row again (the key carries the published name)."""
    if source == "personnel_notice":
        return rf"Employee Name: *{re.escape((key.get('name') or '').strip())} *(;|$)"
    if source == "civil_list":
        return rf"^\s*{re.escape((key.get('name') or '').strip())}\s*$"
    return rf"^\s*{re.escape((key.get('first') or '').strip())}\s+{re.escape((key.get('last') or '').strip())}\s*$"


def params_of_key(source: str, key: dict) -> tuple:
    """The read-back search's parameters for a kept key (its source's SQL order)."""
    if source == "personnel_notice":
        return (pattern_of_key(source, key), re.sub(r"[^A-Za-z' -]", " ", key.get("name") or ""))
    return (pattern_of_key(source, key),)


ORG = '"wegov-org-id" = $2'

CIVIL_LIST_FIND = (
    'SELECT "CALENDAR YEAR" AS year, "AGENCY CODE" AS agency_code, "wegov-org-id" AS org_id, '
    'coalesce(nullif("wegov-org-name", \'\'), "AGENCY NAME") AS agency, trim("EMPLOYEE NAME") AS name, '
    'lpad(trim("TITLE CODE"), 5, \'0\') AS title_code, "wegov-service-title-desc" AS title, "SALARY RATE" AS rate, '
    '"PAY CLASS" AS pay_class FROM civillist WHERE "EMPLOYEE NAME" ~* $1 {org} '
    f'ORDER BY 1 DESC, 4 LIMIT {FIND_LIMIT + 1}')
PAYROLL_FIND = (
    'SELECT trim("Fiscal Year") AS fiscal_year, "Payroll Number" AS payroll_number, '
    'coalesce(nullif("wegov-org-name", \'\'), "Agency Name") AS agency, "wegov-org-id" AS org_id, '
    '"First Name" AS first, "Mid Init" AS mi, "Last Name" AS last, "Agency Start Date" AS start_date, '
    '"Work Location Borough" AS borough, "Title Description" AS title, "Leave Status as of June 30" AS leave_status, '
    '"Base Salary" AS base_salary, "Pay Basis" AS pay_basis, "Regular Gross Paid" AS regular_gross, '
    '"Total OT Paid" AS overtime, "Total Other Pay" AS other_pay FROM payrolldata '
    'WHERE ("First Name" || \' \' || "Last Name") ~* $1 {org} '
    f'ORDER BY 1 DESC, 3 LIMIT {FIND_LIMIT + 1}')
LIST_FIND = (
    'SELECT "Exam No" AS exam_no, "List No" AS list_no, "First Name" AS first, "MI" AS mi, "Last Name" AS last, '
    'lpad(trim("List Title Code"), 5, \'0\') AS title_code, "List Title Desc" AS title, '
    'coalesce(nullif("wegov-org-name", \'\'), "List Agency Desc") AS agency, "Established Date" AS established, '
    '"Adj. FA" AS score FROM civillistactive WHERE ("First Name" || \' \' || "Last Name") ~* $1 {org} '
    f'ORDER BY "Established Date" DESC NULLS LAST, 1 LIMIT {FIND_LIMIT + 1}')


# The personnel notices: the words are found by crol's full-text index (`idx_crol_body_fts`, 2 ms on
# prod 2026-12-02 over 981k notices), then the exact published name is checked by the pattern.
PERSONNEL_FIND = (
    'SELECT "RequestID" AS request_id, start_date_parsed::text AS published, '
    'coalesce(nullif("wegov-org-name", \'\'), "AgencyName") AS agency, "wegov-org-id" AS org_id, '
    '"AdditionalDescription1" AS body FROM crol WHERE "SectionName" = \'Changes in Personnel\' '
    'AND to_tsvector(\'simple\', COALESCE("AdditionalDescription1", \'\')) @@ plainto_tsquery(\'simple\', $2) '
    'AND "AdditionalDescription1" ~* $1 {org} '
    f'ORDER BY start_date_parsed DESC NULLS LAST, 1 LIMIT {FIND_LIMIT + 1}')


def find_sql(source: str, with_org: bool, limit: int = FIND_LIMIT + 1) -> str:
    sql = {"civil_list": CIVIL_LIST_FIND, "payroll": PAYROLL_FIND, "eligible_list": LIST_FIND,
           "personnel_notice": PERSONNEL_FIND}[source]
    org = '"wegov-org-id" = $3' if source == "personnel_notice" else ORG
    return sql.replace("{org}", ("AND " + org) if with_org else "").replace(f"LIMIT {FIND_LIMIT + 1}", f"LIMIT {int(limit)}")


# A key is the row's own published columns; reading one back is an exact match on all of them.
KEY_COLUMNS = {
    "civil_list": (("year", '"CALENDAR YEAR"'), ("agency_code", '"AGENCY CODE"'), ("name", 'trim("EMPLOYEE NAME")'),
                   ("title_code", 'lpad(trim("TITLE CODE"), 5, \'0\')'), ("rate", '"SALARY RATE"')),
    "payroll": (("fiscal_year", 'trim("Fiscal Year")'), ("payroll_number", '"Payroll Number"'), ("first", '"First Name"'),
                ("last", '"Last Name"'), ("start_date", '"Agency Start Date"'), ("title", '"Title Description"')),
    "eligible_list": (("exam_no", '"Exam No"'), ("list_no", '"List No"'), ("first", '"First Name"'), ("last", '"Last Name"')),
    "personnel_notice": (("request_id", '"RequestID"'), ("name", "the notice's Employee Name")),
}

# A personnel notice is one text: "Effective Date: …; Provisional Status: …; Title Code: …; Reason For
# Change: …; Salary: …; Employee Name: …". Read into fields; the text itself never leaves the api.
_NOTICE_FIELDS = {"effective date": "effective", "provisional status": "provisional", "title code": "title_code",
                  "reason for change": "reason", "salary": "salary", "employee name": "name"}


def notice_fields(body) -> dict:
    out = {v: None for v in _NOTICE_FIELDS.values()}
    for part in str(body or "").split(";"):
        k, _, v = part.partition(":")
        f = _NOTICE_FIELDS.get(k.strip().lower())
        if f:
            out[f] = v.strip() or None
    if out["title_code"]:
        out["title_code"] = out["title_code"].rjust(5, "0") if out["title_code"].isdigit() else out["title_code"]
    return out


def key_of(source: str, row: dict) -> str:
    """The key the person keeps for a row: its key columns as compact JSON, in a fixed order."""
    return json.dumps({k: (None if row.get(k) is None else str(row.get(k))) for k, _ in KEY_COLUMNS[source]},
                      separators=(",", ":"))


def parse_key(source: str, raw) -> dict | None:
    """A kept key, checked: exactly the source's key columns, each a short string."""
    if source not in KEY_COLUMNS or not isinstance(raw, str) or len(raw) > 600:
        return None
    try:
        k = json.loads(raw)
    except ValueError:
        return None
    names = [c for c, _ in KEY_COLUMNS[source]]
    if not isinstance(k, dict) or sorted(k) != sorted(names):
        return None
    if any(v is not None and (not isinstance(v, str) or len(v) > 120) for v in k.values()):
        return None
    return k


READ_SCAN = 500          # rows per name when reading kept keys back


def read_groups(keys) -> dict:
    """Kept keys grouped by (source, name pattern): each group is ONE indexed name search, whose
    rows are then kept only where their key is one the person picked."""
    out: dict = {}
    for source, raw in keys:
        k = parse_key(source, raw)
        if k is None:
            continue
        out.setdefault((source, params_of_key(source, k)), set()).add(key_of(source, k))
    return out


def _num(v):
    s = re.sub(r"[^0-9.\-]", "", str(v or ""))
    try:
        return float(s) if s not in ("", "-", ".") else None
    except ValueError:
        return None


def shape(source: str, row: dict) -> dict:
    """A row as the page shows it, with its key and its source; money as numbers."""
    row = dict(row)
    if source == "personnel_notice":
        row = {k: v for k, v in row.items() if k != "body"} | notice_fields(row.get("body"))
    r = {k: (str(v) if v is not None else None) for k, v in row.items()}
    for m in ("rate", "base_salary", "regular_gross", "overtime", "other_pay", "score", "salary"):
        if m in r:
            r[m] = _num(r[m])
    return {"source": source, "key": key_of(source, row), **r}


def found(results: dict) -> dict:
    """The finder's answer: per source, the rows (capped) and whether more matched, or unread."""
    out = {}
    for source, rows in results.items():
        if rows is None:
            out[source] = {"available": False}
            continue
        rows = list(rows)
        out[source] = {"available": True, "rows": [shape(source, r) for r in rows[:FIND_LIMIT]],
                       "more": len(rows) > FIND_LIMIT, **SOURCES[source]}
    return out
