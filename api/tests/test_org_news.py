"""An organization's own news on its profile: the About band and the News tab (docs/PROJECT-NEWS-PLAN.md §7).

Pinned, each a class of mistake:
  - an item's kind follows from how its source is read (events calendar → meeting, notices pages → document, any
    other reader → news), and a meeting's title is split into the board's own words and its time;
  - meetings from today on are `ahead`, soonest first; everything else newest first; one link two of an org's
    sources both list is one item; a cancelled meeting stays listed, marked;
  - "Where this comes from" names each page once, links a page reader's page and an API reader's home;
  - the tab exists only for an org that publishes a source (one owner, App\\Custom\\OrgNews, failing soft), the
    About band only then, and a failed read is a 503 no-store, never a cacheable empty list;
  - the views compute nothing: they read the payload and print no provenance mark;
  - the home page's "News from the City" never lists a board's item, groups each newsroom by its org, keeps one row
    for a release several newsrooms posted (the Mayor's, "also posted by" the others), lets no newsroom take more than
    CITY_PER_SOURCE of "All", and counts board meetings ahead instead of listing them;
  - a community district shows its board's meetings only when that board posts an events calendar, failing soft.
"""
import datetime as dt
import importlib.util
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = os.path.join(ROOT, "api")
APP = os.path.join(ROOT, "app")


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, *path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


fl = _load("_follows_on", "modules", "follows.py")
cn = _load("_citynews_on", "modules", "citynews.py")
cn.fl = fl
cn.datetext = _load("_datetext_on", "modules", "datetext.py")
cn.displaycase = _load("_displaycase_on", "modules", "displaycase.py")
TODAY = dt.date(2026, 12, 6)
SEEN = dt.datetime(2026, 12, 6, 9, 0, tzinfo=dt.timezone.utc)


def _read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as fh:
        return fh.read()


BOARD = [{"id": "cb-ev", "name": "Board", "org_id": "9", "reader": "wp-events", "url": "https://cb.example/wp-json/x",
          "home": "https://cb.example/", "every_hours": 24},
         {"id": "cb-docs", "name": "Board", "org_id": "9", "reader": "page-documents",
          "url": "https://www.nyc.gov/site/cb/meetings/meeting-agendas-minutes.page", "home": "https://www.nyc.gov/site/cb/index.page"},
         {"id": "cb-docs2", "name": "Board", "org_id": "9", "reader": "page-documents",
          "url": "https://www.nyc.gov/site/cb/meetings/meeting-agendas-minutes.page", "home": "https://www.nyc.gov/site/cb/index.page"}]


def _row(i, source, url, title, published_on):
    return {"id": i, "source": source, "url": url, "title": title, "published_on": published_on, "summary": None,
            "first_seen": SEEN}


def test_kinds_follow_the_reader():
    assert cn.kind("wp-events") == "meeting"
    assert cn.kind("page-documents") == "document"
    assert {cn.kind(r) for r in cn.READERS if r not in ("wp-events", "page-documents")} == {"news"}


def test_a_meeting_title_splits_into_the_boards_words_and_its_time():
    assert cn.meeting_parts("Full Board, December 8, 2026, 7:00 pm") == ("Full Board", "7:00 pm")
    assert cn.meeting_parts("Holiday Party, December 18, 2026") == ("Holiday Party", None)
    assert cn.meeting_parts("Handbook Committee – December 8, December 8, 2026, 6:30 pm") == ("Handbook Committee – December 8", "6:30 pm")


