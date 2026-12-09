"""The org profile's table tabs serve ONE PAGE and the total, never every row.

⚠⚠ THE DEFECT (measured on the live api 2026-10-12, Sanitation, 170010827):
`/get/orgs/notices/{id}` returned 42,403 rows, 47.1 MB, 8.7 s and
`/get/orgs/changeofpersonnel/{id}` 40,910 rows, 43.8 MB, 6.8 s, to any
anonymous client. All ten City Record tab routes were `SELECT * FROM crol WHERE
org = $1` with no LIMIT: a whole result set materialized as a Python list of
dicts, the shape that has run this api out of memory before (#100/#101).

⚠⚠ AND THE ONE CAP THAT EXISTED WAS SILENT: `/get/orgs/section/{id}/{tbl}` cut
at `LIMIT 10000` with no ORDER BY and no count, so Sanitation's Civil List and
Payroll tabs each showed an arbitrary 10,000 rows (any years) as if complete.

The fix: each route answers a page from `offset` in a total order ending in
ctid, with `total`, `limit` and `offset`; the controller passes `?offset=`; the
view says "showing X-Y of M" and links the other pages.
"""
import os
import re
import sys
from unittest.mock import AsyncMock, patch

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import main  # noqa: E402

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(API)

NOTICE_TABS = ['notices', 'changeofpersonnel', 'publichearings', 'contractawards',
               'specialmaterials', 'agencyrules', 'propertydisposition', 'courtnotices',
               'procurement', 'events']
DSNY = '170010827'


def _fake_select(total, page_rows):
    """A `select` that answers a count with `total` and a page with `page_rows` rows."""
    calls = []

    async def fake(sql, params=()):
        calls.append(sql)
        if 'count(*)' in sql:
            return {'rows': [{'n': total}]}
        return {'rows': [{'RequestID': str(i)} for i in range(page_rows)]}
    return fake, calls


@pytest.mark.asyncio
@pytest.mark.parametrize('tab', NOTICE_TABS)
async def test_every_org_notice_tab_serves_one_page_and_the_total(client, tab):
    fake, calls = _fake_select(42403, 1000)
    with patch.object(main, 'select', new=AsyncMock(side_effect=fake)):
        resp = await client.get(f'/get/orgs/{tab}/{DSNY}?offset=2000')
    assert resp.status_code == 200
    body = resp.json()
    assert body['total'] == 42403 and body['limit'] == 1000 and body['offset'] == 2000
    assert len(body['rows']) == 1000
    page = [s for s in calls if 'count(*)' not in s]
    assert len(page) == 1, page
    # One page, in a total order (OFFSET pages must neither repeat nor skip).
    assert re.search(r'ORDER BY \w+ DESC NULLS LAST, ctid LIMIT 1000 OFFSET 2000$', page[0]), page[0]
    assert 'newest first' in body['order']


@pytest.mark.asyncio
@pytest.mark.parametrize('bad', ['-1', 'x', '10000001'])
async def test_a_bad_offset_is_a_422_that_never_reaches_the_db(client, bad):
    with patch.object(main, 'select', new=AsyncMock()) as sel:
        resp = await client.get(f'/get/orgs/changeofpersonnel/{DSNY}?offset={bad}')
    assert resp.status_code == 422
    assert sel.await_count == 0


@pytest.mark.asyncio
async def test_the_section_tab_says_its_total_when_the_page_is_full(client):
    fake, calls = _fake_select(151234, 10000)
    with patch.object(main, 'select', new=AsyncMock(side_effect=fake)):
        resp = await client.get(f'/get/orgs/section/{DSNY}/civillist')
    body = resp.json()
    assert body['total'] == 151234 and body['limit'] == 10000 and body['offset'] == 0
    page = [s for s in calls if 'count(*)' not in s][0]
    assert page.endswith('ORDER BY "CALENDAR YEAR" DESC NULLS LAST, ctid LIMIT 10000 OFFSET 0'), page
    assert body['order'] == 'calendar year, newest first'


