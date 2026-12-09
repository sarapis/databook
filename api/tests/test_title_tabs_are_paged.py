"""A title page's table tabs serve ONE PAGE and the total, never a silent 10,000.

⚠⚠ THE DEFECT (measured on the live api 2026-10-26): `/get/titles/{id}/{tbl}` cut
every tab at `LIMIT 10000` with no total, so Sanitation Worker's Candidates tab
(70112, exam 2060) showed 10,000 of its list's 31,309 names as if they were all of
them, in no particular order (`ORDER BY 1, ctid`). The Employees tab had the same cap:
fine for 70112's 7,653 people in 2025, not for the titles whose Civil List runs to
hundreds of thousands of rows (70210 ≈ 262k).

The fix is the org tabs' contract (test_org_notice_tabs_are_paged.py): a page from
`offset` in a total order ending in ctid, with `total`, `limit`, `offset` and `order`;
the controller passes `?offset=`; the view says "showing X-Y of M" and links the rest.
Candidates opens on score, highest first, so page 1 is the top of the list.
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


def _fake_select(total, page_rows):
    """A `select` that answers a count with `total` and a page with `page_rows` rows."""
    calls = []

    async def fake(sql, params=()):
        calls.append((sql, list(params)))
        if 'count(*)' in sql:
            return {'rows': [{'n': total}]}
        return {'rows': [{'List No': str(i)} for i in range(page_rows)]}
    return fake, calls


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as fh:
        return fh.read()


@pytest.mark.asyncio
async def test_the_candidates_tab_serves_the_top_of_the_list_and_says_the_total(client):
    fake, calls = _fake_select(31309, 10000)
    with patch.object(main, 'select', new=AsyncMock(side_effect=fake)):
        resp = await client.get('/get/titles/70112/civillistactive')
    assert resp.status_code == 200
    body = resp.json()
    assert body['total'] == 31309 and body['limit'] == 10000 and body['offset'] == 0
    assert len(body['rows']) == 10000
    page = [s for s, _ in calls if 'count(*)' not in s]
    assert len(page) == 1, page
    # Highest score first, then list number; numbers only where the text IS a number.
    assert re.search(r'ORDER BY CASE WHEN trim\("Adj\. FA"::text\) ~ .* DESC NULLS LAST, '
                     r'CASE WHEN trim\("List No"::text\) ~ .* NULLS LAST, ctid LIMIT 10000 OFFSET 0$', page[0]), page[0]
    assert body['order'] == 'score, highest first'


@pytest.mark.asyncio
async def test_the_employees_tab_pages_through_every_year_newest_first(client):
    fake, calls = _fake_select(262000, 10000)
    with patch.object(main, 'select', new=AsyncMock(side_effect=fake)):
        resp = await client.get('/get/titles/70210/civillist?offset=20000')
    body = resp.json()
    assert body['total'] == 262000 and body['offset'] == 20000
    page = [(s, p) for s, p in calls if 'count(*)' not in s][0]
    assert page[0].endswith('ORDER BY "CALENDAR YEAR" DESC, "wegov-org-id", ctid LIMIT 10000 OFFSET 20000'), page[0]
    count = [(s, p) for s, p in calls if 'count(*)' in s][0]
    # The count reads the same rows as the page: the padded City code.
    assert 'FROM civillist WHERE "TITLE CODE"=$1' in count[0] and count[1] == page[1] == ['70210']
    assert body['order'] == 'calendar year, newest first'


@pytest.mark.asyncio
async def test_a_page_that_holds_every_row_is_not_counted(client):
    fake, calls = _fake_select(999999, 39)
    with patch.object(main, 'select', new=AsyncMock(side_effect=fake)):
        resp = await client.get('/get/titles/70112/nycjobs')
    body = resp.json()
    assert body['total'] == 39 and body['offset'] == 0
    assert not [s for s, _ in calls if 'count(*)' in s], 'counted a page that was not full'


@pytest.mark.asyncio
@pytest.mark.parametrize('bad', ['-1', 'x', '10000001'])
async def test_a_bad_offset_is_a_422_that_never_reaches_the_db(client, bad):
    with patch.object(main, 'select', new=AsyncMock()) as sel:
        resp = await client.get(f'/get/titles/70112/civillistactive?offset={bad}')
    assert resp.status_code == 422
    assert sel.await_count == 0


def test_the_controller_asks_for_the_page_it_was_opened_at():
    ctl = _read('app', 'app', 'Http', 'Controllers', 'Titles.php')
    fn = ctl[ctl.index('public function section('):]
    fn = fn[:fn.index('public function ', 10)]
    assert '/get/titles/" . rawurlencode((string) $id) . "/{$details[\'table\']}?offset=" . Organizations::pageOffset()' in fn
    assert "'paged' => (bool)$details," in fn
    # The offset reaches an api URL: digits only, through the one validator.
    org = _read('app', 'app', 'Http', 'Controllers', 'Organizations.php')
    assert 'public static function pageOffset(): int' in org


def test_the_title_tab_says_what_a_page_shows_through_the_shared_note():
    view = _read('app', 'resources', 'views', 'titlesection.blade.php')
    assert 'id="section-page-note"' in view and 'tabPageNote(payload);' in view
    for cls in ('page-note-text', 'page-note-newer', 'page-note-older'):
        assert cls in view, cls
    js = _read('app', 'public', 'js', 'script.js')
    assert js.count('function tabPageNote(') == 1
    assert 'function orgTabPageNote(' not in _read('app', 'resources', 'views', 'orgsection.blade.php')


@pytest.mark.asyncio
async def test_the_candidates_tab_finds_a_transit_title_by_the_lists_own_code(client):
    """⚠ 2026-11-30: keyed on `wegov-service-title-id`, the tab showed nobody for the 70 Transit
    titles the City's titles dataset omits (Conductor 91207: 0 names under an Overview of
    40,081). It is keyed on the list's own "List Title Code", as the rollup counts, padded
    like every title route (site_consistency checks the two agree weekly)."""
    fake, calls = _fake_select(40081, 10000)
    with patch.object(main, 'select', new=AsyncMock(side_effect=fake)):
        resp = await client.get('/get/titles/91207/civillistactive')
    assert resp.status_code == 200 and resp.json()['total'] == 40081
    for sql, params in calls:
        assert 'WHERE "List Title Code"=$1' in sql and 'wegov-service-title-id' not in sql, sql
        assert params == ['91207']
    with patch.object(main, 'select', new=AsyncMock(side_effect=fake)):
        await client.get('/get/titles/4905/civillistactive')
    assert calls[-1][1] == ['04905']