def test_the_payload_orders_dedupes_and_marks_cancelled():
    rows = [_row(1, "cb-ev", "https://cb.example/e/2", "Full Board, December 9, 2026, 7:00 pm", "2026-12-09"),
            _row(2, "cb-ev", "https://cb.example/e/1", "Parks Committee (CANCELLED), December 9, 2026, 6:00 pm", "2026-12-09"),
            _row(3, "cb-ev", "https://cb.example/e/0", "Housing, December 1, 2026, 6:00 pm", "2026-12-01"),
            _row(4, "cb-docs", "https://www.nyc.gov/a.pdf", "November 20, 2026 Minutes", "2026-11-20"),
            _row(5, "cb-docs2", "https://www.nyc.gov/a.pdf", "November 20, 2026 Minutes", "2026-11-20"),
            _row(6, "cb-docs", "https://www.nyc.gov/b.pdf", "December 3, 2026 Agenda", "2026-12-03")]
    p = cn.org_payload(9, BOARD, {}, rows, TODAY)
    assert [i["title"] for i in p["ahead"]] == ["Parks Committee (CANCELLED)", "Full Board"]   # 6:00 before 7:00
    assert p["ahead"][0]["cancelled"] and not p["ahead"][1]["cancelled"]
    assert [i["url"] for i in p["items"]] == ["https://www.nyc.gov/b.pdf", "https://cb.example/e/0", "https://www.nyc.gov/a.pdf"]
    assert p["kinds"] == {"meeting": 3, "document": 2}
    assert p["meetings"] is True


def test_where_this_comes_from_names_each_page_once():
    p = cn.org_payload(9, BOARD, {"cb-docs2": {"status": "failing", "last_ok_at": None}}, [], TODAY)
    assert [(s["how"], s["page"]) for s in p["sources"]] == [
        ("Events calendar", "https://cb.example/"),                              # an API: its home
        ("Notices and agendas", "https://www.nyc.gov/site/cb/meetings/meeting-agendas-minutes.page")]
    assert p["sources"][1]["label"] == "Meeting agendas minutes" and p["sources"][1]["failing"] is True
    assert p["items"] == [] and p["ahead"] == []


def test_every_seed_source_org_is_listed():
    srcs = cn.load_sources()
    ids = cn.org_ids(srcs)
    assert ids == sorted(set(ids)) and all(isinstance(i, int) for i in ids)
    assert {str(i) for i in ids} == {s["org_id"] for s in srcs.values() if str(s.get("org_id") or "").isdigit()}


def test_the_router_is_public_cacheable_and_fails_closed():
    src = _read("api", "routers", "org_news.py")
    assert 'prefix="/oce/org-news"' in src
    assert 'status_code=503, headers={"Cache-Control": "no-store"}' in src
    assert "logger.error(" in src
    assert "org_news_router" in _read("api", "main.py")


def test_the_tab_has_one_owner_and_fails_soft():
    cls = _read("app", "app", "Custom", "OrgNews.php")
    assert "/oce/org-news/orgs" in cls and "Cache::put(self::ORGS_KEY, $ids, 3600)" in cls
    # Only an answer is cached; a failure is remembered apart and is never "no organization" (review of #1649).
    assert "Cache::put(self::ORGS_KEY . ':failed', true, 60)" in cls and "Cache::put(self::ORGS_KEY, [], " not in cls
    header = _read("app", "resources", "views", "sub", "orgheader.blade.php")
    assert "\\App\\Custom\\OrgNews::has($org['id'])" in header
    ctrl = _read("app", "app", "Http", "Controllers", "Organizations.php")
    assert re.search(r"protected function orgNews\(\$id, \$org\)\s*\{\s*\$has = \\App\\Custom\\OrgNews::has\(\$id\);\s*"
                     r"if \(\$has === null\) \{\s*return abort\(503\);.*?if \(!\$has\) \{\s*return abort\(404\);", ctrl, re.S)
    about = _read("app", "resources", "views", "organization.blade.php")
    assert "@if ($hasOrgNews ?? false) @include('partials.org-news.band'" in about


def test_the_views_compute_nothing_and_mark_nothing():
    for p in (("org_news.blade.php",), ("partials", "org-news", "band.blade.php"),
              ("partials", "org-news", "item.blade.php"), ("partials", "org-news", "meeting.blade.php")):
        v = _read("app", "resources", "views", *p)
        assert "provenance-mark" not in v
        assert "DatabookAPI" not in v and "preg_match" not in v, p     # no re-parsing titles or fetching here


# ── News from the City (the home page) ─────────────────────────────────────────────────────────────────────────

