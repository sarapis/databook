"""Agency newsrooms as something to follow on an organization (docs/PROJECT-NEWS-PLAN.md §6; modules/citynews).

Pinned, each a class of mistake:
  - the org follow offers "Its news, notices and meetings" (option org_news, on), in both copies of the kinds file;
  - each newsroom item becomes ONE org_news event for the organization whose newsroom published it, deduped on the
    link (one release in two of an agency's sources is one event), never for a source with no organization;
  - an org follow hears it under that option, and can turn it off; the /my Feed draws it as City news;
  - a project page never shows one release twice (a newsroom link and an org subject both hearing it);
  - a source is read when DUE (its every_hours, default 12), so nyc.gov sees a handful of requests an hour however
    many agencies are listed; the detector reads nothing before the newsroom job's first run;
  - every generated agency source names a real reader, an organization and a recent item when it was checked.
"""
import asyncio
import datetime as dt
import importlib.util
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = os.path.join(ROOT, "api")


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, *path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


fl = _load("_follows_an", "modules", "follows.py")
pf = _load("_projectfeed_an", "modules", "projectfeed.py")
pf.fl = fl
cn = _load("_citynews_an", "modules", "citynews.py")
cn.fl = fl
cn.datetext = _load("_datetext_an", "modules", "datetext.py")
SOURCES = cn.load_sources()
NOW = dt.datetime(2026, 12, 6, 9, 0, tzinfo=dt.timezone.utc)


def _row(i, source, url, title="A release"):
    return {"id": i, "source": source, "url": url, "title": title, "summary": "Its own words.",
            "published_on": "2026-12-05", "first_seen": NOW}


def test_the_org_follow_offers_its_press_releases_in_both_copies():
    for p in (os.path.join(API, "seed", "follow_kinds.json"), os.path.join(ROOT, "app", "resources", "data", "follow_kinds.json")):
        org = [k for k in json.load(open(p))["kinds"] if k["kind"] == "org"][0]
        opt = [o for o in org["options"] if o["key"] == "org_news"]
        assert opt and opt[0]["on"] is True and opt[0]["tab"] == "News", p
    assert ("org_news", "Its news, notices and meetings, as it posts them") in fl.OPTIONS["org"]


def test_each_item_is_one_event_for_the_organization_that_published_it():
    rows = [_row(1, "dcas", "https://www.nyc.gov/site/dcas/news/1"),
            _row(2, "dcas-exams", "https://www.nyc.gov/site/dcas/news/1"),      # the same release, DCAS's Exams category
            _row(3, "eepc", "https://www.nyc.gov/assets/eepc/x.pdf"),
            _row(4, "nowhere", "https://x/4")]                                  # a source with no organization
    evs = cn.org_events(rows, SOURCES)
    assert [(e["scope"], e["facts"]["feed_item"]) for e in evs] == [(["org:170010856"], 1), (["org:170010133"], 3)]
    assert evs[0]["event"] == "org_news" and evs[0]["source_url"] == "https://www.nyc.gov/site/dcas/news/1"
    assert evs[0]["dedupe"].startswith("org_news|170010856|") and evs[0]["facts"]["summary"] == "Its own words."
    assert cn.org_events(rows, SOURCES)[0]["dedupe"] == evs[0]["dedupe"], "a re-run writes nothing twice"


def test_a_stored_row_with_a_script_link_never_becomes_an_org_event():
    # Review of #1647 (2026-12-07): an event's source_url is an href in /my and in the digest email.
    rows = [_row(i, "eepc", h) for i, h in enumerate(["javascript:alert(1)", "data:text/html,x", "vbscript:x"])]
    assert cn.org_events(rows + [_row(9, "eepc", "https://x/9")], SOURCES)[0]["facts"]["feed_item"] == 9
    assert len(cn.org_events(rows, SOURCES)) == 0


def test_an_org_follow_hears_it_under_its_option_and_the_feed_draws_it_as_city_news():
    (e,) = cn.org_events([_row(3, "eepc", "https://x/3")], SOURCES)
    ev = {**e, "facts": e["facts"]}
    assert fl.wants({"kind": "org", "target": "170010133", "options": {}}, ev)
    assert not fl.wants({"kind": "org", "target": "170010133", "options": {"org_news": False}}, ev)
    assert fl.event_provenance(ev) == "city"
    php = open(os.path.join(ROOT, "app", "app", "Custom", "Feed.php")).read()
    assert "'news' => ['City news', ['city_news', 'org_news']]" in php


