"""City newsrooms in a project's news feed (docs/PROJECT-NEWS-PLAN.md, Stage 2; modules/citynews, build_city_news.py).

Pinned, each a class of mistake:
  - each reader reads its newsroom's own format, and an error page (200 with no data) is a failure, never "no news";
  - text is the publisher's own: tags and entities out, a summary cut at a word, never rewritten;
  - a link names a source Databook reads; a bad link is named to managers, never guessed at; "off" pauses it;
  - an ASSIGNED source publishes every item; a BROAD one only on a whole-word match of the link's words or the
    project's subject entities (org labels, Council topic words), in the headline or summary;
  - one release read from two sources is one item;
  - ONE item shape: a newsroom item is fl.feed_item key for key (plus summary and publisher), provenance `city`;
  - the digest writes one `city_news` event per item per PUBLIC project, deduped, and the tagging pass never
    untags it; the news page reads newsroom items from feed_item, not those events (no double);
  - a back catalogue read on a source's first run is not news (recent by first_seen AND published_on);
  - the fetcher: one page per source, every response archived, ONE provenance record, a failing source is marked
    and the others go on, a run where every source fails exits non-zero, and a dry run writes nothing;
  - every seeded source has a reader, a home and an org; Civil Service Reform's links all check.
"""
import asyncio
import datetime as dt
import importlib.util
import html
import json
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = os.path.join(ROOT, "api")


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, *path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


fl = _load("_follows_cn", "modules", "follows.py")
pf = _load("_projectfeed_cn", "modules", "projectfeed.py")
pf.fl = fl
cn = _load("_citynews_cn", "modules", "citynews.py")
cn.fl = fl
SOURCES = cn.load_sources()
NOW = dt.datetime(2026, 12, 6, 9, 0, tzinfo=dt.timezone.utc)

ARTICLES = json.dumps({"pageSize": 10, "totalResults": 2, "results": [
    {"link": "/mayors-office/news/2026/12/a.html", "title": "Mayor Announces Free Civil Service Exams",
     "articleDate": "December 04, 2026", "articleDesc": None},
    {"link": "/mayors-office/news/2026/12/b.html", "title": "Mayor Opens a Bike Lane", "articleDate": "December 03, 2026"},
]}).encode()
AGENCY = ('<?xml version="1.0" encoding="UTF-8"?><root>\n<!--ls:begin[c]-->{"results":{"assets":[{"metadata":{'
          '"TeamSite/Metadata/Title":"DCAS Opens Exam Center","TeamSite/Metadata/Description":"\\n\\nThe center '
          'serves &lt;b&gt;test takers&lt;/b&gt;.\\n&lt;img src=\\"/x.jpg\\" alt=\\"cut","TeamSite/Metadata/Date":"12/04/2026",'
          '"TeamSite/Metadata/URL":"/site/dcas/news/037-26/dcas-opens"}}]}}<!--ls:end[c]--></root>').encode()
ERROR_PAGE = (b'<?xml version="1.0" encoding="UTF-8"?><root>\n<!--ls:begin[c]--><xmp id=\'exceptionStackTrace\'>'
              b'There was an error</xmp><!--ls:end[c]--></root>')
RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Press</title>
<item><title>Council Passes Civil Service Bill</title><link>https://council.nyc.gov/press/2026/12/04/1/</link>
<pubDate>Fri, 04 Dec 2026 22:50:43 +0000</pubDate><description><![CDATA[<p><strong>NEW YORK</strong> &#8211; Today the Council&#8230;</p>]]></description></item>
</channel></rss>"""
EEPC = b"""<section class="news-list"><article class="news-card">
<div class="news-meta"><span class="news-category">Articles</span> <span class="news-date">November 9, 2026</span></div>
<a href="https://www.nydailynews.com/2026/11/07/x/" target="_blank"><h2>Opinion: NYC can&rsquo;t afford it</h2></a>
<p>New York City is hiring.</p>
<a href="https://www.nyc.gov/assets/eepc/downloads/pdf/NYC can't &amp; won't.pdf" class="read-more" target="_blank"> View the Article </a></article>"""


# ── readers ─────────────────────────────────────────────────────────────────────────────────────────────

def test_each_reader_reads_its_newsrooms_own_format():
    mayor = cn.read(SOURCES["mayor"], ARTICLES)
    assert [(i["url"], i["published_on"]) for i in mayor] == [
        ("https://www.nyc.gov/mayors-office/news/2026/12/a.html", "2026-12-04"),
        ("https://www.nyc.gov/mayors-office/news/2026/12/b.html", "2026-12-03")]
    assert mayor[0]["summary"] is None, "the Mayor's newsroom gives no summary, and none is made up"
    (dcas,) = cn.read(SOURCES["dcas"], AGENCY)
    assert dcas == {"url": "https://www.nyc.gov/site/dcas/news/037-26/dcas-opens", "title": "DCAS Opens Exam Center",
                    "published_on": "2026-12-04", "summary": "The center serves test takers ."}
    (council,) = cn.read(SOURCES["council"], RSS)
    assert council["published_on"] == "2026-12-04" and council["summary"] == "NEW YORK – Today the Council…"
    (eepc,) = cn.read(SOURCES["eepc"], EEPC)
    assert eepc["title"] == "Opinion: NYC can’t afford it" and eepc["published_on"] == "2026-11-09"
    assert eepc["url"] == "https://www.nyc.gov/assets/eepc/downloads/pdf/NYC%20can't%20&%20won't.pdf", \
        "the City's own copy, quoted, never the outside paper's link"


def test_an_error_page_is_a_failure_never_no_news():
    with pytest.raises(ValueError):
        cn.read(SOURCES["dcas"], ERROR_PAGE)


def test_a_summary_is_the_publishers_cut_at_a_word():
    long = "word " * 200
    s = cn.summary(long)
    assert s.endswith("…") and len(s) <= cn.SUMMARY_CHARS + 1 and "wor…" not in s
    assert cn.summary("  <p>&amp;amp; ok</p> ") == "& ok"
    assert cn.summary("") is None


# ── a project's links ───────────────────────────────────────────────────────────────────────────────────

SUBJECTS = [{"kind": "org", "target": "170010134", "label": "Civil Service Commission", "params": {}, "options": {}},
            {"kind": "council_topic", "target": "", "label": "x", "params": {"q": "collective bargaining"}, "options": {}}]


def _m(sources, read="public"):
    return {"project": {"name": "CSR", "read": read, "feed": {"sources": sources}}}


def test_a_link_names_a_source_databook_reads_and_a_bad_one_is_named():
    links, problems = cn.links_of(_m([{"source": "dcas-exams"}, {"source": "mayor", "words": ["civil service"]},
                                      {"source": "nypost"}, {"source": "dcas-exams"}, {"words": ["x"]},
                                      {"source": "council", "words": []}, {"source": "law", "status": "off"}]), SOURCES)
    assert links == [{"source": "dcas-exams", "words": [], "assigned": True},
                     {"source": "mayor", "words": ["civil service"], "assigned": False}]
    assert len(problems) == 4 and any("nypost" in p for p in problems), "a paused link is not a problem; the rest are"


def _row(i, source, title, summary=None, url=None, days=0, published=None):
    return {"id": i, "source": source, "url": url or f"https://x/{i}", "title": title, "summary": summary,
            "published_on": published or "2026-12-04", "first_seen": NOW - dt.timedelta(days=days)}


def test_assigned_publishes_all_and_broad_only_on_a_whole_word_match_of_words_or_entities():
    links, _ = cn.links_of(_m([{"source": "eepc"}, {"source": "mayor", "words": ["civil service", "DCAS"]}]), SOURCES)
    rows = [_row(1, "eepc", "Anything at all"),
            _row(2, "mayor", "Free Civil  Service exams"),                     # words, case and spacing blind
            _row(3, "mayor", "Bike lanes", "DCAS will maintain them"),         # in the publisher's summary
            _row(4, "mayor", "The Civil Service Commission rules"),            # an org subject's label
            _row(5, "mayor", "A deal on collective bargaining"),               # a Council topic's words
            _row(6, "mayor", "DCASH grants"),                                  # not a whole word
            _row(9, "mayor", "MyDCAS portal"),                                 # nor this
            _row(7, "council", "Civil service"),                               # a source the project does not link
            _row(8, "eepc", "Same release twice", url="https://x/2")]          # one release, two sources
    got = [r["id"] for r, _ in cn.published(links, SUBJECTS, rows)]
    assert got == [1, 2, 3, 4, 5]


def test_a_newsrooms_own_names_never_count_for_its_own_items():
    subs = SUBJECTS + [{"kind": "org", "target": "170010856", "label": "Department of Citywide Administrative Services",
                        "params": {}, "options": {}}]
    links, _ = cn.links_of(_m([{"source": "dcas", "words": ["DCAS", "civil service"]},
                               {"source": "mayor", "words": ["DCAS"]}]), SOURCES)
    rows = [_row(1, "dcas", "DCAS installs solar panels"),
            _row(2, "dcas", "Department of Citywide Administrative Services opens a garage"),
            _row(3, "dcas", "DCAS expands the civil service fellowship"),
            _row(4, "mayor", "Mayor and DCAS open an exam center"),
            _row(5, "mayor", "Department of Citywide Administrative Services hires")]
    assert [r["id"] for r, _ in cn.published(links, subs, rows, SOURCES)] == [3, 4, 5]


def test_a_newsroom_item_is_the_feeds_one_shape_with_city_provenance():
    links, _ = cn.links_of(_m([{"source": "dcas-exams"}]), SOURCES)
    (u,) = cn.items(links, [], [_row(9, "dcas-exams", "DCAS Opens Exam Center", "The center.")], SOURCES)
    e = {"id": 1, "event": "exam_window", "sentence": "x", "record_url": None, "source_url": None, "occurred_on": None,
         "created_at": NOW, "facts": {}}
    assert set(u) == set(fl.feed_item(e, "title", "x")) | {"summary", "publisher", "publisher_home"}
    assert u["provenance"] == "city" and u["event"] == "city_news" and u["source_url"] == "https://x/9"
    assert u["sentence"] == "Department of Citywide Administrative Services: DCAS Opens Exam Center."
    assert u["summary"] == "The center." and u["label"] == u["publisher"]


def test_a_back_catalogue_keeps_its_own_place_in_the_feed():
    old = _row(1, "dcas", "From September", published="2026-09-28")
    fresh = _row(2, "dcas", "Today", published="2026-12-06")
    assert cn.seen_at(old) == dt.datetime(2026, 9, 29, 12, tzinfo=dt.timezone.utc)
    assert cn.seen_at(fresh) == NOW, "a fresh release is placed when Databook first saw it"
    assert cn.seen_at({**fresh, "published_on": None}) == NOW


def test_the_digest_writes_one_event_per_item_and_the_page_does_not_read_them_twice():
    links, _ = cn.links_of(_m([{"source": "eepc"}]), SOURCES)
    (e,) = cn.events("civil-service-reform", links, [], [_row(3, "eepc", "Report released")], SOURCES,
                     NOW - dt.timedelta(days=30))
    assert e["event"] == "city_news" and e["scope"] == ["project:civil-service-reform"]
    assert e["dedupe"] == "city_news|civil-service-reform|3"
    assert "city_news" in pf.OWN_EVENTS, "the tagging pass never untags a newsroom item"
    ev = {"id": 50, "event": "city_news", "scope": ["project:civil-service-reform"], "facts": {}, "sentence": "x",
          "record_url": None, "source_url": "https://x/3", "occurred_on": None, "created_at": NOW}
    assert pf.items("civil-service-reform", "CSR", [], [ev]) == [], "the page reads feed_item, not the digest's copy"
    assert pf.tag_changes("civil-service-reform", [], [ev], {50}) == ([], [])
    assert fl.wants({"kind": "project", "options": {}}, {**ev, "facts": {}}), "a follower hears it under project_data"
    assert not fl.wants({"kind": "project", "options": {"project_data": False}}, {**ev, "facts": {}})


def test_a_projects_first_newsroom_pass_mails_none_of_the_last_week():
    # Review of #1646/#1647 (2026-12-07): the first run would write an event for every release of the last
    # DIGEST_DAYS, and every follower's next digest would carry the week. Only items seen after the baseline count.
    links, _ = cn.links_of(_m([{"source": "eepc"}]), SOURCES)
    week = [_row(i, "eepc", f"Release {i}", days=i) for i in range(1, 7)]
    assert cn.events("civil-service-reform", links, [], week, SOURCES, None) == [], "no baseline: nothing written"
    assert cn.events("civil-service-reform", links, [], week, SOURCES, NOW) == [], "nothing seen before the baseline"
    later = _row(9, "eepc", "Tomorrow's report", days=-1)
    assert [e["facts"]["feed_item"] for e in cn.events("civil-service-reform", links, [], week + [later], SOURCES, NOW)] == [9]


def test_only_public_projects_with_links_are_live_and_a_back_catalogue_is_not_news():
    rows = [{"project": "a", "block": json.dumps({"read": "public", "feed": {"sources": [{"source": "eepc"}]}})},
            {"project": "b", "block": {"read": "members", "feed": {"sources": [{"source": "eepc"}]}}},
            {"project": "c", "block": {"feed": {"subjects": []}}}]
    got = cn.live_sources(rows, SOURCES)
    assert set(got) == {"a", "b"} and got["a"][1] is True and got["b"][1] is False
    assert "first_seen > now()" in cn.RECENT_SQL and "published_on > current_date" in cn.RECENT_SQL


def test_the_detector_writes_newsroom_events_for_public_projects_only():
    d = _load("_bfe_cn", "build_follow_events.py")
    d.fl, d.pf, d.cn = fl, pf, cn
    inserted = []

    state = {"pub": {"baseline": (NOW - dt.timedelta(days=30)).isoformat()}}

    class Conn:
        async def fetchval(self, sql, *args):
            if sql == cn.EXISTS_SQL:
                return True
            if sql == "SELECT now()":
                return NOW
            if sql == fl.INSERT_EVENT_SQL:
                inserted.append(args)
                return len(inserted)
            raise AssertionError(sql)

        async def fetch(self, sql, *args):
            if sql == pf.LIVE_PROJECTS_SQL:
                return [{"project": "pub", "block": {"read": "public", "feed": {"sources": [{"source": "eepc"}]}}},
                        {"project": "priv", "block": {"read": "members", "feed": {"sources": [{"source": "eepc"}]}}}]
            if sql == cn.RECENT_SQL:
                assert args == (["eepc"], cn.DIGEST_DAYS)
                return [_row(1, "eepc", "Report released")]
            if "FROM follow_state" in sql and args[0] == cn.STATE_KIND:
                return [{"target": t, "state": json.dumps(state[t])} for t in args[1] if t in state]
            raise AssertionError(sql)

        async def execute(self, sql, *args):
            assert "INSERT INTO follow_state" in sql
            state[args[1]] = json.loads(args[2])

    out = asyncio.run(d._city_news(Conn(), {}))
    assert out == {"projects_with_news_sources": 1, "city_news_events": 1}
    assert [a[-1] for a in inserted] == ["city_news|pub|1"], "a private project writes nothing to the follow store"
    # A project's first pass: the baseline is stored and nothing is written.
    state.clear()
    inserted.clear()
    out = asyncio.run(d._city_news(Conn(), {}))
    assert out["city_news_events"] == 0 and state["pub"] == {"baseline": NOW.isoformat()}


# ── the fetcher ─────────────────────────────────────────────────────────────────────────────────────────

class _Resp:
    def __init__(self, status, body):
        self.status_code, self.content = status, body


class _Client:
    def __init__(self, answers):
        self.answers, self.asked = answers, []

    async def get(self, url, headers=None, **kw):
        self.asked.append((url, headers["User-Agent"]))
        return self.answers[url]


class _DB:
    def __init__(self):
        self.sql = []

    async def execute(self, sql, *args):
        self.sql.append((sql, args))

    async def fetchval(self, sql, *args):
        self.sql.append((sql, args))
        return True

    def transaction(self):
        db = self

        class T:
            async def __aenter__(self):
                return db

            async def __aexit__(self, *a):
                return False
        return T()


def _fetcher(archived, recorded):
    b = _load("_bcn", "build_city_news.py")
    b.cn = cn

    class Log:
        def __init__(self, *a, archive=True, **k):
            self.archive = archive

        async def add_async(self, request, body, label=""):
            archived.append((request, self.archive))
            return {"response_sha256": "a" * 64}

        async def record(self, conn, table, status="success", rows=None):
            recorded.append((table, status, rows))

    b.pagelog = type("P", (), {"PageLog": Log})
    return b


def test_the_fetcher_archives_every_page_marks_a_failing_source_and_records_once():
    archived, recorded = [], []
    b = _fetcher(archived, recorded)
    client = _Client({SOURCES["mayor"]["url"]: _Resp(200, ARTICLES), SOURCES["dcas"]["url"]: _Resp(200, ERROR_PAGE),
                      SOURCES["council"]["url"]: _Resp(503, b"")})
    db = _DB()
    res = asyncio.run(b.build(db, apply=True, only={"mayor", "dcas", "council"}, client=client))
    assert res["working"] == 1 and res["failing"] == 2 and res["new_items"] == 2 and res["status"] == "ok"
    assert all(ua == cn.UA for _, ua in client.asked) and len(client.asked) == 3, "one page per source, named"
    assert [a for a, arch in archived] == [SOURCES["mayor"]["url"], SOURCES["dcas"]["url"]] and all(a for _, a in archived), \
        "every 200 response is archived, the error page too"
    assert recorded == [("feed_item", "success", 2)], "ONE provenance record per run"
    fails = [args[0] for sql, args in db.sql if sql == cn.SOURCE_FAIL_SQL]
    assert sorted(fails) == ["council", "dcas"]


def test_a_run_where_every_source_fails_fails_and_a_dry_run_writes_nothing():
    archived, recorded = [], []
    b = _fetcher(archived, recorded)
    client = _Client({SOURCES["mayor"]["url"]: _Resp(500, b"")})
    db = _DB()
    assert asyncio.run(b.build(db, apply=True, only={"mayor"}, client=client))["status"] == "fail"
    assert recorded == []
    db2 = _DB()
    res = asyncio.run(b.build(db2, apply=False, only={"mayor"}, client=_Client({SOURCES["mayor"]["url"]: _Resp(200, ARTICLES)})))
    assert res["status"] == "dry-run" and db2.sql == [] and all(not arch for _, arch in archived[-1:])


def test_the_fetcher_runs_in_its_own_container_and_is_polite():
    src = open(os.path.join(API, "build_city_news.py")).read()
    assert "compose run --rm --no-deps" in src and "</dev/null" in src
    assert cn.PAUSE_S >= 2 and "DatabookNYC" in cn.UA and "databook.nyc" in cn.UA


# ── seeds ───────────────────────────────────────────────────────────────────────────────────────────────

def test_every_seeded_source_has_a_reader_a_home_and_an_org():
    for sid, s in SOURCES.items():
        assert s["reader"] in cn.READERS, sid
        assert s["home"].startswith("https://") and s["url"].startswith("https://") and s["org_id"].isdigit(), sid


def test_civil_service_reforms_links_all_check():
    m = json.load(open(os.path.join(API, "seed", "site_edits", "civil-service-reform-news-2026-12-06.json")))
    links, problems = cn.links_of(m, SOURCES)
    assert problems == [] and len(links) == 6
    assert {l["source"] for l in links if l["assigned"]} == {"dcas-exams", "eepc"}
    subs, sp = pf.subjects_of(m)
    assert sp == [] and subs, "the same file still names the subjects (site_edits replaces `feed` whole)"


# ── on Postgres ─────────────────────────────────────────────────────────────────────────────────────────

DSN = os.environ.get("ASK_TEST_PG_DSN")
pg = pytest.mark.skipif(not DSN, reason="ASK_TEST_PG_DSN not set (needs a throwaway Postgres)")
DB = "city_news_test"


@pg
def test_the_store_upserts_keeps_first_seen_and_reads_recent_items_on_postgres():
    import asyncpg

    async def run():
        admin = await asyncpg.connect(DSN)
        try:
            await admin.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
            await admin.execute(f"CREATE DATABASE {DB}")
        finally:
            await admin.close()
        conn = await asyncpg.connect(f"{DSN.rsplit('/', 1)[0]}/{DB}")
        try:
            await conn.execute("CREATE TABLE source_provenance (id int)")   # pagelog is stubbed; the table is not read
            archived, recorded = [], []
            b = _fetcher(archived, recorded)
            today = dt.date.today()
            fresh = json.dumps({"results": [
                {"link": "/a.html", "title": "Civil Service Exams Are Free", "articleDate": today.strftime("%B %d, %Y")},
                {"link": "/old.html", "title": "From 2024", "articleDate": "March 01, 2024"}]}).encode()
            url = SOURCES["mayor"]["url"]
            res = await b.build(conn, apply=True, only={"mayor"}, client=_Client({url: _Resp(200, fresh)}))
            assert res["new_items"] == 2
            first = await conn.fetchval("SELECT first_seen FROM feed_item WHERE url LIKE '%/a.html'")
            renamed = fresh.replace(b"Are Free", b"Are Now Free")
            res = await b.build(conn, apply=True, only={"mayor"}, client=_Client({url: _Resp(200, renamed)}))
            assert res["new_items"] == 0, "a corrected headline is an update, not a new item"
            row = await conn.fetchrow("SELECT title, first_seen FROM feed_item WHERE url LIKE '%/a.html'")
            assert row["title"] == "Civil Service Exams Are Now Free" and row["first_seen"] == first
            assert await conn.fetchval("SELECT status FROM feed_source WHERE id = 'mayor'") == "ok"
            got = [dict(r) for r in await conn.fetch(cn.RECENT_SQL, ["mayor"], cn.DAYS)]
            assert [r["title"] for r in got] == ["Civil Service Exams Are Now Free"], "the 2024 release is not news"
            links, _ = cn.links_of(_m([{"source": "mayor", "words": ["civil service"]}]), SOURCES)
            (u,) = cn.items(links, [], got, SOURCES)
            assert u["occurred_on"] == today.isoformat() and u["provenance"] == "city"
            res = await b.build(conn, apply=True, only={"mayor"}, client=_Client({url: _Resp(404, b"")}))
            assert res["status"] == "fail"
            assert await conn.fetchval("SELECT status FROM feed_source WHERE id = 'mayor'") == "failing", \
                "a newsroom that moves shows as failing, never as quiet"
        finally:
            await conn.close()
            admin = await asyncpg.connect(DSN)
            try:
                await admin.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
            finally:
                await admin.close()

    asyncio.run(run())


ROLE = "databook_mcp"


@pg
def test_the_fetcher_lets_the_mcps_read_only_role_read_the_store_on_postgres():
    """search_city_news (the MCP, and so Ask Databook) reads feed_item as databook_mcp. A store made by a role whose
    default privileges do not cover that role is unreadable to it; the fetcher grants SELECT and checks it took.
    Mocked tests cannot see a missing grant: this reads the store AS the role. Without grant_mcp it fails."""
    import asyncpg

    async def run():
        admin = await asyncpg.connect(DSN)
        try:
            await admin.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
            await admin.execute(f"CREATE DATABASE {DB}")
            made = not await admin.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", ROLE)
            if made:
                await admin.execute(f'CREATE ROLE "{ROLE}"')
        finally:
            await admin.close()
        conn = await asyncpg.connect(f"{DSN.rsplit('/', 1)[0]}/{DB}")
        try:
            await conn.execute("CREATE TABLE source_provenance (id int)")
            await conn.execute(cn.DDL)                       # made as a first run made it: no grant to the MCP
            can = "SELECT has_table_privilege($1, $2, 'SELECT')"
            assert not await conn.fetchval(can, ROLE, "feed_item"), "the test must start unreadable"
            b = _fetcher([], [])
            fresh = json.dumps({"results": [{"link": "/a.html", "title": "Exams Are Free",
                                             "articleDate": dt.date.today().strftime("%B %d, %Y")}]}).encode()
            res = await b.build(conn, apply=True, only={"mayor"},
                                client=_Client({SOURCES["mayor"]["url"]: _Resp(200, fresh)}))
            assert res["status"] == "ok" and res["mcp_reads"] is True, res
            for t in cn.MCP_TABLES:
                assert await conn.fetchval(can, ROLE, t), t
            await conn.execute(f'SET ROLE "{ROLE}"')
            try:
                assert await conn.fetchval("SELECT count(*) FROM feed_item JOIN feed_source s ON s.id = source") == 1
            finally:
                await conn.execute("RESET ROLE")
        finally:
            await conn.close()
            admin = await asyncpg.connect(DSN)
            try:
                await admin.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
                if made:
                    await admin.execute(f'DROP ROLE IF EXISTS "{ROLE}"')
            finally:
                await admin.close()

    asyncio.run(run())


# ── links (review of #1647, 2026-12-07: a feed's script link would reach an href on databook.nyc) ─────────────

HOSTILE = ["javascript:alert(1)", " JaVaScRiPt:alert(1)", "java\tscript:alert(1)", "&#106;avascript:alert(1)",
           "data:text/html,<script>alert(1)</script>", "vbscript:msgbox(1)"]


def test_only_http_links_survive_a_feed_and_their_item_is_dropped_otherwise():
    items = "".join(f"<item><title>Bad {i}</title><link>{html.escape(h)}</link><pubDate>Fri, 04 Dec 2026 10:00:00 GMT</pubDate></item>"
                    for i, h in enumerate(HOSTILE))
    rss = (f"<rss><channel>{items}<item><title>Good</title><link>/press/a.html</link>"
           f"<pubDate>Fri, 04 Dec 2026 10:00:00 GMT</pubDate></item></channel></rss>").encode()
    got = cn.read_rss(rss, "https://council.nyc.gov/press/")
    assert [i["title"] for i in got] == ["Good"] and got[0]["url"] == "https://council.nyc.gov/press/a.html"
    for h in HOSTILE:
        assert cn.link("https://council.nyc.gov/", h) == "", h
        assert cn.safe_url(h) is None, h
    assert cn.safe_url("https://www.nyc.gov/a") == "https://www.nyc.gov/a"


def test_a_stored_row_with_a_script_link_is_never_published():
    links, _ = cn.links_of(_m([{"source": "eepc"}]), SOURCES)
    rows = [_row(i, "eepc", f"Bad {i}", url=h) for i, h in enumerate(HOSTILE)] + [_row(99, "eepc", "Good")]
    assert [r["id"] for r, _ in cn.published(links, [], rows, SOURCES)] == [99]
    assert [u["source_url"] for u in cn.items(links, [], rows, SOURCES)] == ["https://x/99"]
