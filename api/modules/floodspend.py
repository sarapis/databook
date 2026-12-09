"""OMB's flood-resilience ratings of the capital plan, on the Flood & resilience map (owner, 2026-11-20;
docs/FLOOD-MAP-PLAN.md §1 H, §3, §6).

ONE owner of what the map's "City flood-resilience projects" are, read by the builder that stores them
(build_flood_projects.py) and the endpoint that serves them (routers/mapdata.py /flood/projects).

The source is OMB's NYC Climate Budgeting Report, Climate Alignment Assessment (c99a-c5ux), in Databook's monthly copy
(buildingcopies "climatebudget"): one row per capital project, budget line and fiscal year, each rated for flood
resilience. Measured 2026-11-20 on the newest edition (2026-05-12, the FY2027 Executive Budget): 2,126 projects rated
Aligned, Aligned Component or Special Projects; 2,120 of them are in Databook's capital spine and 911 have a location.

⚠ AMOUNTS ARE IN THOUSANDS OF DOLLARS (OMB's own dataset description). `fiscal_year_amount` is text; some rows are
  negative (reductions), kept as published.
⚠ NEVER ONE "FLOOD SPENDING" TOTAL ACROSS RATINGS. OMB rates a whole project "Aligned Component" when only PART of it
  serves flood resilience, so adding its full amount to the Aligned projects' overstates what the City plans to spend
  on flood resilience. A figure is a project's own, beside its rating; a total is per rating, and says so.
⚠ The NEWEST EDITION ONLY (owner, 2026-11-20); the copy keeps all three, so a picker can come later.
"""
from __future__ import annotations

# The ratings the map shows (owner, 2026-11-20): the projects OMB counts as flood-resilience investment. "Missed
# Opportunity", "Pending Rating" and "No Impact" are left out, and the page says so.
RATINGS = ("Aligned", "Aligned Component", "Special Projects")
# OMB's placeholder categories: no tracking category
NO_CATEGORY = ("", "0")


def split_id(project_id: str) -> tuple[str, str]:
    """OMB's project id is the capital spine's agency_key and fms_id with a space between (`037 LN23STGHV`)."""
    a, _, f = (project_id or "").strip().partition(" ")
    return a.strip(), f.strip()


def category(v) -> str | None:
    v = (v or "").strip()
    return None if v in NO_CATEGORY else v


def amount(v) -> float:
    """A row's amount in THOUSANDS of dollars (blank: 0)."""
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def newest_rows_sql() -> str:
    """The newest edition's rows with a shown rating; read_parquet(?) is the copy."""
    ratings = ", ".join(f"'{r}'" for r in RATINGS)
    return ("SELECT * FROM read_parquet(?) WHERE published_date = (SELECT max(published_date) FROM read_parquet(?)) "
            f"AND flood_resiliency IN ({ratings})")
