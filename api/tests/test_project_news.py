"""A project site's news feed (docs/PROJECT-NEWS-PLAN.md; modules/projectfeed).

Pinned, each a class of mistake:
  - a subject is a FOLLOW: its kind's own target rule checks it, and a subject that does not check is named, never
    guessed at; a wildcard is only every title, and never every title's job postings (too many to read);
  - a subject hears what that follow would hear (its scope keys, then fl.wants with ITS options), nothing more;
  - ONE item shape: the news items are fl.feed_item, the /my Feed's own (updates_for), key for key;
  - provenance comes from the event (project / city / derived), for the page's mark;
  - the site's own events appear only with the project's tag; a data event a subject no longer hears drops out;
  - the digest: tagging adds `project:<slug>` to what the subjects hear and takes it off what they no longer hear,
    never off the site's own events; a project follow then hears data under its `project_data` option;
  - a private project is never tagged, and its tags come off;
  - pages: a new page is news, a revised one at most once a week, a figure's refresh is not a revision, and a state
    written before pages were tracked is a baseline (no burst);
  - the api's read sits behind the site's own gate (_access, then _live): a private site 404s a non-member;
  - Civil Service Reform's subjects (the seed file) all check.
"""
import asyncio
import datetime as dt
import importlib.util
import json
import os
import re

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = os.path.join(ROOT, "api")


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, *path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


fl = _load("_follows_news", "modules", "follows.py")
pf = _load("_projectfeed_news", "modules", "projectfeed.py")
pf.fl = fl                      # conftest's `modules` is a MagicMock
cn = _load("_citynews_news", "modules", "citynews.py")
cn.fl = fl
NOW = dt.datetime(2026, 12, 6, 9, 0, tzinfo=dt.timezone.utc)
TODAY = NOW.date()
P = "civil-service-reform"

ORG_OFF = {k: False for k, _ in fl.OPTIONS["org"]}


def _manifest(subjects, read="public"):
    return {"project": {"name": "Civil Service Reform", "read": read, "feed": {"subjects": subjects}}, "docs": []}


SUBJECTS = [
    {"kind": "title", "target": "*", "label": "Every civil service title",
     "options": {"exam_window": True, "list_established": True, "certified": False, "posting_new": False}},
    {"kind": "org", "target": "170010856", "label": "DCAS", "options": {**ORG_OFF, "org_rules": True}},
    {"kind": "council_topic", "params": {"q": "civil service"}},
]


def _ev(i, event, scope, sentence="x", facts=None, hours=0):
    return {"id": i, "event": event, "scope": scope, "facts": facts or {}, "sentence": sentence,
            "record_url": f"https://databook.nyc/r/{i}", "source_url": "https://data.cityofnewyork.us/x",
            "occurred_on": TODAY, "created_at": NOW - dt.timedelta(hours=hours)}


def _subs():
    subs, problems = pf.subjects_of(_manifest(SUBJECTS))
    assert problems == []
    return subs


# ── subjects ────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_subject_is_checked_by_its_follows_own_rule_and_a_bad_one_is_named():
    subs, problems = pf.subjects_of(_manifest(SUBJECTS + [
        {"kind": "org", "target": "not-an-id"},
        {"kind": "near", "target": "x"},
        {"kind": "title", "target": "*", "options": {"posting_new": True}},
        "nonsense",
    ]))
    assert [s["kind"] for s in subs] == ["title", "org", "council_topic"]
    assert subs[2]["label"] == 'Council bills: "civil service"', "a label from the follow's own wording when none is given"
    assert len(problems) == 4
    assert any("organization" in p for p in problems) and any("cannot be a subject" in p for p in problems)
    assert any("job postings" in p for p in problems), "every title's postings is refused, not read"
    assert pf.subjects_of({"project": {}}) == ([], [])


def test_civil_service_reforms_subjects_all_check():
    spec = json.load(open(os.path.join(API, "seed", "site_edits", "civil-service-reform-news-2026-12-06.json")))
    subs, problems = pf.subjects_of({"project": spec["project"]})
    assert problems == [] and len(subs) == len(spec["project"]["feed"]["subjects"]) >= 5


def test_csr_hears_exam_windows_on_every_title_but_not_every_new_list():
    """Owner, 2026-12-06: on prod, new eligible lists were 815 of CSR's 856 events in 90 days and buried the rest.
    The every-title subject keeps exam windows and leaves lists to the titles explorer and each title's follow."""
    spec = json.load(open(os.path.join(API, "seed", "site_edits", "civil-service-reform-news-2026-12-06.json")))
    subs, _ = pf.subjects_of({"project": spec["project"]})
    assert pf.wildcard_events(subs) == ["exam_window"]