@pytest.mark.asyncio
async def test_the_section_tab_does_not_count_a_page_that_holds_every_row(client):
    fake, calls = _fake_select(999999, 37)
    with patch.object(main, 'select', new=AsyncMock(side_effect=fake)):
        resp = await client.get(f'/get/orgs/section/{DSNY}/nycjobs')
    body = resp.json()
    assert body['total'] == 37
    assert not [s for s in calls if 'count(*)' in s], 'counted a page that was not full'
    assert [s for s in calls if 'count(*)' not in s][0].endswith('ORDER BY ctid LIMIT 10000 OFFSET 0')


def _code(path):
    src = open(path, encoding='utf-8').read()
    return '\n'.join(l for l in src.split('\n') if not l.lstrip().startswith(('#', '//')))


def _org_routes():
    """Each `/get/orgs/...` handler in main.py: (path, body), comments stripped."""
    code = _code(os.path.join(API, 'main.py'))
    out = []
    for m in re.finditer(r"@app\.get\('(/get/orgs/[^']*)'", code):
        nxt = re.search(r'\n@app\.', code[m.end():])
        out.append((m.group(1), code[m.end(): m.end() + nxt.start()] if nxt else code[m.end():]))
    return out


# Routes that read crol without a row cap ON PURPOSE: the RSS and iCal feeds are
# bounded by a one-week window (Sanitation: 1 and 2 rows, measured 2026-10-12).
_WINDOWED_FEEDS = {'/get/orgs/icalevents/{id}', '/get/orgs/rssnews/{id}'}


def test_no_org_route_reads_crol_without_a_row_cap():
    routes = _org_routes()
    assert len(routes) > 30, 'the route scan found too few routes to mean anything'
    crol = [(p, b) for p, b in routes if 'FROM crol' in b or '_org_notice_page' in b]
    assert len(crol) >= 14
    for path, body in crol:
        if path in _WINDOWED_FEEDS:
            assert "INTERVAL '1 week'" in body, path
            continue
        # A count is one row whatever the org.
        if body.count('FROM crol') == len(re.findall(r'SELECT count\(\*\)(?: AS \w+)? FROM crol', body)):
            continue
        assert 'LIMIT' in body or '_org_notice_page(' in body, f'{path} reads crol uncapped'


def test_the_controller_passes_the_offset_and_the_paged_flag():
    ctl = _code(os.path.join(ROOT, 'app', 'app', 'Http', 'Controllers', 'Organizations.php'))
    fn = ctl[ctl.index('public function orgSection('):]
    fn = fn[:fn.index('public function ', 10)]
    assert "'?offset=' . self::pageOffset()" in fn
    assert '/get/orgs/section/{$id}/{$details[\'table\']}?offset=" . self::pageOffset()' in fn
    assert "'paged' =>" in fn
    # The offset reaches an api URL: digits only.
    po = ctl[ctl.index('function pageOffset('):]
    assert 'ctype_digit($o)' in po[:400]


def test_every_city_record_tab_is_declared_paged():
    ds = open(os.path.join(ROOT, 'app', 'app', 'Custom', 'OrgsDatasets.php'), encoding='utf-8').read()
    for tab in NOTICE_TABS:
        i = ds.index(f"'fapireq' => '/get/orgs/{tab}/%s',")
        assert "'paged' => true," in ds[i:i + 200], f'{tab} tab is not paged'


def test_the_view_says_what_a_page_shows_and_links_the_rest():
    view = open(os.path.join(ROOT, 'app', 'resources', 'views', 'orgsection.blade.php'), encoding='utf-8').read()
    assert 'id="section-page-note"' in view
    assert 'tabPageNote(payload);' in view
    # One function for every paged tab, org and title (2026-10-26): app/public/js/script.js.
    js = open(os.path.join(ROOT, 'app', 'public', 'js', 'script.js'), encoding='utf-8').read()
    fn = js[js.index('function tabPageNote('):]
    fn = fn[:fn.index('\n}\n')]
    for needle in ("' of ' + total.toLocaleString()", "searchParams.set('offset'", '.page-note-older',
                   '.page-note-newer', 'payload.error'):
        assert needle in fn, needle