def test_a_project_page_never_shows_one_release_twice():
    a = {"id": "news-1", "event": "city_news", "source_url": "https://x/1", "created_at": "2026-12-06T09:00:00+00:00",
         "occurred_on": "2026-12-05"}
    b = {"id": 77, "event": "org_news", "source_url": "https://x/1", "created_at": "2026-12-06T08:00:00+00:00",
         "occurred_on": "2026-12-05"}
    c = {"id": 78, "event": "exam_window", "source_url": "https://x/1", "created_at": "2026-12-06T07:00:00+00:00",
         "occurred_on": None}
    assert [u["id"] for u in pf.merge([a], [b, c])] == ["news-1", 78], "an exam with the same City link is not a release"


def test_a_source_is_read_only_when_due():
    s = {"core": {"every_hours": 3}, "agency": {}, "new": {}}
    checked = {"core": NOW - dt.timedelta(hours=2, minutes=50), "agency": NOW - dt.timedelta(hours=11)}
    assert set(cn.due(s, checked, NOW)) == {"core", "new"}, "a quarter hour of slack; 11 h is not 12"
    checked = {"core": NOW - dt.timedelta(hours=4), "agency": NOW - dt.timedelta(hours=12)}
    assert set(cn.due(s, checked, NOW)) == {"core", "agency", "new"}


def test_the_detector_writes_org_news_and_reads_nothing_before_the_first_newsroom_run():
    d = _load("_bfe_an", "build_follow_events.py")
    d.fl, d.pf, d.cn = fl, pf, cn
    inserted = []

    class Conn:
        def __init__(self, exists):
            self.exists = exists

        async def fetchval(self, sql, *args):
            if sql == cn.EXISTS_SQL:
                return self.exists
            assert sql == fl.INSERT_EVENT_SQL, sql
            inserted.append(args)
            return len(inserted)

        async def fetch(self, sql, *args):
            assert sql == cn.FRESH_SQL and args == (cn.DIGEST_DAYS,)
            return [_row(1, "dcas", "https://x/1"), _row(2, "dcas-exams", "https://x/1")]

    assert asyncio.run(d.org_news(Conn(False))) == {"org_news_events": 0}
    out = asyncio.run(d.org_news(Conn(True)))
    assert out == {"org_news_read": 2, "org_news_events": 1}
    assert d.DETECTORS.index("org_news") < d.DETECTORS.index("project_feed")


def test_a_sources_first_fetch_is_its_baseline_so_existing_followers_get_no_burst():
    # Review of #1648 (2026-12-07): org_news is on by default, and the first run of 88 new sources would have mailed
    # every existing org follower up to DIGEST_DAYS of releases. The detector reads only items seen after the
    # source's first fetch (its earliest first_seen).
    sql = cn.FRESH_SQL
    assert "min(first_seen) AS first_fetch FROM feed_item GROUP BY source" in sql
    assert f"i.first_seen > f.first_fetch + interval '{cn.FIRST_FETCH_GRACE}'" in sql
    assert "first_seen > now() - make_interval(days => $1)" in sql and "published_on > current_date - $1::int" in sql


def test_the_fetcher_skips_what_is_not_due():
    b = _load("_bcn_an", "build_city_news.py")
    b.cn = cn
    asked = []

    class DB:
        async def fetchval(self, sql, *a):
            return True

        async def fetch(self, sql, *a):
            assert sql == cn.CHECKED_SQL
            return [{"id": sid, "checked_at": dt.datetime.now(dt.timezone.utc)} for sid in SOURCES]

    class Client:
        async def get(self, url, **kw):
            asked.append(url)

    res = asyncio.run(b.build(DB(), apply=False, client=Client()))
    assert res["note"] == "no source is due" and asked == []


def test_every_seeded_source_names_a_reader_an_organization_and_when_it_was_checked():
    for sid, s in SOURCES.items():
        assert s["reader"] in cn.READERS and str(s.get("org_id") or "").isdigit(), sid
        if s.get("generated"):
            assert s.get("checked") and s.get("newest"), f"{sid}: a generated source records what the probe saw"


# ── community boards: the City-hosted board sites post meetings to a WordPress events calendar ───────────────

_EVENTS = {"events": [
    {"title": "Full Board", "start_date": "2026-12-08 19:00:00", "url": "https://cbbronx.cityofnewyork.us/cb8/event/full-board/2026-12-08/",
     "description": "<p>Amended Agenda &amp; Packet</p>"},
    {"title": "Aging", "start_date": "2026-12-14 16:00:00", "url": "https://cbbronx.cityofnewyork.us/cb8/event/aging/2026-12-14/",
     "description": ""},
    {"title": "Aging", "start_date": "2026-12-14 16:00:00", "url": "https://cbbronx.cityofnewyork.us/cb8/event/aging/2026-12-14/",
     "description": ""},
    {"title": "Public Hearing on the Capital Budget", "start_date": "2026-12-17 00:00:00",
     "url": "https://cbbronx.cityofnewyork.us/cb8/event/budget/2026-12-17/", "description": None},
    {"title": "No date", "start_date": "", "url": "https://cbbronx.cityofnewyork.us/cb8/event/x/"},
]}


