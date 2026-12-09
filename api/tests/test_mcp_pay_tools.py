"""The MCP pay tools (`get_salary_stats`, `get_top_salaries`) state what the payroll says.

Measured on the public MCP 2026-10-12, DSNY FY2025 (NYC Open Data k397-673e), before this fix:
- any `fiscal_year` crashed: "invalid input for query argument $3: 2024 (expected str, got
  int)". "Fiscal Year" is TEXT, and the MCP layer coerces a string argument to int first;
- "Average: $77,664" blended 9,956 per-Annum, 754 per-Day and 430 per-Hour RATES (the
  per-Annum average is $86,886; the "$15.91" minimum was an hourly rate);
- "Employees: 11,144" was payroll records, including 1,197 people who had left (CEASED);
- the top list ranked by base RATE (per-Day staff could never rank), printed
  "(+ OT = total)" adding a rate to overtime PAID, and listed a commissioner whose
  $277,605 rate was paid out as $122,419.

Pinned by running the tools against a stubbed `query`. Needs the `mcp` package: skipped without it,
run in CI's api job with REQUIRE_MCP=1 (as test_mcp_spending.py).
"""
import asyncio
import os
import re
import sys

import pytest

if os.environ.get('REQUIRE_MCP') != '1':
    pytest.importorskip('mcp')

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, API)
import mcp_server  # noqa: E402


def _run(coro):
    return asyncio.run(coro)


def _stats_rows(fy='2025'):
    """GROUPING SETS output: one row per pay basis, then the all-bases row."""
    def row(basis, people, avg, lo, hi, all_=0, **kw):
        return dict(basis=basis, basis_all=all_, records=kw.get('records', people), people=people,
                    people_active=kw.get('active', 0), people_ceased=kw.get('ceased', 0),
                    rated_records=people, avg_rate=avg, min_rate=lo, max_rate=hi,
                    regular_gross=kw.get('gross'), ot_paid=kw.get('ot'), other_pay=kw.get('other'),
                    fiscal_year=fy)
    return [
        row('per Hour', 430, 24.70, 15.91, 107.99),
        row('per Annum', 9956, 86885.85, 31320.0, 285247.0),
        row('per Day', 754, 408.28, 264.40, 701.68),
        row(None, 11144, 77664.33, 15.91, 285247.0, all_=1, records=11144, active=9836, ceased=1197,
            gross=849637433.49, ot=203761843.89, other=162014306.69),
    ]


class _Capture:
    def __init__(self, rows):
        self.rows, self.calls = rows, []

    async def __call__(self, sql, *params):
        self.calls.append((sql, params))
        if 'MIN("Fiscal Year"' in sql:
            return [{'lo': '2014', 'hi': '2025'}]
        return self.rows


def _stub(monkeypatch, rows):
    cap = _Capture(rows)
    monkeypatch.setattr(mcp_server, 'query', cap)
    return cap


# ── the crash ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize('tool', ['get_salary_stats', 'get_top_salaries'])
@pytest.mark.parametrize('given', [2024, '2024'])
def test_a_fiscal_year_reaches_postgres_as_text_never_an_int(monkeypatch, tool, given):
    """"Fiscal Year" is a text column: an int parameter is asyncpg's "expected str, got int"."""
    cap = _stub(monkeypatch, _stats_rows('2024') if tool == 'get_salary_stats' else [])
    _run(getattr(mcp_server, tool)(fiscal_year=given))
    sql, params = cap.calls[0]
    assert '2024' in params and 2024 not in params, f"{tool} passed the year as {params!r}"
    assert '"Fiscal Year"::text = $' in sql


def test_a_year_that_is_not_held_says_which_years_are(monkeypatch):
    _stub(monkeypatch, [])
    out = _run(mcp_server.get_salary_stats(fiscal_year=2019))
    assert 'No payroll records for FY2019' in out and 'FY2014 to FY2025' in out
    assert '$0' not in out


# ── get_salary_stats ──────────────────────────────────────────────────────────