# ── what a subject hears ────────────────────────────────────────────────────────────────────────────────────

def test_a_subject_hears_what_its_follow_would_and_nothing_more():
    subs = _subs()
    exam = _ev(1, "exam_window", ["title:70467"])
    cert = _ev(2, "certified", ["title:70467", "list:1|70467", "list:1|70467|57"], facts={"reached": 10})
    rules = _ev(3, "org_rules", ["org:170010856"])
    contracts = _ev(4, "org_contracts", ["org:170010856"])
    other_org = _ev(5, "org_rules", ["org:999"])
    bill = _ev(6, "council_introduced", ["council_topics"], facts={"text": "Civil service exams for police"})
    other_bill = _ev(7, "council_introduced", ["council_topics"], facts={"text": "Litter baskets"})
    heard = {e["id"] for e in (exam, cert, rules, contracts, other_org, bill, other_bill) if pf.which(subs, e)}
    assert heard == {1, 3, 6}
    assert pf.which(subs, rules)["label"] == "DCAS"


def test_the_read_narrows_by_scope_keys_and_a_wildcards_events():
    subs = _subs()
    keys = pf.read_keys(P, subs)
    assert f"project:{P}" in keys and "org:170010856" in keys and "council_topics" in keys
    assert not any(k.startswith("title:") for k in keys), "a wildcard has no key: it reads by event name"
    assert pf.wildcard_events(subs) == ["exam_window", "list_established"]


# ── one item shape, provenance ──────────────────────────────────────────────────────────────────────────────

def test_news_items_are_the_my_feeds_own_shape_key_for_key():
    follow = {"id": 9, "kind": "title", "target": "70467", "label": "Police Officer", "params": {}, "options": {},
              "confirmed_at": NOW - dt.timedelta(days=1)}
    e = _ev(1, "exam_window", ["title:70467"], "Police Officer: applications open.")
    mine = fl.updates_for([follow], [e])
    news = pf.items(P, "Civil Service Reform", _subs(), [e])
    assert mine and news and set(mine[0]) == set(news[0]), "one shape (App\\Custom\\Feed::tidy draws both)"


def test_provenance_comes_from_the_event():
    assert fl.event_provenance({"event": "project_post"}) == "project"
    assert fl.event_provenance({"event": "exam_window", "facts": "{}"}) == "city"
    assert fl.event_provenance({"event": "district_counts"}) == "derived"
    assert fl.event_provenance({"event": "posting_new", "facts": {"rollup": True}}) == "derived"


def test_the_sites_own_events_need_the_tag_and_order_is_by_when_databook_saw_them():
    subs = _subs()
    post = _ev(1, "project_post", [f"project:{P}"], hours=5)
    foreign = _ev(2, "project_post", ["project:digital-services"], hours=1)
    exam = _ev(3, "exam_window", ["title:70467"], hours=2)
    stale = _ev(4, "org_contracts", ["org:170010856", f"project:{P}"], hours=0)    # an old tag: no subject hears it now
    out = pf.items(P, "Civil Service Reform", subs, [post, foreign, exam, stale, exam])
    assert [u["id"] for u in out] == [3, 1], "newest first, once each, the other project's and the stale one left out"
    assert out[1]["label"] == "Civil Service Reform" and out[1]["provenance"] == "project"
    assert out[0]["label"] == "Every civil service title" and out[0]["provenance"] == "city"
    assert pf.counts(out) == {"project": 1, "city": 1, "derived": 0}


# ── the digest ─────────────────────────────────────────────────────────────────────────────────────────────

def test_tagging_adds_what_the_subjects_hear_and_removes_what_they_no_longer_do():
    subs = _subs()
    exam = _ev(1, "exam_window", ["title:70467"])
    contracts = _ev(2, "org_contracts", ["org:170010856", f"project:{P}"])
    since = NOW - dt.timedelta(days=30)
    add, drop = pf.tag_changes(P, subs, [exam, contracts, _ev(3, "project_post", [f"project:{P}"])], {2, 3}, since)
    assert add == [1] and drop == [2], "the site's own post (3) is never taken off"