def test_a_board_events_calendar_gives_one_item_per_meeting_in_the_next_month_dated_by_the_meeting(monkeypatch):
    """A recurring meeting lists each date once (its link carries the date); the title is the board's words and when;
    an all-day event shows no time; an undated event is skipped; only the next month's events, none past."""
    monkeypatch.setattr(cn, "_today", lambda: dt.date(2026, 12, 6))
    events = _EVENTS["events"] + [
        {"title": "Monthly Board Meeting", "start_date": "2027-06-21 19:00:00", "url": "https://x.example/cb10/event/june/"},
        {"title": "Last week's meeting", "start_date": "2026-12-01 19:00:00", "url": "https://x.example/cb10/event/past/"}]
    its = cn.read({"reader": "wp-events", "url": "https://cbbronx.cityofnewyork.us/cb8/wp-json/tribe/events/v1/events/"},
                  json.dumps({"events": events}).encode())
    assert [i["title"] for i in its] == [
        "Full Board, December 8, 2026, 7:00 pm",
        "Aging, December 14, 2026, 4:00 pm",
        "Public Hearing on the Capital Budget, December 17, 2026",
    ], "a meeting more than a month ahead, or one already past, is not an item yet"
    assert [i["published_on"] for i in its] == ["2026-12-08", "2026-12-14", "2026-12-17"]
    assert its[0]["summary"] == "Amended Agenda & Packet"


_BOARD_PAGE = b"""<html><body>
<a href="/assets/queenscb2/downloads/pdf/2026/December-3-2026-Community-Board-Meeting-Agenda.pdf">December 2026</a>
<a href="/assets/queenscb2/downloads/pdf/2026/November-5-2026-CB2-Board-Meeting-Minutes.pdf">November 5, 2026 CB2 Board Meeting Minutes</a>
<a href="/assets/queenscb2/downloads/pdf/2026/Open-Street-Survey.pdf">Click here for additional information</a>
<a href="/assets/queenscb2/downloads/pdf/2026/Committee_Agenda_October_2026.pdf">Click here</a>
<a href="/assets/queenscb2/downloads/pdf/Know-Your-Community-Board.pdf">Know Your Community Board</a>
<a href="/media/files/coned/documents/gas-safety-December-1-2026.pdf">Gas safety, December 1, 2026</a>
<a href="/site/queenscb2/meetings/notices.page">Notices, December 2026</a>
<a href="/assets/queenscb2/downloads/pdf/2026/December-2026.pdf">December 2026</a>
<a href="/assets/queenscb2/downloads/pdf/2027/Spring-Fair-May-30-2027.pdf">Spring Fair, May 30, 2027</a>
<a href="/assets/queenscb2/downloads/pdf/2026/Budget-Committee-Meeting-10-28-26.pdf">October 2028</a>
</body></html>"""


def test_a_board_page_gives_its_own_dated_documents_and_nothing_else(monkeypatch):
    """Only the site's own files (never another agency's or a company's), only dated ones (an archive's undated
    pages never read as news), dated by the link or the file name (an exact day anywhere beats a month), titled by the
    file when the link is a bare date or "click here", and by the page when even the file says only a date; a month
    alone dates the document to its first day; a document dated more than a month ahead waits."""
    monkeypatch.setattr(cn, "_today", lambda: dt.date(2026, 12, 6))
    its = cn.read({"reader": "page-documents", "url": "https://www.nyc.gov/site/queenscb2/meetings/meeting-agendas-minutes.page"},
                  _BOARD_PAGE)
    assert [(i["published_on"], i["title"]) for i in its] == [
        ("2026-12-03", "December 3 2026 Community Board Meeting Agenda"),
        ("2026-11-05", "November 5, 2026 CB2 Board Meeting Minutes"),
        ("2026-10-01", "Committee Agenda October 2026"),
        ("2026-12-01", "Meeting agendas minutes, December 2026"),
        ("2026-10-28", "Budget Committee Meeting 10 28 26"),
    ], "a flyer for May waits; an exact day in the file name beats a month in the link"
    assert all(i["url"].startswith("https://www.nyc.gov/assets/queenscb2/") for i in its)