ORGS = {"1": {"id": "1", "type": "Elected Office", "name": "Mayor's Office", "shown": "Office of the Mayor"},
        "2": {"id": "2", "type": "Mayoral Agency", "name": "Department of Transportation", "shown": "DOT"},
        "3": {"id": "3", "type": "Elected Office", "name": "District Attorney - Kings", "shown": "Brooklyn DA"},
        "9": {"id": "9", "type": "Community Board", "name": "Board # 9", "shown": "Board 9"}}
CITY = {"mayor": {"id": "mayor", "name": "Office of the Mayor", "org_id": "1", "reader": "nycgov-articles", "url": "u"},
        "dot": {"id": "dot", "name": "DOT", "org_id": "2", "reader": "dated-list", "url": "u"},
        "da": {"id": "da", "name": "DA", "org_id": "3", "reader": "rss", "url": "u"},
        "cb-ev": dict(BOARD[0]), "cb-rss": {"id": "cb-rss", "name": "Board", "org_id": "9", "reader": "rss", "url": "u"}}


def _city(rows, counts=None):
    news, meet = cn.city_sources(CITY, ORGS)
    return cn.city_payload(news, ORGS, rows, counts or {}, meet, TODAY)


def test_groups_follow_the_org_and_a_board_is_never_listed(monkeypatch):
    monkeypatch.setattr(cn, "MAYOR_ORG", 1)
    assert [cn.city_group(ORGS[k]) for k in "1239"] == ["mayor", "agencies", "das", "boards"]
    assert cn.city_group({"id": "5", "type": "Elected Office", "name": "Office of the Comptroller"}) == "elected"
    assert cn.city_group({"id": "6", "type": "Division", "name": "Office of Prosecutor & Special Narcotics"}) == "das"
    news, meet = cn.city_sources(CITY, ORGS)
    assert {s["id"] for s in news} == {"mayor", "dot", "da"}             # the board's news feed is not the home page's
    assert [s["id"] for s in meet] == ["cb-ev"]


def test_one_release_posted_twice_is_the_mayors_row_also_posted_by_the_agency(monkeypatch):
    monkeypatch.setattr(cn, "MAYOR_ORG", 1)
    p = _city([_row(1, "dot", "https://dot/a", "Mayor Announces Bike Lanes", "2026-12-04"),
               _row(2, "mayor", "https://mayor/a", "Mayor announces bike lanes!", "2026-12-04"),
               _row(3, "da", "https://da/x", "Tomorrow's release", "2026-12-07")])     # dated ahead: not news yet
    assert [(i["url"], i["also"], i["group"]) for i in p["items"]] == [("https://mayor/a", ["DOT"], "mayor")]
    assert p["items"][0]["publisher"] == "Office of the Mayor" and p["items"][0]["org_name"] == "Mayor's Office"
    assert {g["key"]: g["count"] for g in p["groups"]} == {"mayor": 1, "agencies": 0, "council": 0, "das": 0, "elected": 0}


def test_all_takes_at_most_two_from_one_newsroom_and_each_group_its_newest(monkeypatch):
    monkeypatch.setattr(cn, "MAYOR_ORG", 1)
    rows = [_row(i, "da", f"https://da/{i}", f"DA release {i}", f"2026-12-{6 - i % 3:02d}") for i in range(12)]
    rows += [_row(100, "dot", "https://dot/1", "Street news", "2026-11-28")]
    p = _city(rows, {"cb-ev": 4})
    alls = [i for i in p["items"] if i["all"]]
    assert [i["source"] for i in alls].count("da") == cn.CITY_PER_SOURCE and len(alls) == 3
    assert sum(i["group"] == "das" for i in p["items"]) == cn.CITY_SHOW               # the chip's newest few, no more
    assert p["meetings"] == {"days": cn.CITY_MEETING_DAYS, "count": 4, "boards": 1}
    assert p["week"]["of"] == 3 and p["week"]["newsrooms"] == 1                        # DOT's is older than the week


