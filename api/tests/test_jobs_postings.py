"""A job POSTING is a Job ID; `nycjobs` has one row per LISTING. Both surfaces count postings.

⚠⚠ THE BUG. The City's portal lists most postings twice, Internal and External, under one
Job ID; a reposted ID can carry 4 or 6 rows. Measured 2026-10-12 (/get/jobs/all, matching
Socrata kpav-sd4t): 2,697 rows, 1,390 Job IDs, 1,279 listed both ways. So:
- `search_jobs {"agency":"Technology and Innovation"}` printed "Found 26 job postings" for
  OTI's 13, each ID twice, with no posting or closing date;
- /jobs read "Showing … of 2,697 jobs";
- both listed the 145 postings already past every Post Until date;
- and the tool sorted "Posting Date" (MM/DD/YYYY text) as text, i.e. by month.

The MCP tool is pinned by running it against a stubbed `query` (it needs the `mcp`
package: skipped without it, run in CI's api job with REQUIRE_MCP=1). The page's fold
is pinned by running its JavaScript in node over a fixture (skipped if node is absent).
"""
import asyncio
import datetime
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
API = os.path.join(ROOT, 'api')
JOBS_VIEW = os.path.join(ROOT, 'app', 'resources', 'views', 'jobs.blade.php')


# ── the MCP tool ──────────────────────────────────────────────────────────────

def _mcp_server():
    if os.environ.get('REQUIRE_MCP') != '1':
        pytest.importorskip('mcp')
    sys.path.insert(0, API)
    import mcp_server
    return mcp_server


def _posting(job_id, **kw):
    row = dict(job_id=job_id, agency='TECHNOLOGY & INNOVATION', title='CCEWiN Engineer',
               sal_from='68214', sal_to='125000', sal_freq='Annual', category='Technology',
               career_level='Experienced (non-manager)', posting_types='External and Internal',
               listings=2, positions=1, posted=datetime.date(2026, 10, 5),
               until=datetime.date(2026, 12, 4), no_until=False, is_open=True,
               postings=13, closed=2, listing_rows=26, openings=13, as_of=datetime.date(2026, 10, 12))
    row.update(kw)
    return row


def _stub(monkeypatch, mcp_server, rows):
    calls = []

    async def query(sql, *params):
        calls.append((sql, params))
        return rows
    monkeypatch.setattr(mcp_server, 'query', query)
    return calls


def test_search_jobs_counts_postings_by_job_id_never_listings(monkeypatch):
    m = _mcp_server()
    calls = _stub(monkeypatch, m, [_posting('785483'), _posting('784749')])
    out = asyncio.run(m.search_jobs())
    sql = calls[0][0]
    assert re.search(r'GROUP BY job_id\s*\n', sql), "search_jobs counts listing rows again: every posting twice"
    assert '**13 job postings**' in out and '26 listings' in out
    assert 'Found 26' not in out


def test_search_jobs_prints_each_postings_dates_and_positions(monkeypatch):
    m = _mcp_server()
    _stub(monkeypatch, m, [_posting('785483'), _posting('1', until=None, no_until=True, positions=3)])
    out = asyncio.run(m.search_jobs())
    assert 'Posted October 5, 2026 · Post Until December 4, 2026 · 1 position' in out
    assert 'no Post Until date published · 3 positions' in out


def test_search_jobs_excludes_closed_postings_by_default_and_says_so(monkeypatch):
    m = _mcp_server()
    calls = _stub(monkeypatch, m, [_posting('785483')])
    out = asyncio.run(m.search_jobs())
    sql, params = calls[0]
    assert re.search(r'\n\s*WHERE is_open OR \$\d+\s*\n\s*ORDER BY', sql) and False in params, (
        "closed postings are listed by default again")
    assert '2 matching postings past their Post Until date are excluded' in out
    assert 'include_closed=true' in out
    calls = _stub(monkeypatch, m, [_posting('785483')])
    asyncio.run(m.search_jobs(include_closed=True))
    assert True in calls[0][1]


def test_search_jobs_sorts_and_compares_parsed_dates_never_text(monkeypatch):
    m = _mcp_server()
    calls = _stub(monkeypatch, m, [])
    asyncio.run(m.search_jobs())
    sql = calls[0][0]
    assert "to_date(" in sql and "'MM/DD/YYYY'" in sql and "'DD-MON-YYYY'" in sql
    assert 'ORDER BY "Posting Date"' not in sql, "a MM/DD/YYYY text sort orders by month"
    assert 'ORDER BY posted DESC' in sql


@pytest.mark.parametrize('rows', [[], [_posting('785483')]])
def test_search_jobs_prints_the_portal_scope_in_its_output(monkeypatch, rows):
    """The caveat was in the docstring only: "Education" returned "No job postings found"."""
    m = _mcp_server()
    _stub(monkeypatch, m, rows)
    out = asyncio.run(m.search_jobs(agency=None))
    assert 'central careers portal' in out and 'Department of Education' in out
    assert 'hire elsewhere' in out