def test_a_document_link_must_be_the_sites_own_http_file(monkeypatch):
    # Review of #1648 (2026-12-07): a page's `javascript:alert(1)//November-5-2026.pdf` matched the document pattern
    # and its date; 15 sources are third-party WordPress sites. Only an http(s) file on the site's own host survives.
    monkeypatch.setattr(cn, "_today", lambda: dt.date(2026, 12, 6))
    page = (b'<a href="javascript:alert(1)//November-5-2026.pdf">Minutes</a>'
            b'<a href="data:text/html,x//November-5-2026.pdf">Minutes</a>'
            b'<a href="https://evil.example/assets/queenscb2/November-5-2026.pdf">Minutes</a>'
            b'<a href="https://evil.example/wp/November-5-2026.pdf">Minutes</a>'
            b'<a href="/wp-content/uploads/November-5-2026-Minutes.pdf">Minutes</a>')
    nyc = cn.read({"reader": "page-documents", "url": "https://www.nyc.gov/site/queenscb2/meetings/m.page"}, page)
    assert nyc == [], "on nyc.gov only the site's /assets/<site>/ files; never another host, never a script"
    wp = cn.read({"reader": "page-documents", "url": "https://www.examplecb.org/meetings/"}, page)
    assert [i["url"] for i in wp] == ["https://www.examplecb.org/wp-content/uploads/November-5-2026-Minutes.pdf"]


_PRESS_PAGES = {
    # DOT: a date heading over the releases of that day; the page's social links are never entries
    "https://www.nyc.gov/html/dot/html/about/pr_main.shtml": b"""<html><nav><a href="/news">News</a> January 5, 2026</nav>
<main><h1 class="header-title">Press Releases</h1><p>Follow us on <a href="https://x.com/nyc_dot">X</a>.</p>
<h2>December 4, 2026</h2><h3><a href="https://www.nyc.gov/mayors-office/news/2026/12/bike-lanes">Protected Bike Lanes on Court Street</a></h3><p></p>
<h3><a href="/html/dot/html/pr2026/signs.shtml">Welcome to Staten Island Street Signs</a></h3>
<h2>December 2, 2026</h2><h3><a href="/html/dot/html/pr2026/buses.shtml">Faster Buses on 116th Street</a></h3>
<p>Older releases are in the archive.</p><p><a href="/html/dot/html/about/archive.shtml">Archive</a></p></main>
<footer><a href="/html/dot/html/about/old.shtml">Old</a> December 1, 2026</footer></html>""",
    # Aging: the link, then its date after a line break, as an ordinal
    "https://www.nyc.gov/site/dfta/news-reports/press-releases.page": b"""<main>
<p><a href="/site/dfta/news-reports/press-releases/produce.page">NYC Aging Doubles Free Produce</a><br />November 18th, 2026</p>
<p><a href="https://www.facebook.com/sharer?u=fair">Share</a> <a href="/site/dfta/news-reports/press-releases/fair.page">Healthy Aging Fair</a><br />September 16, 2026</p></main>""",
    # Finance: the link's words are only its date; the title is the words beside it
    "https://www.nyc.gov/site/finance/about/news-and-press.page": b"""<main>
<p><a href="/assets/finance/downloads/pdf/rent-freeze.pdf">November 25th, 2026</a><br>Rent Freeze Threshold Increases to $75,000.</p>
<p><a href="/site/finance/about/press/week.page">Read more</a> <strong>DOF Marks Customer Service Week</strong> October 7, 2026</p>
<p><a href="/site/finance/about/press/gala.page">Spring Gala, May 4, 2027</a></p></main>""",
    # Schools: no date in the words, the link's address carries it
    "https://www.schools.nyc.gov/about-us/news/announcements": b"""<main><ul>
<li><h2 class="title"><a href="/about-us/news/announcements/contentdetails/2026/11/18/technology-coalition">Technology in Schools Coalition</a></h2><p class="description">The Chancellor today...</p></li>
<li><h2 class="title"><a href="/about-us/calendar">School Year Calendar</a></h2></li></ul></main>""",
    # what is not a headline: a link on a word inside prose, a pager, "Read the article" (its bold words are the title),
    # a clock before the words, and a file's name
    "https://www.example.nyc/news": b"""<main>
<p>On August 21, 2026 the Borough President came to <a href="/news/gym">unveil a new hardwood gym floor</a> at the school.</p>
<p>December 3, 2026 <a href="/news/latest">Latest</a></p>
<p><a href="/news?page=3">1 3 ... 101 10</a> December 4th, 2026</p>
<p><strong>Commission Expands Poll Site Interpreters</strong> October 24, 2026 <a href="https://news.example/si">Read the article from SI News</a></p>
<p>December 4, 2026 <a href="/news/pass">12:30 pm MTA and NYPD Unveil PASS Campaign</a></p>
<p><a href="/files/CWC_ANNUAL_MEETING_ANNOUNCEMENT.pdf">CWC_ANNUAL MEETING ANNOUNCEMENT_ .pdf</a> June 15, 2026</p></main>""",
}