def test_salary_stats_never_averages_rates_across_pay_bases(monkeypatch):
    cap = _stub(monkeypatch, _stats_rows())
    out = _run(mcp_server.get_salary_stats(agency=None))
    sql = cap.calls[0][0]
    assert re.search(r'GROUP BY GROUPING SETS \(\("Pay Basis"\), \(\)\)', sql), (
        "the base-rate average is no longer computed per pay basis")
    # the per-basis averages are printed, each with its unit; the blended one never is
    assert '$86,885.85 per year' in out and '$408.28 per day' in out and '$24.70 per hour' in out
    assert '77,664' not in out, "the all-bases average of hourly, daily and annual rates is printed"


def test_salary_stats_counts_people_and_says_what_the_count_is(monkeypatch):
    cap = _stub(monkeypatch, _stats_rows())
    out = _run(mcp_server.get_salary_stats())
    assert 'COUNT(DISTINCT' in cap.calls[0][0]
    assert 'People paid in FY2025' in out and '11,144 payroll records' in out
    assert 'name and agency start date' in out, "the count does not say how a person is counted"
    assert 'CEASED' in out and '1,197' in out and 'Active on June 30, 2025: 9,836' in out
    assert 'Employees:' not in out


def test_salary_stats_labels_its_fiscal_year_as_dates_and_names_its_source(monkeypatch):
    _stub(monkeypatch, _stats_rows())
    out = _run(mcp_server.get_salary_stats())
    assert 'FY2025 (July 1, 2024 to June 30, 2025)' in out
    assert 'k397-673e' in out and 'Checkbook' in out
    # each source field stated apart, under its own name
    for field in ('Regular Gross Paid: $849,637,433.49', 'Total OT Paid: $203,761,843.89',
                  'Total Other Pay'):
        assert field in out


# ── get_top_salaries ──────────────────────────────────────────────────────────

TOP = [
    dict(first_name='A', last_name='WELDER', agency_name='DEPARTMENT OF SANITATION', fy='2025',
         records=1, regular_gross=180000.0, ot_paid=110000.0, title='WELDER', basis='per Day', base_rate=636.96),
    dict(first_name='B', last_name='SUPER', agency_name='DEPARTMENT OF SANITATION', fy='2025',
         records=2, regular_gross=175000.0, ot_paid=0.0, title='GENERAL SUPERINTENDENT', basis='per Annum',
         base_rate=285247.0),
]


def test_top_salaries_ranks_by_what_was_paid_not_by_rate(monkeypatch):
    cap = _stub(monkeypatch, TOP)
    _run(mcp_server.get_top_salaries(agency=None))
    sql = cap.calls[0][0]
    order = sql[sql.index('ORDER BY', sql.index('GROUP BY')):]
    assert 'regular_gross' in order and 'base' not in order.split('LIMIT')[0], (
        "the ranking is by a base RATE again: per-Day and per-Hour staff can never rank")


def test_top_salaries_is_one_row_per_person_per_agency(monkeypatch):
    cap = _stub(monkeypatch, TOP)
    out = _run(mcp_server.get_top_salaries())
    assert 'GROUP BY person' in cap.calls[0][0]
    assert '"Agency Name"' in mcp_server._PAYROLL_PERSON_KEY
    assert 'summed over 2 payroll records' in out


def test_top_salaries_never_adds_a_rate_to_overtime_or_names_a_total(monkeypatch):
    _stub(monkeypatch, TOP)
    out = _run(mcp_server.get_top_salaries())
    assert 'total' not in out.lower().replace('total ot paid', ''), (
        "a figure is summed under a new name ('total')")
    assert '$290,000' not in out and '$290,636' not in out
    assert 'Regular Gross Paid $180,000.00' in out and 'Total OT Paid: $110,000.00' in out
    assert 'Base rate: $636.96 per day' in out


def test_top_salaries_exposes_no_more_than_first_and_last_name(monkeypatch):
    """The owner has not decided on named people: keep exactly the exposure the tool had
    (first + last name, title, agency). No middle initial, start date or leave status."""
    cap = _stub(monkeypatch, TOP)
    _run(mcp_server.get_top_salaries())
    sql = cap.calls[0][0]
    # the columns returned are those of the outer SELECT (the CTE's person key uses the
    # middle initial and start date only to tell two people apart, never to print them)
    returned = sql[sql.rindex('SELECT', 0, sql.index('FROM r\n')):sql.index('FROM r\n')]
    for col in ('Mid Init', 'mid', 'start', 'Leave Status'):
        assert col not in returned, f"get_top_salaries now returns {col}"


