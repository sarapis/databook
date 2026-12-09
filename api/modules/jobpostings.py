"""What an open NYC Jobs posting is, said once (titles review, 2026-11-18, entry 3).

`nycjobs` has one row per LISTING. The City's portal lists most jobs twice, Internal and
External, under one Job ID, and a reposted ID can carry 4 or 6 rows. A POSTING is a Job ID;
it is open while any of its listings is, and a listing with no Post Until date is open. A
Post Until that does not parse (not DD-MON-YYYY) is NOT open, here and in the browser alike
(review 2026-11-20 L21); the title rollup refuses a build with listings and no open posting.

Readers of this rule:
- the title rollup's `open_postings` (build_title_rollups.JOBS_SQL): a title's tab badge,
  its Overview and the explorer;
- a title's Job Opportunities tab (main.get_subdataset_related_to_civil_title, `nycjobs`):
  one row per open posting, so its total is the badge's;
- the MCP `search_jobs` tool (mcp_server._JOB_UNTIL_SQL, the same expression);
- GET /get/jobs/open (open_list_sql): the postings /jobs prints in its own HTML.
/jobs and the Jobs Dashboard apply the same rule in the browser (js/db-job-postings.js).

Dependency-free: tests load it by path.
"""

# Parsed dates. A value in another shape parses to NULL rather than raising.
POSTED_SQL = r"""to_date(substring("Posting Date" from '^\d{1,2}/\d{1,2}/\d{4}'), 'MM/DD/YYYY')"""
UNTIL_SQL = (r"""CASE WHEN trim("Post Until") ~ '^\d{1,2}-[A-Za-z]{3}-\d{4}$' """
             r"""THEN to_date(trim("Post Until"), 'DD-MON-YYYY') END""")
NO_UNTIL_SQL = """nullif(trim(coalesce("Post Until", '')), '') IS NULL"""

# A title's postings are keyed on the listing's own title code, padded as the City's other
# tables store it. `wegov-service-title-id` is the same value except on rows the normalizer
# left blank (10 of 2,622 on 2026-11-18), which this key keeps.
TITLE_CODE_SQL = """lpad(trim("Title Code No"), 5, '0')"""


def open_having(date_param: str) -> str:
    """The HAVING clause over one Job ID's listings (columns `no_until`, `until`):
    open while any listing is, on `date_param` (a SQL expression)."""
    return f"bool_or(no_until) OR max(until) >= {date_param}"


def title_tab_sql(limit: int, offset: int) -> tuple[str, str]:
    """A title's open postings, one row each, and their count; both take the padded
    title code as $1.

    Each row is the posting's newest listing (latest Posting Date, then latest Post Until:
    a repost's dates win, as on /jobs), every column the tab reads, plus "Posted as": the
    listing types the Job ID carries ("External & Internal"). Ordered by agency, then
    newest posted first."""
    base = _open_cte(f"{TITLE_CODE_SQL} = $1")
    rows = (base + """
SELECT * FROM one ORDER BY "wegov-org-id", posted DESC NULLS LAST, "Job ID"
LIMIT {} OFFSET {}""".format(int(limit), int(offset)))
    count = base + "\nSELECT count(*) AS n FROM one"
    return rows, count


def _open_cte(where: str) -> str:
    """The open postings among the listings `where` selects: CTE `one`, each posting's newest
    listing plus "Posted as". The one place the fold is written in SQL."""
    return f"""
WITH l AS (
    SELECT *, {POSTED_SQL} AS posted, {UNTIL_SQL} AS until, {NO_UNTIL_SQL} AS no_until
    FROM nycjobs WHERE {where}),
p AS (
    SELECT "Job ID" AS job_id,
           string_agg(DISTINCT nullif(trim("Posting Type"), ''), ' & ' ORDER BY nullif(trim("Posting Type"), '')) AS "Posted as"
    FROM l GROUP BY "Job ID"
    HAVING {open_having('current_date')}),
one AS (
    SELECT DISTINCT ON (l."Job ID") l.*, p."Posted as"
    FROM l JOIN p ON p.job_id = l."Job ID"
    ORDER BY l."Job ID", l.posted DESC NULLS LAST, l.until DESC NULLS LAST, l."Posting Type")"""


# What /jobs prints in its own HTML (SEO review, 2026-12-02): GET /get/jobs/open.
OPEN_LIST_COLUMNS = ('"Job ID"', '"Business Title"', '"Civil Service Title"', f'{TITLE_CODE_SQL} AS title_code',
                     '"Agency"', '"wegov-org-name"', '"wegov-org-id"', '"Salary Range From"', '"Salary Range To"',
                     '"Salary Frequency"', '"Posted as"', '"Posting Date"', '"Post Until"')


def open_list_sql(limit: int) -> tuple[str, str]:
    """Every open posting, one row each (the title tab's rule), the columns /jobs prints,
    newest posted first; and their count. No parameters."""
    base = _open_cte("TRUE")
    rows = base + """
SELECT {} FROM one ORDER BY posted DESC NULLS LAST, "Job ID"
LIMIT {}""".format(", ".join(OPEN_LIST_COLUMNS), int(limit))
    count = base + "\nSELECT count(*) AS n FROM one"
    return rows, count