def test_a_press_page_takes_only_headlines():
    its = cn.read({"reader": "dated-list", "url": "https://www.example.nyc/news"}, _PRESS_PAGES["https://www.example.nyc/news"])
    assert [(i["published_on"], i["title"]) for i in its] == [
        ("2026-10-24", "Commission Expands Poll Site Interpreters"),
        ("2026-12-04", "MTA and NYPD Unveil PASS Campaign"),
        ("2026-06-15", "CWC ANNUAL MEETING ANNOUNCEMENT"),
    ], "a link inside prose, a one-word link and a pager are not releases"


def test_a_press_page_gives_one_item_per_dated_release(monkeypatch):
    """A date heading dates the releases under it until plain words end the list (DOT); a date after the link (Aging),
    a link that says only its date or "Read more" titled by the words beside it (Finance), and a date carried in the
    link's address (Schools). Navigation and footer, social links, undated links and a release dated more than a month
    ahead are never items."""
    monkeypatch.setattr(cn, "_today", lambda: dt.date(2026, 12, 6))
    got = {u: [(i["published_on"], i["title"]) for i in cn.read({"reader": "dated-list", "url": u}, b)]
           for u, b in _PRESS_PAGES.items() if "example" not in u}
    assert got["https://www.nyc.gov/html/dot/html/about/pr_main.shtml"] == [
        ("2026-12-04", "Protected Bike Lanes on Court Street"),
        ("2026-12-04", "Welcome to Staten Island Street Signs"),
        ("2026-12-02", "Faster Buses on 116th Street"),
    ], "the archive link after the plain words, the nav and the footer are not releases"
    assert got["https://www.nyc.gov/site/dfta/news-reports/press-releases.page"] == [
        ("2026-11-18", "NYC Aging Doubles Free Produce"), ("2026-09-16", "Healthy Aging Fair")]
    assert got["https://www.nyc.gov/site/finance/about/news-and-press.page"] == [
        ("2026-11-25", "Rent Freeze Threshold Increases to $75,000"),
        ("2026-10-07", "DOF Marks Customer Service Week"),
    ], "May's gala waits until its date is within a month"
    assert got["https://www.schools.nyc.gov/about-us/news/announcements"] == [
        ("2026-11-18", "Technology in Schools Coalition")]


def test_a_json_list_newsroom_resolves_its_links_where_the_pages_live():
    """City Planning's newsroom fills its list from a JSON file: a relative link resolves under the source's
    `links_under` (its pages, not the file's folder), an absolute one stays; a date with or without its comma, or with
    no space after it, reads; a misspelt month, or an entry missing its title or link, is left out, never guessed."""
    src = next(s for s in SOURCES.values() if s["reader"] == "json-list")
    assert src["links_under"] == "https://www.nyc.gov/content/planning/pages/"
    body = json.dumps([
        {"title": "City Planning Hosts Sessions", "date": "October 29 2026", "link": "about-us/newsroom/pr-20261029"},
        {"title": "Mayor Nominates Five", "date": "October 22, 2026",
         "link": "https://www.nyc.gov/mayors-office/news/2026/10/five"},
        {"title": "Plan Released", "date": "March 10,2025", "link": "about-us/newsroom/pr-20250310"},
        {"title": "A Misspelt Month", "date": "Novmeber 15, 2024", "link": "about-us/newsroom/pr-20241115"},
        {"title": "", "date": "May 1, 2024", "link": "about-us/newsroom/pr-20240501"},
        {"title": "No Link", "date": "May 2, 2024"},
    ]).encode()
    assert [(i["published_on"], i["title"], i["url"]) for i in cn.read(src, body)] == [
        ("2026-10-29", "City Planning Hosts Sessions",
         "https://www.nyc.gov/content/planning/pages/about-us/newsroom/pr-20261029"),
        ("2026-10-22", "Mayor Nominates Five", "https://www.nyc.gov/mayors-office/news/2026/10/five"),
        ("2025-03-10", "Plan Released", "https://www.nyc.gov/content/planning/pages/about-us/newsroom/pr-20250310"),
    ]