# ── "per Hour" rates that are annual ──────────────────────────────────────────
# FY2025: 848 "per Hour" records at $79,778 to $190,941 "an hour" (DOE Custodian
# Engineers); the highest rate under $1,000 was $585.01. Owner 12-04: flag them in the
# tools, never change the data.

def test_the_hourly_maximum_is_one_constant_in_the_gap_the_payroll_shows():
    assert 585.01 < mcp_server._MAX_HOURLY_RATE < 79778.23
    pred = mcp_server._hourly_rate_implausible_sql('R')
    assert f"> {mcp_server._MAX_HOURLY_RATE}" in pred and "'per hour'" in pred
    assert mcp_server._hourly_rate_implausible('per Hour', 190941.71)
    assert not mcp_server._hourly_rate_implausible('per Hour', 585.01)
    assert not mcp_server._hourly_rate_implausible('per Annum', 190941.71)


def test_salary_stats_keeps_annual_like_hourly_rates_out_of_every_rate_figure(monkeypatch):
    cap = _stub(monkeypatch, _stats_rows())
    _run(mcp_server.get_salary_stats())
    sql = cap.calls[0][0]
    pred = mcp_server._hourly_rate_implausible_sql(mcp_server._num('"Base Salary"'))
    for alias in ('rated_records', 'avg_rate', 'min_rate', 'max_rate'):
        line = next(l for l in sql.splitlines() if f"AS {alias}" in l)
        assert f"NOT {pred}" in line, f"an hourly rate over the maximum reaches {alias}: {line.strip()}"
    assert f"COUNT(*) FILTER (WHERE {pred}) AS hourly_set_aside" in sql


def test_salary_stats_says_how_many_hourly_records_were_set_aside(monkeypatch):
    rows = _stats_rows()
    rows[0]['hourly_set_aside'] = 848
    _stub(monkeypatch, rows)
    out = _run(mcp_server.get_salary_stats())
    assert ('Note: 848 "per Hour" payroll records left out of the hourly rates above: their '
            'rates are over $1,000 an hour') in out
    assert 'annual rates filed as hourly' in out
    # none set aside: no note
    _stub(monkeypatch, _stats_rows())
    assert 'set aside' not in _run(mcp_server.get_salary_stats())


def test_a_basis_whose_every_rate_was_set_aside_never_reads_as_unpublished(monkeypatch):
    rows = _stats_rows()
    rows[0].update(rated_records=0, avg_rate=None, min_rate=None, max_rate=None, hourly_set_aside=430)
    _stub(monkeypatch, rows)
    out = _run(mcp_server.get_salary_stats())
    line = next(l for l in out.splitlines() if l.startswith('| per Hour |'))
    assert 'rates set aside' in line and 'no base rate published' not in line
    # A basis with no rate at all still says so.
    rows[0]['hourly_set_aside'] = 0
    _stub(monkeypatch, rows)
    line = next(l for l in _run(mcp_server.get_salary_stats()).splitlines() if l.startswith('| per Hour |'))
    assert 'no base rate published' in line


def test_top_salaries_flags_an_hourly_rate_that_is_annual(monkeypatch):
    rows = TOP + [dict(first_name='C', last_name='CUSTODIAN', agency_name='DOE CUSTODIAL PAYROL', fy='2025',
                       records=1, regular_gross=170000.0, ot_paid=0.0, title='CUSTODIAN ENGINEER',
                       basis='per Hour', base_rate=190941.71)]
    _stub(monkeypatch, rows)
    out = _run(mcp_server.get_top_salaries())
    assert 'Base rate: $190,941.71 per hour as filed (likely an annual rate filed as hourly)' in out
    assert 'Note: 1 base rate above is filed "per Hour" but over $1,000 an hour' in out
    assert out.count('likely an annual rate') == 1, "a per-Day or per-Annum rate is flagged"
    _stub(monkeypatch, TOP)
    assert 'filed as hourly' not in _run(mcp_server.get_top_salaries())