def test_the_home_section_reads_one_endpoint_fails_soft_and_computes_nothing():
    src = _read("api", "routers", "org_news.py")
    assert 'prefix="/oce/city-news"' in src and "city_news_router" in _read("api", "main.py")
    assert "ORGS_SQL = cn.ORGS_SQL" in src                              # one org read, shared with the MCP
    assert "orgname.sql()" in _read("api", "modules", "citynews.py")    # the publisher is the org's shown name
    ctrl = _read("app", "app", "Http", "Controllers", "Organizations.php")
    assert "'home:city-news' => '/oce/city-news'" in ctrl and "!isset($d['error'])" in ctrl
    assert "OrgNews::cityNews($api['home:city-news'] ?? null)" in ctrl
    assert "strtotime('-2 days')" in _read("app", "app", "Custom", "OrgNews.php")      # a kept payload goes stale
    assert "@include('partials.home.city-news')" in _read("app", "resources", "views", "root.blade.php")
    v = _read("app", "resources", "views", "partials", "home", "city-news.blade.php")
    assert "@if ($cityNews && $cityNews['items'])" in v
    assert "provenance-mark" not in v and "DatabookAPI" not in v and "preg_" not in v and "usort" not in v


def test_a_community_district_shows_its_boards_calendar_only():
    cls = _read("app", "app", "Custom", "OrgNews.php")
    assert "/get/orgs/bycd/" in cls and "is_array($rows) ? 86400 : 60" in cls
    v = _read("app", "resources", "views", "partials", "org-news", "district.blade.php")
    assert "$type === 'cd' ? \\App\\Custom\\OrgNews::boardOf($id) : null" in v
    assert "=== 'meeting'" in v and "@if ($dnCalendar)" in v
    assert "provenance-mark" not in v and "DatabookAPI" not in v
    for view in ("distsection.blade.php", "distprojectsection.blade.php"):
        d = _read("app", "resources", "views", view)
        assert "@include('partials.org-news.district', ['type' => $type, 'id' => $id])\n@include('sub.distheader'" in d


# ── The News page (/news: it replaced the Notices dashboard, owner 2026-12-07) ─────────────────────────────────────

def test_the_news_page_lists_every_release_and_every_board_meeting_ahead(monkeypatch):
    monkeypatch.setattr(cn, "MAYOR_ORG", 1)
    news, meet = cn.city_sources(CITY, ORGS)
    rows = [_row(i, "da", f"https://da/{i}", f"DA release {i}", "2026-12-0%d" % (1 + i % 5)) for i in range(12)]
    rows += [_row(50, "dot", "https://dot/a", "Mayor Announces Bike Lanes", "2026-12-04"),
             _row(51, "mayor", "https://mayor/a", "Mayor announces bike lanes", "2026-12-04")]
    mrows = [_row(60, "cb-ev", "https://cb/b", "Land Use, December 9, 2026, 6:30 pm", "2026-12-09"),
             _row(61, "cb-ev", "https://cb/a", "Full Board (CANCELLED), December 8, 2026, 7:00 pm", "2026-12-08"),
             _row(62, "cb-ev", "https://cb/a", "Full Board (CANCELLED), December 8, 2026, 7:00 pm", "2026-12-08")]
    p = cn.news_page_payload(news, ORGS, rows, meet, mrows, TODAY)
    assert len(p["items"]) == 13                                      # every release, not the home page's few
    assert [i["also"] for i in p["items"] if i["url"] == "https://mayor/a"] == [["DOT"]]
    assert {g["key"]: g["count"] for g in p["groups"]}["das"] == 12
    assert [(m["date"], m["title"], m["time"], m["cancelled"], m["board"]) for m in p["meetings"]] == [
        ("2026-12-08", "Full Board", "7:00 pm", True, "Board 9"),
        ("2026-12-09", "Land Use", "6:30 pm", False, "Board 9")]


