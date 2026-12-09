"""DOB permits on the Housing & Development map (owner, 2026-11-20; docs/MAPS-DESIGN.md §6 row 6).

ONE owner of what a "permit" on that map is, read by BOTH its readers so they can never disagree: the monthly
tile build (build_map_tiles.py, the dots) and the citywide totals (routers/mapdata.py /permits/stats).

The rows are DOB NOW's job filings (w9ak-ipjd) in Databook's own copy (modules/buildingcopies "dobjobs",
refreshed on the 2nd, the tiles built from it on the 3rd), one per job, with the job's type, its first permit and
its homes before and after. A job is on the map when its FIRST permit was issued in the twelve months up to the
newest first permit in the copy (`window`), so the period is the data's own, stated on the page, never the day
the build ran.

Measured 2026-11-20 against Open Data: 90,783 jobs first permitted in the last 12 months (74,339 alterations,
7,443 new buildings, 5,010 alterations changing the certificate of occupancy, 2,077 new buildings keeping parts
of an old one, 1,914 full demolitions). DOB's older BIS system issued 400 first permits in all of 2026
(ipu4-2q9a), so it is left out and the page says so.
⚠ ONE ROW A JOB, never a filing: a job's later filings (B01234567-S1, -S2, …, -P1) are rows of their own that
  repeat the job's homes (111 Wall Street five times at +1,569). Counted by filing, the year's new buildings were
  9,550 adding 283,267 homes; by job, 1,947 adding 36,439. Every read goes through `jobs_sql`. A job's first
  permit is the earliest of ANY of its filings (a new building's foundation or earthwork permit often comes before
  its main one): counted on the initial filing's own permit alone, the same year had 1,831 new buildings.
⚠ HOMES ARE SUMMED FOR NEW BUILDINGS AND DEMOLITIONS ONLY (`SUMMED`): an alteration's before and after are DOB's
  form entries, often wrong (2 Times Square "0 → 7,501"; by job the year's alterations claimed +198,102 homes). The
  panel shows them as filed; no total adds them and no dot is sized by them. City Planning's Housing Database (the
  map's lead layer) is the cleaned measure of homes.
"""
from __future__ import annotations

import datetime

# The map's three kinds, each the DOB job types it covers, in DOB's own spelling. A new building that keeps parts
# of an old one is filed as an ALT-CO but is a new building on the ground; an ALT-CO that changes the certificate
# of occupancy is an alteration.
KINDS = {
    "nb": ("New buildings", ("New Building", "ALT-CO - New Building with Existing Elements to Remain")),
    "alt": ("Alterations", ("Alteration", "Alteration CO")),
    "dm": ("Demolitions", ("Full Demolition",)),
}

# Homes after minus homes before; the copy holds every column as text (modules/buildingcopies). A blank "after" is
# no change, except on a full demolition, where DOB never fills it (1,914 of 1,914 first permitted in the year to
# 2026-11-20): a demolition removes every home it had.
NET_SQL = ("(coalesce(TRY_CAST(proposed_dwelling_units AS DOUBLE), "
           "CASE WHEN job_type = 'Full Demolition' THEN 0 END, TRY_CAST(existing_dwelling_units AS DOUBLE), 0)"
           " - coalesce(TRY_CAST(existing_dwelling_units AS DOUBLE), 0))")
DAY_SQL = "substr(first_permit_date, 1, 10)"


def kind_sql() -> str:
    """job_type -> nb | alt | dm, NULL for any other type (never drawn, never counted)."""
    whens = " ".join(f"WHEN job_type IN ({', '.join(repr(t) for t in types)}) THEN '{k}'"
                     for k, (_label, types) in KINDS.items())
    return f"CASE {whens} END"


# the kinds whose homes are summed and drawn to size (see the module's note)
SUMMED = ("nb", "dm")
JOB_SQL = "split_part(job_filing_number, '-', 1)"


def jobs_sql() -> str:
    """One row a JOB: its initial filing (-I1; the earliest filing when there is none) carries its type, homes and
    address, and `first_day` is the earliest first permit of any of its filings. read_parquet(?) is the copy's path,
    then the window's two days (`window`): a job counts when its first permit falls in them."""
    return ("SELECT * FROM ("
            f"SELECT *, {JOB_SQL} AS job, {kind_sql()} AS kind, {NET_SQL} AS net, "
            f"min({DAY_SQL}) OVER (PARTITION BY {JOB_SQL}) AS first_day FROM read_parquet(?) "
            f"QUALIFY row_number() OVER (PARTITION BY {JOB_SQL} ORDER BY (job_filing_number LIKE '%-I1') DESC, "
            "first_permit_date NULLS LAST, job_filing_number) = 1"
            ") WHERE first_day > ? AND first_day <= ?")


def window(con, path: str, today: datetime.date | None = None) -> tuple[str, str]:
    """(since, to): `to` the newest first permit in the copy (a date after today is a typo and ignored),
    `since` a year before it; a job counts when since < its first permit <= to."""
    today = today or datetime.date.today()
    row = con.execute(f"SELECT max({DAY_SQL}) FROM read_parquet(?) WHERE {DAY_SQL} <= ?",
                      [path, today.isoformat()]).fetchone()
    if not row or not row[0]:
        raise RuntimeError("the DOB job filings copy holds no first permit")
    to = datetime.date.fromisoformat(row[0])
    since = to.replace(year=to.year - 1) if not (to.month == 2 and to.day == 29) else to.replace(year=to.year - 1, day=28)
    return since.isoformat(), to.isoformat()