def test_a_projects_first_tagging_pass_records_a_baseline_and_mails_none_of_its_history():
    # Review of #1646 (2026-12-07): without a baseline the first pass tagged TAG_DAYS (21 days) of matching events, and
    # every follower's next digest carried all of them. Now the first pass stores `now` and tags only what comes after.
    subs = _subs()
    since, first = pf.baseline_of(None, NOW)
    assert since == NOW and first == {"baseline": NOW}, "no state: the baseline is now, and the caller stores it"
    history = [_ev(i, "exam_window", ["title:70467"], hours=24 * i) for i in range(1, 21)]
    add, drop = pf.tag_changes(P, subs, history, set(), since)
    assert add == [] and drop == [], "nothing Databook saw before the baseline is tagged, so nothing old is emailed"
    newer = {**_ev(99, "exam_window", ["title:70467"]), "created_at": NOW + dt.timedelta(hours=1)}
    add, _ = pf.tag_changes(P, subs, history + [newer], set(), since)
    assert add == [99], "an event after the baseline is tagged"
    assert pf.baseline_of({"baseline": since}, NOW + dt.timedelta(days=3)) == (since, None), "a stored baseline holds"
    assert pf.tag_changes(P, subs, history + [newer], set(), None) == ([], []), "no baseline tags nothing"
    # The news page still shows the history: it reads the rows untagged.
    assert {u["id"] for u in pf.items(P, "Civil Service Reform", subs, history)} == set(range(1, 21))


def test_the_tagging_pass_stores_its_baseline_before_it_tags():
    src = open(os.path.join(ROOT, "api", "build_follow_events.py")).read()
    body = src[src.index("async def project_feed("):src.index("DETECTORS = (")]
    assert "pf.baseline_of(" in body and "_put_state(conn, pf.STATE_KIND" in body
    assert body.index("_put_state(conn, pf.STATE_KIND, p, {\"baseline\": since") < body.index("pf.tag_changes(")


def test_a_project_follow_hears_tagged_data_under_its_own_option():
    follow = {"kind": "project", "target": P, "params": {}, "options": {}}
    tagged = _ev(1, "exam_window", ["title:70467", f"project:{P}"])
    assert fl.match_keys("project", P) & set(tagged["scope"])
    assert fl.wants(follow, tagged), "project_data is on by default"
    assert not fl.wants({**follow, "options": {"project_data": False}}, tagged)
    revised = _ev(2, "project_revised", [f"project:{P}"])
    assert fl.wants(follow, revised) and not fl.wants({**follow, "options": {"project_document": False}}, revised)
    assert not fl.wants(follow, _ev(3, "project_question", [f"project:{P}"])), "questions stay off by default"


class _TagConn:
    """The detector's project_feed over fake rows: only what its SQL asks."""
    def __init__(self, events, tagged, state=None):
        self.events, self.tagged, self.calls, self.state = events, tagged, [], dict(state or {})

    async def fetch(self, sql, *args):
        if sql == pf.NEWS_SQL:
            return self.events
        if sql == pf.TAGGED_SQL:
            return [{"id": i} for i in self.tagged.get(args[0], [])]
        if "FROM follow_state" in sql and args[0] == pf.STATE_KIND:
            return [{"target": t, "state": json.dumps(self.state[t])} for t in args[1] if t in self.state]
        raise AssertionError(sql)


    async def execute(self, sql, *args):
        if "INSERT INTO follow_state" in sql:
            self.state[args[1]] = json.loads(args[2])
            return
        self.calls.append((sql, args[0], list(args[1])))

    async def fetchval(self, sql, *args):
        if sql == "SELECT now()":
            return NOW
        assert sql == cn.EXISTS_SQL, sql
        return False                # build_city_news.py has not run: the newsroom half reads nothing


def _detector(by_project):
    d = _load("_bfe_news", "build_follow_events.py")
    d.fl, d.pf, d.cn = fl, pf, cn

    async def subjects(conn):
        return by_project
    d._project_subjects = subjects
    return d


def test_the_detector_tags_a_public_project_and_untags_a_private_one():
    subs = _subs()
    d = _detector({P: (subs, True), "secret": (subs, False)})
    earlier = (NOW - dt.timedelta(days=30)).isoformat()
    conn = _TagConn([_ev(1, "exam_window", ["title:70467"]), _ev(2, "org_contracts", ["org:170010856"])],
                    {f"project:{P}": [2], "project:secret": [7, 8]},
                    {P: {"baseline": earlier}, "secret": {"baseline": earlier}})
    out = asyncio.run(d.project_feed(conn, TODAY))
    assert conn.state["secret"] == {"baseline": None}, "a project that went private starts over if it goes public"
    assert out == {"projects_with_subjects": 2, "project_feed_tagged": 1, "project_feed_untagged": 3,
                   "projects_with_news_sources": 0, "city_news_events": 0}
    assert (pf.TAG_SQL, f"project:{P}", [1]) in conn.calls
    assert (pf.UNTAG_SQL, f"project:{P}", [2]) in conn.calls
    assert (pf.UNTAG_SQL, "project:secret", [7, 8]) in conn.calls, "a private project keeps no tag"
    assert d.DETECTORS[-1] == "project_feed", "it runs last, after every detector wrote today's events"


