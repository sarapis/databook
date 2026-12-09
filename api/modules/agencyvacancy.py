"""An agency's full-time vacancies: authorized full-time positions minus actual full-time
headcount, the NYC Comptroller's measure (its NYC Agency Staffing Dashboard), from the two
OMB tables it is built from. The ONE owner of the figure; the org Workforce tab
(main.py /get/orgs/workforce/{id}) reads it from here. Owner, 2026-10-28 (decision D23,
docs/TITLE-EXPLORER-PLAN.md §12): agency profiles show a vacancy rate.

- AUTHORIZED: `ftstaffinglevels` (OMB's Full-Time and FTE Staffing Levels, 2t2c-qih9), FULL-TIME
  rows only (`Code for Full-Time & FTEs` = 1). FTEs are excluded, as the Comptroller excludes
  them; `fteheadcount` (84ax-hg3y) is full-time PLUS FTE and is never used here. OMB restates
  every fiscal year in each financial plan, so a year's figure is the NEWEST plan published by
  that year's end (June 30). Measured 2026-10-28: FY2027 at the June 2026 plan is 307,199
  citywide, the Comptroller's own figure.
- ACTUAL: `headcountactualsfunding` (OMB's Headcount Actuals By Funding Source, dcjb-es8v),
  year-end full-time headcount summed over City and non-City funding. OMB publishes it for 25
  agencies only (FY2020-FY2025, measured 2026-10-28); every other agency gets its authorized
  positions and no rate, and the page says why.
- An agency is its OMB agency codes: those its own rows carry in the actuals, else in
  `fteheadcount` (normalized, so it carries `wegov-org-id` for every agency OMB plans).

Actual above authorized happens in OMB's own figures (Sanitation, Education, CUNY in FY2025);
it is stated as "above its authorized level", never as a negative vacancy rate.
test_agency_vacancy.py.
"""

_INT = lambda col: f"""CASE WHEN trim({col}::text) ~ '^-?\\d+(\\.0+)?$' THEN split_part(trim({col}::text), '.', 1)::int END"""

# The org's OMB agency codes: from the actuals first, else from the full-time-plus-FTE plan
# (both normalized to wegov-org-id). $1 = org id (text).
CODES_SQL = """
SELECT DISTINCT trim("AGENCY CODE"::text) AS code FROM headcountactualsfunding WHERE "wegov-org-id"::text = $1
UNION
SELECT DISTINCT trim("Agency Code"::text) FROM fteheadcount WHERE "wegov-org-id"::text = $1
"""

# Authorized full-time positions per fiscal year, from the newest plan published by June 30
# of that year (OMB restates each year in every plan). $1 = agency codes (text[]).
AUTHORIZED_SQL = f"""
WITH r AS (
    SELECT trim("Publication Date"::text) AS pub, {_INT('"Fiscal Year"')} AS fy, {_INT('"Total"')} AS total
    FROM ftstaffinglevels
    WHERE trim("Agency Number"::text) = ANY($1::text[])
      AND trim("Code for Full-Time & FTEs"::text) IN ('1', '1.0')
), plan AS (
    SELECT fy, max(pub) AS pub FROM r WHERE pub <= fy::text || '0630' GROUP BY fy
)
SELECT r.fy AS fiscal_year, plan.pub AS plan_date, sum(r.total)::int AS authorized
FROM r JOIN plan ON plan.fy = r.fy AND plan.pub = r.pub
GROUP BY r.fy, plan.pub ORDER BY r.fy
"""

# The newest plan's figure for every year it covers: the current and coming years.
NEWEST_PLAN_SQL = f"""
SELECT {_INT('"Fiscal Year"')} AS fiscal_year, trim("Publication Date"::text) AS plan_date,
       sum({_INT('"Total"')})::int AS authorized
FROM ftstaffinglevels
WHERE trim("Agency Number"::text) = ANY($1::text[])
  AND trim("Code for Full-Time & FTEs"::text) IN ('1', '1.0')
  AND trim("Publication Date"::text) = (SELECT max(trim("Publication Date"::text)) FROM ftstaffinglevels)
GROUP BY 1, 2 ORDER BY 1
"""

# Year-end actual full-time headcount per fiscal year (City + non-City funding), from the
# newest publication of each year. $1 = agency codes (text[]).
ACTUAL_SQL = f"""
WITH r AS (
    SELECT trim("PUBLICATION DATE"::text) AS pub, {_INT('"FISCAL YEAR"')} AS fy, {_INT('"HEADCOUNT"')} AS hc
    FROM headcountactualsfunding WHERE trim("AGENCY CODE"::text) = ANY($1::text[])
), newest AS (SELECT fy, max(pub) AS pub FROM r GROUP BY fy)
SELECT r.fy AS fiscal_year, newest.pub AS actual_date, sum(r.hc)::int AS actual
FROM r JOIN newest ON newest.fy = r.fy AND newest.pub = r.pub
GROUP BY r.fy, newest.pub ORDER BY r.fy
"""


def years(authorized: list, actual: list) -> list:
    """Join the two by fiscal year, for the years that have BOTH; rate = vacancies over
    authorized, one decimal. Actual above authorized gives `above` (positions over), never a
    negative rate. Pure: tested."""
    auth = {r["fiscal_year"]: r for r in authorized if r.get("authorized")}
    out = []
    for a in actual:
        p = auth.get(a["fiscal_year"])
        if not p or a.get("actual") is None:
            continue
        gap = p["authorized"] - a["actual"]
        out.append({"fiscal_year": a["fiscal_year"], "authorized": p["authorized"], "actual": a["actual"],
                    "vacancies": max(gap, 0), "above": max(-gap, 0),
                    "rate": round(100.0 * gap / p["authorized"], 1) if gap > 0 else 0.0,
                    "plan_date": p["plan_date"], "actual_date": a["actual_date"]})
    return out


def current_fiscal_year(today) -> int:
    """The City's fiscal year runs July to June: FY2027 starts 2026-07-01."""
    return today.year + 1 if today.month >= 7 else today.year


def plan_for(plan: list, fiscal_year: int):
    """The newest plan's row for one fiscal year, or None."""
    return next((r for r in plan if r["fiscal_year"] == fiscal_year), None)
