"""A title's Job Opportunities tab lists one row per open POSTING, and its total is the badge's.

⚠ THE BUG (titles review, 2026-11-17, entry 3). Community Coordinator's tab badge and lead
read 119 open postings while the tab's table read "of 242 entries": the table listed every
LISTING for the title (most jobs are listed twice, Internal and External, under one Job ID)
and kept the ones past their Post Until date. One rule now decides an open posting,
`modules/jobpostings`, read by the rollup (the badge) and by the tab; measured on prod
2026-11-18, 56058's tab totals 120, its badge 120. site_consistency checks the two weekly.
"""
import importlib.util
import os
import re

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(API)


def _jobpostings():
    spec = importlib.util.spec_from_file_location("jobpostings_t", os.path.join(API, "modules", "jobpostings.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _src(*parts):
    return open(os.path.join(ROOT, *parts), encoding="utf-8").read()


def test_the_tab_query_folds_listings_into_open_postings():
    jp = _jobpostings()
    rows, count = jp.title_tab_sql(10000, 0)
    for sql in (rows, count):
        flat = " ".join(sql.split())
        assert 'FROM l GROUP BY "Job ID" HAVING' in flat, "the tab lists listings again: each job twice"
        assert "HAVING " + jp.open_having("current_date") in flat, "the tab keeps postings past Post Until"
        assert jp.TITLE_CODE_SQL + " = $1" in flat, "keyed differently from the badge (build_title_rollups)"
        assert 'DISTINCT ON (l."Job ID")' in flat
    assert '"Posted as"' in rows and "LIMIT 10000 OFFSET 0" in rows
    assert count.rstrip().endswith("SELECT count(*) AS n FROM one")


def test_the_tab_endpoint_and_the_badge_read_the_one_rule():
    main = _src("api", "main.py")
    branch = main[main.index("    if tbl == 'nycjobs':"):main.index("    elif tbl == 'civillist':")]
    assert "jobpostings.title_tab_sql(_ROW_CAP, offset)" in branch
    assert "count_sql if tbl == 'nycjobs'" in main, "the tab's total counts listings, not postings"
    rollup = _src("api", "build_title_rollups.py")
    jobs_sql = rollup[rollup.index("JOBS_SQL = "):rollup.index("JOBS_PUBLISHED_SQL =")]
    for name in ("jobpostings.TITLE_CODE_SQL", "jobpostings.UNTIL_SQL", "jobpostings.NO_UNTIL_SQL",
                 "jobpostings.open_having('$1')"):
        assert name in jobs_sql, f"the rollup's open-posting rule no longer reads {name}"


def test_the_mcp_tool_spells_the_same_dates():
    jp = _jobpostings()
    mcp = _src("api", "mcp_server.py")
    posted = re.search(r'_JOB_POSTED_SQL = \(r"""(.*?)"""\)', mcp).group(1)
    until = re.search(r'_JOB_UNTIL_SQL = \(r"""(.*?)"""\s*\n\s*r"""(.*?)"""\)', mcp)
    assert posted == jp.POSTED_SQL
    assert until.group(1) + until.group(2) == jp.UNTIL_SQL


def test_the_tab_shows_how_each_posting_is_listed():
    src = _src("app", "app", "Custom", "TitlesDatasets.php")
    jobs = src[src.index("'jobs' => ["):src.index("'details' =>", src.index("'jobs' => ["))]
    hdrs = re.findall(r"'([^']+)'", re.search(r"'hdrs' => \[(.*?)\]", jobs).group(1))
    flds = re.search(r"'flds' => \[(.*?)\],\s*\n\s*'visible'", jobs, re.S).group(1)
    visible = re.search(r"'visible' => \[(.*?)\]", jobs).group(1).split(",")
    n_flds = len(re.findall(r"^\s*'(?:function|\")", flds, re.M))
    assert "Posted as" in hdrs
    assert len(hdrs) == n_flds == len(visible), (hdrs, n_flds, len(visible))
    assert 'r["Posted as"]' in flds


def test_the_open_list_for_the_jobs_page_folds_by_the_same_rule():
    """GET /get/jobs/open (SEO review 2026-12-02): /jobs prints every open posting in its HTML,
    counted by this one rule (1,329 on prod 2026-12-02, the browser fold's figure too)."""
    jp = _jobpostings()
    rows, count = jp.open_list_sql(5000)
    tab_rows, _ = jp.title_tab_sql(10, 0)
    for sql in (rows, count):
        flat = " ".join(sql.split())
        assert 'FROM l GROUP BY "Job ID" HAVING ' + jp.open_having("current_date") in flat, "lists listings, or closed postings"
        assert 'DISTINCT ON (l."Job ID")' in flat and "FROM nycjobs WHERE TRUE" in flat
    assert rows.startswith(jp._open_cte("TRUE")) and tab_rows.startswith(jp._open_cte(jp.TITLE_CODE_SQL + " = $1")), \
        "the page's list and the title tab fold with different SQL"
    assert "LIMIT 5000" in rows and 'ORDER BY posted DESC' in rows
    assert jp.TITLE_CODE_SQL + " AS title_code" in rows
    main = _src("api", "main.py")
    ep = main[main.index("@app.get('/get/jobs/open'"):main.index("@app.get('/get/jobs/all'")]
    assert "jobpostings.open_list_sql(" in ep and '"total": total' in ep