def test_the_detectors_first_pass_stores_its_baseline_and_tags_nothing():
    d = _detector({P: (_subs(), True)})
    conn = _TagConn([_ev(1, "exam_window", ["title:70467"], hours=24 * 5)], {})
    out = asyncio.run(d.project_feed(conn, TODAY))
    assert out["project_feed_tagged"] == 0 and conn.calls == [], "the first run mails no follower the history"
    assert conn.state[P] == {"baseline": NOW.isoformat()}
    out = asyncio.run(d.project_feed(_TagConn([{**_ev(2, "exam_window", ["title:70467"]),
                                                "created_at": NOW + dt.timedelta(days=1)}], {}, conn.state), TODAY))
    assert out["project_feed_tagged"] == 1, "the next run tags what came after the baseline"


def test_subject_organizations_are_read_by_the_org_detector():
    assert pf.detector_targets({P: (_subs(), True)}, "org") == ["170010856"]
    src = open(os.path.join(API, "build_follow_events.py")).read()
    body = src[src.index("async def orgs("):src.index("async def ", src.index("async def orgs(") + 10)]
    assert 'detector_targets(await _project_subjects(conn), "org")' in body


# ── pages ──────────────────────────────────────────────────────────────────────────────────────────────────

def _site(docs):
    return {"project": {"name": "CSR", "read": "public"},
            "docs": [{"slug": s, "title": s.title(), "type": t} for s, t in docs]}


def test_a_new_page_is_news_a_revision_once_a_week_and_a_figure_refresh_is_not_one():
    m = _site([("time-to-hire", None), ("start", None), ("decisions/2026-12-01-a", "decision")])
    frag = {"time-to-hire": '<p>It takes <i data-figure="t.days">350</i> days.</p>'}
    _, state = fl.project_site_events(None, m, P, TODAY, frag)
    assert state["documents"] and "start" not in state["documents"], "About is not a page of news"
    refreshed = {"time-to-hire": '<p>It takes <i data-figure="t.days">351</i> days.</p>'}
    assert fl.project_site_events(state, m, P, TODAY, refreshed)[0] == [], "a figure's refresh is not a revision"
    edited = {"time-to-hire": "<p>It takes about a year.</p>", "hiring": "<p>New</p>"}
    m2 = _site([("time-to-hire", None), ("hiring", None)])
    evs, state2 = fl.project_site_events(state, m2, P, TODAY, edited)
    assert sorted(e["event"] for e in evs) == ["project_document", "project_revised"]
    rev = next(e for e in evs if e["event"] == "project_revised")
    again, _ = fl.project_site_events(state2, m2, P, TODAY + dt.timedelta(days=1), {**edited, "time-to-hire": "<p>Again</p>"})
    assert len({rev["dedupe"], again[0]["dedupe"]}) == 1 or (TODAY + dt.timedelta(days=1)).toordinal() % 7 == 0, \
        "two edits in one week are one line (the dedupe)"
    for e in evs:
        fl.event_args(e, True)


def test_a_state_from_before_pages_were_tracked_is_a_baseline():
    m = _site([("time-to-hire", None)])
    old_state = {"decisions": [], "questions": []}
    evs, state = fl.project_site_events(old_state, m, P, TODAY, {"time-to-hire": "<p>x</p>"})
    assert evs == [] and "documents" in state


def test_a_draft_or_members_page_is_never_news():
    m = _site([("a", None)])
    m["docs"].append({"slug": "b", "title": "B", "status": "members"})
    m["docs"].append({"slug": "c", "title": "C", "status": "draft"})
    assert set(fl.project_documents(m, {})) == {"a"}
    assert fl.project_documents({**m, "project": {"read": "members"}}, {}) == {}


# ── the gate ───────────────────────────────────────────────────────────────────────────────────────────────