def test_the_news_page_replaced_notices_and_carries_what_it_showed():
    src = _read("api", "routers", "org_news.py")
    assert '@city_router.get("/all"' in src
    routes = _read("app", "routes", "web.php")
    assert "Route::get('/news', [\\App\\Http\\Controllers\\News::class, 'front'])->name('news');" in routes
    assert "Route::get('/notices', fn () => redirect(route('news'), 301))->name('notices');" in routes
    assert not os.path.exists(os.path.join(APP, "resources", "views", "notices.blade.php"))
    nav = _read("app", "app", "Custom", "SiteNav.php")
    assert "['notices',       'News',          route('news')," in nav
    v = _read("app", "resources", "views", "news.blade.php")
    for part in ("route('noticesRSSNews')", "route('noticesIcalEvents')", 'id="noticesChart"', "RequestDetail/{{ $n['RequestID'] }}",
                 "RequestDetail/{{ $e['RequestID'] }}", "route('noticesSection', ['section' => $sect])", "@if ($cityNews === null)"):
        assert part in v, part
    assert "DatabookAPI" not in v and "usort" not in v
    # Newsroom items are the City's own words: no mark. The one mark is "In the data"'s, a count Databook made.
    assert v.count("<x-db.provenance-mark") == 1 and '<x-db.provenance-mark tier="derived"' in v


def test_no_payload_carries_a_script_link(monkeypatch):
    # Review of #1647 (2026-12-07): every payload that reads feed_item rows keeps http(s) links only (citynews.safe_url).
    monkeypatch.setattr(cn, "MAYOR_ORG", 1)
    bad = ["javascript:alert(1)", "data:text/html,x", "vbscript:x"]
    news, meet = cn.city_sources(CITY, ORGS)
    rows = [_row(i, "da", h, f"DA release {i}", "2026-12-03") for i, h in enumerate(bad)] + [_row(9, "da", "https://da/9", "Kept", "2026-12-03")]
    mrows = [_row(20 + i, "cb-ev", h, "Land Use, December 9, 2026, 6:30 pm", "2026-12-09") for i, h in enumerate(bad)]
    p = cn.news_page_payload(news, ORGS, rows, meet, mrows, TODAY)
    assert [i["url"] for i in p["items"]] == ["https://da/9"] and p["meetings"] == []
    assert [i["url"] for i in cn.city_merge(news, ORGS, rows, TODAY)] == ["https://da/9"]
    org = cn.org_payload(9, BOARD, {}, [_row(30 + i, "cb-ev", h, "Full Board, December 9, 2026, 7:00 pm", "2026-12-09")
                                       for i, h in enumerate(bad)], TODAY)
    assert org["ahead"] == [] and org["items"] == []


def _router():
    """The router itself, its newscalendar real (conftest mocks the modules package)."""
    import sys
    sys.path.insert(0, API)
    r = _load("_org_news_router", "routers", "org_news.py")
    r.nc = _load("_newscalendar_on", "modules", "newscalendar.py")
    return r


class _CalConn:
    """A connection whose Council or City Record read fails, as asked."""
    def __init__(self, fail):
        self.fail = fail

    async def fetch(self, sql, *args):
        import asyncpg
        if ("council" in self.fail and sql is self.nc.COUNCIL_SQL) or ("crol" in self.fail and sql is self.nc.CROL_SQL):
            raise asyncpg.PostgresError("boom")
        return []


def test_each_calendar_part_degrades_on_its_own():
    """Review of #1649: a failed Council or City Record read is None for that part (an ERROR), never a 503 for the
    whole News page; /all lists it under calendar.unavailable so each page says that part is missing."""
    import asyncio
    r = _router()
    for fail, want in (((), (list, list)), (("council",), (type(None), list)), (("crol",), (list, type(None))),
                       (("council", "crol"), (type(None), type(None)))):
        conn = _CalConn(fail)
        conn.nc = r.nc
        council, crol = asyncio.run(r._calendar_rows_or_none(conn))
        assert (type(council), type(crol)) == want, fail
    src = _read("api", "routers", "org_news.py")
    assert 'page["calendar"]["unavailable"]' in src and "council or []" in src and "crol or []" in src


def test_today_is_new_yorks_date_and_retired_orgs_publish_nothing():
    """Review of #1649: after 7 pm Eastern the box's UTC date is tomorrow; a retired org is not a publisher."""
    src = _read("api", "routers", "org_news.py")
    assert "dt.date.today()" not in src
    assert "dt.datetime.now(nc.NY).date()" in src
    assert "retired_at IS NULL" in _router().ORGS_SQL
