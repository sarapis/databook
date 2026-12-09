"""The title page (`/t/{id}`) the Title Explorer builds on (docs/TITLE-EXPLORER-PLAN.md, step 1).

Measured on prod 2026-10-21, before this change:
- the Positions tab's agency column read `wegov-org-id`/`wegov-org-name`, which the
  Position Schedule does not have, so every cell rendered "undefined";
- the header chart plotted SUM("SALARY RATE") per year, adding hourly rates to annual
  ones ("$175,989,552" for title 10251 in 2014);
- the Employees tab's 10,000-row cap kept whichever orgs sorted first across every
  year: of the 65 titles over the cap it showed 16,164 of their 184,283 people in
  2025, and 35 of them showed nobody in 2025.
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def _fn(src, header):
    i = src.index(header)
    j = src.find("\n@app.", i + 1)
    return src[i:j if j > 0 else None]


MAIN = _read("api/main.py")


def test_every_title_code_route_pads_its_input():
    """`4905` and `04905` are one title. Pad the input, never the column, so the
    title-code indexes still serve the query."""
    assert "rjust(5, '0')" in _fn(MAIN, "def _title_code(")
    for header in ("async def get_civil_title_profile(",
                   "async def get_salaries_by_year_stats_from_civillist(",
                   "async def get_positions_by_agency_stats("):
        assert "_title_code(id)" in _fn(MAIN, header), f"{header} matches an unpadded code"
    table = _fn(MAIN, "async def get_subdataset_related_to_civil_title(")
    assert "if col in ('TITLE CODE', 'title_code', 'List Title Code'):" in table and "id = _title_code(id)" in table
    # ⚠ The pad comes BEFORE the first query, or it pads nothing.
    assert table.index("id = _title_code(id)") < table.index("await select(")


def test_the_header_chart_counts_people_and_never_sums_a_salary_rate():
    stats = _fn(MAIN, "async def get_salaries_by_year_stats_from_civillist(")
    sql = stats[stats.index('"""', stats.index('select(')):]
    assert "SALARY RATE" not in sql, "the chart sums the Civil List's mixed annual/daily/hourly rates again"
    assert "COUNT(*) AS employees" in sql and 'GROUP BY "CALENDAR YEAR"' in sql
    # 2026-10-26: the chart left the header; the Overview and the Employees tab draw people
    # each year from this series, and pay only as people per pay band (/pay-spread).
    emp = _read("app/resources/views/sub/title-employees.blade.php")
    assert "$peopleByYear" in emp and "(int)$r['employees']" in emp, "the Employees tab no longer draws people per year"
    assert "SALARY RATE" not in emp and "v.salary" not in emp, "the Employees tab sums the mixed rates again"
    spread = _fn(MAIN, "async def get_title_pay_spread(")
    assert "r >= SALARIED_MIN" in spread and "0 < r < SALARIED_MIN" in spread, "yearly and hourly rates share an axis"
    assert "sum(" not in spread.split("rates = ")[1].split("out = ")[0], "the pay spread sums rates"
    assert "salariesChart" not in _read("app/resources/views/sub/titleheader.blade.php")


def test_the_employees_tab_keeps_the_newest_calendar_year_under_the_cap():
    table = _fn(MAIN, "async def get_subdataset_related_to_civil_title(")
    civ = table[table.index("if tbl == 'civillist':"):]
    assert re.search(r'ORDER BY "CALENDAR YEAR" DESC, "wegov-org-id", ctid', civ), \
        "the cap no longer drops the OLDEST years first"
    ds = _read("app/app/Custom/TitlesDatasets.php")
    emp = ds[ds.index("'employees' =>"):ds.index("'candidates' =>")]
    assert 'option:last-child' in emp, "the Employees tab no longer opens on the newest calendar year"


def test_the_positions_tab_resolves_its_agency_through_the_one_owner():
    table = _fn(MAIN, "async def get_subdataset_related_to_civil_title(")
    pos = table[table.index("if tbl == 'positionschedule' and"):]
    assert "agencyalias.resolve_many(" in pos and "agencyalias.org_names(" in pos
    assert "r['org_id']" in pos and "r['org_name']" in pos
    ds = _read("app/app/Custom/TitlesDatasets.php")
    positions = ds[ds.index("'positions' =>"):ds.index("'jobs' =>")]
    # ⚠ The Position Schedule has no wegov-org-* columns: reading them is the "undefined" bug.
    assert 'r["wegov-org' not in positions, "the Positions tab reads columns the Position Schedule does not have"
    assert 'r["org_id"] ?' in positions and 'r["AGENCY NAME"]' in positions, \
        "an unresolved agency must render its name as text, never a broken link"


def test_the_seed_maps_the_position_schedules_largest_unmatched_names():
    """Measured 2026-10-21: exact matching resolved 42 of the publication's 132 agency
    names; these were the largest that neither it nor the seed reached."""
    seed = _read("api/seed/agency_org_aliases.csv")
    for name, oid in (("ADMIN FOR CHILDREN'S SERVICES", "170010068"),
                      ("DEPARTMENT OF ENVIRONMENTAL PROTECT.", "170010826"),
                      ("DEPARTMENT OF CITYWIDE ADMIN SERVICE", "170010856"),
                      ("DEPARTMENT OF INFO TECH & TELECOMM", "170010858")):
        assert f'"{name}",{oid},' in seed, f"{name} lost its mapping"


def test_the_mcp_title_tool_pads_its_code():
    src = _read("api/mcp_server.py")
    fn = src[src.index("async def get_title_positions("):]
    fn = fn[:fn.index("\nasync def ", 10)]
    pad = fn.index("rjust(5, '0')")
    assert pad < fn.index("await query_one("), "the code is padded after the first query"
    assert "job_code.strip()" not in fn[pad:], "a query still matches the unpadded code"