def test_the_news_read_is_behind_the_sites_own_gate_and_never_caches_a_failure():
    src = open(os.path.join(API, "routers", "project_sites.py")).read()
    body = src[src.index("async def news("):src.index("PUBLICATIONS_SQL = (")]
    assert body.index("_access(request, project)") < body.index('_live(project, access["member"])') < body.index("NEWS_SQL")
    assert body.count("return _news_unavailable(project, e)") == 2, "a failed connection or read is the 503"
    helper = src[src.index("def _news_unavailable("):src.index("async def news(")]
    assert "status_code=503" in helper and '"no-store"' in helper and "logger.error" in helper
    assert pf.NEWS_SQL.startswith(fl.PROJECT_NEWS_SQL.split("{READ_CAP}")[0]), "the SQL is the follow tables' owner's"
    assert re.search(r'"problems": \(problems \+ link_problems\) if access.get\("manager"\)', body), \
        "subject and newsroom-link problems only to its managers"
    assert body.index("_live(project") < body.index("cn.RECENT_SQL"), "City news is read behind the same gate"


def test_news_is_a_reserved_site_address():
    ps = open(os.path.join(API, "modules", "projectsites.py")).read()
    assert re.search(r'RESERVED = \([^)]*"news"', ps)
    web = open(os.path.join(ROOT, "app", "routes", "web.php")).read()
    assert web.index("/sites/{project}/news") < web.index("Route::get('/sites/{project}/{doc}'")


# ── against Postgres: the SQL runs, the tag goes on and comes off ──────────────────────────────────────────

DSN = os.environ.get("ASK_TEST_PG_DSN")
pg = pytest.mark.skipif(not DSN, reason="ASK_TEST_PG_DSN not set (needs a throwaway Postgres)")
DB = "project_news_test"


@pg
def test_the_news_read_and_the_tags_on_postgres():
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
            await fl.ensure(conn)
            rows = [("exam_window", ["title:70467"], True, "a"), ("certified", ["title:70467", "list:1|70467"], True, "b"),
                    ("org_rules", ["org:170010856"], True, "c"), ("org_rules", ["org:1"], True, "d"),
                    ("project_post", [f"project:{P}"], True, "e"), ("exam_window", ["title:1"], False, "f")]
            for ev, scope, news, k in rows:
                await conn.execute("INSERT INTO follow_event (event, scope, sentence, news, dedupe) VALUES ($1, $2, 'x', $3, $4)",
                                   ev, scope, news, k)
            subs = _subs()
            got = await conn.fetch(pf.NEWS_SQL, pf.read_keys(P, subs), pf.wildcard_events(subs), pf.DAYS)
            items = pf.items(P, "CSR", subs, [dict(r) for r in got])
            assert sorted(u["sentence"] for u in items) == ["x"] * 3 and len(items) == 3, "exam, DCAS rules, the post"
            d = _detector({P: (subs, True)})
            # A project's FIRST pass only records its baseline: the events above are its history, never mailed.
            out = await d.project_feed(conn, TODAY)
            assert out["project_feed_tagged"] == 0
            assert (await conn.fetchval("SELECT count(*) FROM follow_event WHERE scope && ARRAY[$1]::text[]",
                                        f"project:{P}")) == 1, "only the project's own post carries its tag"
            # A baseline from before the events: the next pass tags what its subjects hear.
            await conn.execute("UPDATE follow_state SET state = $3::jsonb WHERE kind = $1 AND target = $2",
                               pf.STATE_KIND, P, '{"baseline": "2000-01-01T00:00:00+00:00"}')
            out = await d.project_feed(conn, TODAY)
            assert out["project_feed_tagged"] == 2
            tagged = await conn.fetch("SELECT dedupe FROM follow_event WHERE scope && ARRAY[$1]::text[] ORDER BY dedupe", f"project:{P}")
            assert [r["dedupe"] for r in tagged] == ["a", "c", "e"]
            d2 = _detector({P: ([s for s in subs if s["kind"] != "org"], True)})
            out = await d2.project_feed(conn, TODAY)
            assert out["project_feed_untagged"] == 1
            again = await conn.fetch("SELECT dedupe FROM follow_event WHERE scope && ARRAY[$1]::text[] ORDER BY dedupe", f"project:{P}")
            assert [r["dedupe"] for r in again] == ["a", "e"], "the post keeps its tag"
        finally:
            await conn.close()
            admin = await asyncpg.connect(DSN)
            try:
                await admin.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
            finally:
                await admin.close()

    asyncio.run(run())