def test_the_scope_note_no_longer_claims_the_das_and_borough_presidents_are_absent():
    """Measured 2026-10-12: four District Attorneys (Bronx 55 postings) and three Borough
    Presidents DO post on the portal. The note named them as absent."""
    src = open(os.path.join(API, 'mcp_server.py'), encoding='utf-8').read()
    views = [open(os.path.join(ROOT, 'app/resources/views', f), encoding='utf-8').read()
             for f in ('jobs.blade.php', 'organization.blade.php', 'titles_overview.blade.php',
                       'orgsection.blade.php')]
    for text in [src] + views:
        flat = ' '.join(text.split())
        assert 'the District Attorneys and the Borough Presidents' not in flat
        assert 'the District Attorneys and the Borough Presidents all have ZERO' not in flat


# ── the /jobs page ────────────────────────────────────────────────────────────

FOLD_JS = os.path.join(ROOT, 'app', 'public', 'js', 'db-job-postings.js')
DASHBOARD_VIEW = os.path.join(ROOT, 'app', 'resources', 'views', 'titles_overview.blade.php')


def _fold_js():
    # The rule lives once, in js/db-job-postings.js, read by /jobs and the Jobs Dashboard (2026-11-17).
    src = open(FOLD_JS, encoding='utf-8').read()
    assert 'function fold(listings)' in src, "the shared script no longer folds listings into postings"
    return src + '\nvar foldPostings = globalThis.DBJobPostings.fold;\n'


def _listing(job_id, ptype, posted, until):
    return {'jobId': job_id, 'postingType': ptype, 'postingDate': posted, 'postUntil': until}


@pytest.mark.skipif(not shutil.which('node'), reason='node not installed')
def test_the_jobs_page_counts_open_postings_once_each():
    far = '05-DEC-2099'
    listings = [
        _listing('1', 'External', '10/06/2026', far), _listing('1', 'Internal', '10/06/2026', far),
        # a reposted ID: four listings, one posting, its latest dates win
        _listing('2', 'External', '09/20/2026', '19-NOV-2001'), _listing('2', 'Internal', '09/20/2026', '19-NOV-2001'),
        _listing('2', 'External', '09/29/2026', far), _listing('2', 'Internal', '09/29/2026', far),
        # closed: every Post Until has passed
        _listing('3', 'External', '01/02/2026', '10-OCT-2001'), _listing('3', 'Internal', '01/02/2026', '10-OCT-2001'),
        # no Post Until published: open
        _listing('4', 'External', '10/01/2026', ''),
    ]
    script = (_fold_js()
              + 'var r = foldPostings(' + json.dumps(listings) + ');\n'
              + 'console.log(JSON.stringify({ids: r.open.map(function(p){return p.jobId;}), closed: r.closed,'
              + ' listings: r.listings, types: r.open.map(function(p){return p.postingType;}),'
              + ' dates: r.open.map(function(p){return p.postingDate + "|" + p.postUntil;})}));')
    out = json.loads(subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True).stdout)
    assert out['ids'] == ['1', '2', '4'], out
    assert out['closed'] == 1 and out['listings'] == 9
    assert out['types'][0] == 'External & Internal'
    assert out['dates'][1] == '09/29/2026|' + far


def test_the_jobs_page_total_is_the_folded_count_and_says_what_it_counts():
    src = open(JOBS_VIEW, encoding='utf-8').read()
    body = src[src.index('function processJobs('):]
    body = body[:body.index('\n\t}\n')]
    assert 'foldPostings(' in body and 'ALL_JOBS = folded.open' in body, (
        "/jobs counts listing rows again: 'of 2,697 jobs' for 1,390 postings")
    assert "$('#total-count').text(ALL_JOBS.length" in body
    assert 'open job postings' in src and 'id="count-note"' in src
    # the Posting Type filter matches a posting listed either way
    assert 'j.postingTypes.indexOf(f.posting)' in src


def test_the_dashboard_and_the_jobs_page_count_with_the_one_shared_fold():
    """The Dashboard read "2,686 open positions" (listing rows) beside /jobs' 1,176 (2026-11-17)."""
    jobs = open(JOBS_VIEW, encoding='utf-8').read()
    dash = open(DASHBOARD_VIEW, encoding='utf-8').read()
    for src in (jobs, dash):
        assert "js/db-job-postings.js" in src
        assert "function foldPostings(listings)" not in src and "var MONTHS" not in src, "a second copy of the rule"
    assert "var allNorm = DBJobPostings.fold(jobs.map(normalizeJob)).open;" in dash
    assert "var foldPostings = DBJobPostings.fold" in jobs
