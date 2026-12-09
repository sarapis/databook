"""The org profile's civil service figures: one year at a time, every row counted.

Four defects fixed 2026-10-19, each measured on prod (PR description):

- The About tab's "Positions" pie summed the Civil List over EVERY calendar year
  on file. The Civil List is one row per person per year, so Sanitation's top
  title read $5.65B (12 years) against $573M for its 7,653 people in 2025.
- The Payroll tab's yearly chart summed the tab's TABLE, which is one 10,000-row
  page (newest fiscal year first) of TEXT amounts. Sanitation's chart showed one
  partial year: 10,000 of FY2025's 11,144 records.
- Demographics pay bands: toFin() rounds to whole dollars, so each of the 185
  $0.50-wide bands ("30.0-30.49", 7,900 of 96,168 rows) read "$30-$30".
- The org controllers passed three title-stats URLs hardcoded to title 51810 that
  no org view reads, and the title header carried a commented-out chart.
"""
import json
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _read(*parts):
    return open(os.path.join(ROOT, *parts), encoding="utf-8").read()


def _code(src):
    """Python source without comment lines, so an explanation cannot satisfy a check."""
    return "\n".join(l for l in src.split("\n") if not l.lstrip().startswith("#"))


def _func(src, name):
    m = re.search(rf"^async def {name}\b", src, re.M)
    assert m, f"{name} not found"
    body = src[m.start():]
    end = re.search(r"\n(?=[^\s)])", body[1:])
    return body[:end.start() + 1] if end else body


MAIN = _code(_read("api", "main.py"))
ORGS = _read("app", "app", "Http", "Controllers", "Organizations.php")
PAYROLL_VIEW = _read("app", "resources", "views", "orgCharts", "payroll.blade.php")


def test_org_civillist_aggregate_is_one_calendar_year():
    body = _func(MAIN, "organization_civillist_aggregated")
    assert 'AND "CALENDAR YEAR" = (SELECT max("CALENDAR YEAR") FROM civillist WHERE "wegov-org-id"=$1)' in body
    # The page names the year it shows, so the year travels with the rows.
    assert '"CALENDAR YEAR" AS year' in body
    view = _read("app", "resources", "views", "organization.blade.php")
    assert "#spending_by_title_year" in view and "vv[0]['year']" in view


def test_org_payroll_by_year_is_summed_in_sql_over_every_row():
    body = _func(MAIN, "organization_payroll_by_year")
    assert "@app.get('/get/orgs/stats-payroll/{id}'" in MAIN
    assert 'GROUP BY "Fiscal Year"' in body
    assert "LIMIT" not in body.upper().replace("_LIMIT", "")
    for col in ('"Regular Gross Paid"', '"Total OT Paid"', '"Total Other Pay"'):
        assert col in body


def test_the_payroll_chart_reads_the_aggregate_never_the_table():
    code = re.sub(r"//[^\n]*", "", PAYROLL_VIEW)
    assert "datatable.rows" not in code, "the table is one page; summing it undercounts"
    assert "{{ Js::from($payrollStatsUrl) }}" in code
    # A failed request says so instead of hiding the card as if there were no payroll.
    assert "resp.error || resp.unexpected" in code
    # The one controller path that renders orgCharts.payroll passes the URL (/orgChartsXHR is gone: review 2026-11-14 H2).
    assert ORGS.count("'payrollStatsUrl' => DatabookAPI::url(\"/get/orgs/stats-payroll/{$id}\")") == 1


def test_no_org_or_title_page_carries_a_hardcoded_title():
    for path in (("app", "app", "Http", "Controllers", "Organizations.php"),
                 ("app", "app", "Http", "Controllers", "Titles.php"),
                 ("app", "resources", "views", "sub", "titleheader.blade.php")):
        src = _read(*path)
        assert "/get/titles/51810/" not in src, path
        assert "employeesStatsUrl" not in src, path


def _pay_band_js():
    src = _read("app", "app", "Custom", "OrgsDatasets.php")
    block = src[src.index("'demographics' => ["):]
    m = re.search(r"'(function \(r\) \{.*?\n\s*\})',", block, re.S)
    assert m, "pay band formatter not found"
    return m.group(1)


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_demographics_pay_band_keeps_cents():
    fn = _pay_band_js()
    bands = ["30.0-30.49", "100000-104999", "0-4999", "118754.0-118754.49", "", "odd"]
    # escHtml as script.js defines it: the renderer escapes a band it cannot read (review 2026-11-20 M18)
    esc = re.search(r"^function escHtml\(.*?^\}", _read("app", "public", "js", "script.js"), re.S | re.M).group(0)
    script = f"{esc}\nvar f = {fn}; console.log(JSON.stringify({json.dumps(bands)}.map(function (b) {{ return f({{'Pay Band': b}}) }})))"
    out = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
    assert out == ["$30.00-$30.49", "$100,000-$104,999", "$0-$4,999",
                   "$118,754.00-$118,754.49", "", "odd"]
