"""Each new job posting in a followed title (docs/FOLLOWING-EXPANSION-PLAN.md §3a J2).

Pinned, each a class of mistake:
  - a posting is ONE line with the City's own facts (business title, agency, positions, pay, full or
    part time, closing date), linking the City's posting; never a sum;
  - a title with more than 5 new postings at once gets one rolled-up line naming them (G2);
  - a posting Databook first saw long after the City posted it (the backlog a repaired load brings,
    J1: 846 on its first run) is a baseline, never emailed;
  - today's title followers (no choice stored) are held for the weekly summary (J-migrate), and one
    who unticked the old "postings open" option stays unticked;
  - the detector fails when the postings history stops (it froze for six weeks unnoticed).
"""
import asyncio
import datetime as dt
import importlib.util
import os
from decimal import Decimal

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = os.path.join(ROOT, "api")


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, *path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


fl = _load("_follows_postings", "modules", "follows.py")


def _row(i=1, code="10026", first=dt.date(2026, 11, 25), posted=dt.date(2026, 11, 20), **kw):
    r = {"job_id": f"71{i:04d}", "title_code": code, "org_id": "170010012", "agency": "DEPT OF TRANSPORTATION",
         "posted": posted, "post_until": dt.date(2027, 1, 19), "positions": 3, "first_seen": first,
         "business_title": "Fleet Analyst", "salary_from": Decimal("65000"), "salary_to": Decimal("80000"),
         "salary_frequency": "Annual", "full_time": "F", "title": "ANALYST", "agency_name": "Department of Transportation"}
    r.update(kw)
    return r


def test_a_new_posting_is_one_line_of_the_citys_own_facts():
    e = fl.posting_event(_row())
    assert e["sentence"] == ("Analyst: Fleet Analyst at Department of Transportation (3 positions, $65,000–$80,000 a year, "
                             "full time, listed to close January 19, 2027).")
    assert e["scope"] == ["title:10026", "jobs", "org:170010012"] and e["dedupe"] == "posting_new|710001"
    assert e["source_url"] == "https://cityjobs.nyc.gov/jobs?q=710001"
    assert e["record_url"] == "https://databook.nyc/t/10026/positions"
    assert e["facts"]["org_id"] == "170010012", "the agency's identity rides along (organization follows, §5a)"
    hourly = fl.posting_event(_row(positions=1, salary_from=Decimal("18.55"), salary_to=Decimal("18.55"),
                                   salary_frequency="Hourly", full_time="P"))
    assert "(1 position, $18.55 an hour, part time," in hourly["sentence"]
    assert fl.posting_event(_row(job_id="")) is None


def test_more_than_five_at_once_is_one_line_naming_them():
    five = fl.posting_events([_row(i) for i in range(5)])
    assert len(five) == 5 and all(n for _, n in five)
    twelve = fl.posting_events([_row(i) for i in range(12)] + [_row(99, code="70112")])
    lines = [e for e, _ in twelve if any(s.startswith("title:") for s in e["scope"])]   # searches' and orgs' copies aside
    assert len(lines) == 2
    rolled = next(e for e in lines if e["facts"].get("rollup"))
    assert rolled["sentence"] == "Analyst: 12 new City job postings this week."
    assert rolled["facts"]["count"] == 12 and len(rolled["facts"]["records"]) == 12
    assert rolled["dedupe"] == "posting_new|rollup|10026|2026-11-25|2026-11-23", "one per title and load day"


def test_a_backlog_first_seen_weeks_after_posting_is_never_news():
    late = _row(1, posted=dt.date(2026, 10, 1), first=dt.date(2026, 12, 2))
    fresh = _row(2, posted=dt.date(2026, 11, 24), first=dt.date(2026, 12, 2))
    out = {e["facts"]["job_id"]: n for e, n in fl.posting_events([late, fresh])}
    assert out == {"710001": False, "710002": True}
    assert fl.POSTING_NEWS_DAYS == 14


def test_todays_title_followers_wait_for_the_weekly_summary_and_new_ones_hear_each():
    ev = {"event": "posting_new"}
    legacy = {"kind": "title", "options": {"exam_window": True}, "params": {}}
    assert fl.postings_mode(legacy) == "weekly" and not fl.wants(legacy, ev), "held for J-migrate's summary"
    made = fl.creation_defaults(fl.clean("title", "10026"), {})
    new = {"kind": "title", "options": {}, "params": made["params"]}
    assert new["params"] == {"postings": "each"} and fl.wants(new, ev), "a NEW title follow hears each posting"
    assert fl.creation_defaults(fl.clean("title", "10026", {"postings": "weekly"}), {"postings": "weekly"})["params"] == {"postings": "weekly"}
    assert fl.clean("title", "10026", {"postings": "hourly"})["params"] == {}, "an unknown choice is not stored"


def test_editing_an_older_title_follow_keeps_its_weekly_summary():
    # Review 12-02: a Save on the manage page re-cleaned the stored params and wrote "each" into a
    # follow saved before 12-01 (no choice stored = the weekly summary). Edits keep what is stored.
    stored = {}                                          # a follow from before 2026-12-01
    edited = fl.clean("title", "10026", {**stored}, {"exam_window": False}, "digest")
    assert edited["params"] == {}, "no 'postings' written by an edit"
    assert fl.postings_mode({"kind": "title", "params": edited["params"]}) == "weekly"
    src = open(os.path.join(API, "routers", "follows.py"), encoding="utf-8").read()
    change = src[src.index("async def _change("):src.index("@router.post(\"/follows/manage\"")]
    assert "creation_defaults" not in change, "defaults are for a new follow only"
    assert src.count("fl.creation_defaults(fl.clean(body.kind") == 2, "both ways to create a follow apply them"


def test_a_roll_up_is_built_only_from_postings_not_yet_written():
    rows = [_row(i) for i in range(8)]
    written = {f"posting_new|71{i:04d}" for i in range(3)}            # three already went out as singles
    out = [e for e, _ in fl.posting_events(rows, written)]
    assert not any(e["dedupe"] in written for e in out), "never written twice"
    titled = [e for e in out if any(s.startswith("title:") for s in e["scope"])]
    assert [e["facts"]["count"] for e in titled if e["facts"].get("rollup")] == [], "5 new: singles, not a roll-up"
    assert len(titled) == 5


def test_a_follower_who_unticked_the_old_postings_option_stays_unticked():
    each = {"postings": "each"}
    assert not fl.wants({"kind": "title", "options": {"postings_open": False}, "params": each}, {"event": "posting_new"})
    assert fl.wants({"kind": "title", "options": {"postings_open": True}, "params": each}, {"event": "posting_new"})
    assert fl.opted("title", {"posting_new": True, "postings_open": False}, "posting_new"), "the new name wins"
    assert not fl.wants({"kind": "title", "options": {}, "params": each}, {"event": "postings_open"}), \
        "the old event is retired: an old row in the feed is not re-sent"


class _Conn:
    def __init__(self, age, rows, ran=False):
        self.age, self.rows, self.ran, self.events = age, rows, ran, {}

    async def fetchval(self, sql, *a):
        if "max(last_seen)" in sql:
            return self.age
        if "job_posting_seen" in sql:
            return True
        if "kind = 'detector'" in sql:
            return 1 if self.ran else None
        if sql == fl.INSERT_EVENT_SQL:
            self.events[a[8]] = a[7]
            return len(self.events)
        return None

    async def fetch(self, sql, *a):
        return [] if "SELECT dedupe FROM follow_event" in sql else self.rows


def _det():
    d = _load("_bfe_postings", "build_follow_events.py")
    d.fl = fl
    return d


def test_the_detector_baselines_its_first_run_and_fails_when_the_history_stops():
    det = _det()
    first = _Conn(1, [_row(1)])
    res = asyncio.run(det.postings(first))
    assert res["postings_baseline"] is True and first.events == {"posting_new|710001": False}
    later = _Conn(1, [_row(2)], ran=True)
    asyncio.run(det.postings(later))
    assert later.events == {"posting_new|710002": True}
    try:
        asyncio.run(det.postings(_Conn(10, [_row(3)], ran=True)))
        raise AssertionError("a snapshot 10 days old must fail")
    except det._Rollback as r:
        assert r.result["status"] == "fail" and "10 days ago" in r.result["error"]
    assert "postings" in det.DETECTORS


# ── the weekly postings summary (J-migrate, board 0d) ──────────────────────────────────────────

import routers.follows as rf

SECRET = "f" * 40
KEY = fl.hash_key(SECRET)
NOW = dt.datetime(2026, 11, 30, 12, 0, tzinfo=dt.timezone.utc)
MONDAY, TUESDAY = dt.date(2026, 11, 30), dt.date(2026, 12, 1)
WEDNESDAY = dt.date(2026, 12, 2)          # the summary day (owner, 2026-12-01)


def _title_follow(**kw):
    return {"id": 31, "kind": "title", "target": "10026", "label": "Analyst", "delivery": "digest", "options": {},
            "params": {}, "email": "r@example.org", "email_hash": "h" * 64, "confirmed_at": NOW - dt.timedelta(days=30),
            "cadence": "weekly", "last_digest_at": None, **kw}


def _posting(i, **facts):
    return {"id": i, "event": "posting_new", "scope": ["title:10026"], "facts": {"job_id": str(i), **facts},
            "sentence": f"Analyst: posting {i}.", "record_url": "https://databook.nyc/t/10026/positions",
            "source_url": f"https://cityjobs.nyc.gov/jobs?q={i}", "occurred_on": dt.date(2026, 11, 24),
            "created_at": NOW - dt.timedelta(days=4)}


def _summary(readers):
    [reader] = readers
    [f] = reader["follows"]
    return f["events"][0]


def test_todays_title_followers_get_one_weekly_line_on_the_summary_day(monkeypatch):
    monkeypatch.setattr(rf, "fl", fl)
    evs = [_posting(i) for i in range(1, 8)]
    s = _summary(rf.due_items([_title_follow()], evs, set(), "digest", WEDNESDAY, KEY))
    assert s["event"] == "postings_summary"
    assert s["sentence"] == "This week's new postings in Analyst: 7"
    assert len(s["records"]) == 7 and sorted(s["event_ids"]) == list(range(1, 8)), "every posting recorded as sent"
    assert s["intro"] == fl.SUMMARY_INTRO, "the first one explains the change in a line"
    assert set(s["actions"]) == {"stop", "daily"}
    told = _summary(rf.due_items([_title_follow()], evs, set(), "digest", WEDNESDAY, KEY, told={31}))
    assert told["intro"] is None, "only the first"
    assert rf.due_items([_title_follow(cadence="daily")], evs, set(), "digest", TUESDAY, KEY) == [], \
        "a daily reader's other days carry no postings: they wait for the summary"
    assert rf.due_items([_title_follow()], evs, {(31, i) for i in range(1, 8)}, "digest", WEDNESDAY, KEY) == [], "never twice"


def test_a_right_away_title_follower_gets_the_summary_in_the_digest_run_and_nothing_else(monkeypatch):
    monkeypatch.setattr(rf, "fl", fl)
    window = {"id": 50, "event": "exam_window", "scope": ["title:10026"], "facts": {}, "sentence": "window",
              "record_url": None, "source_url": None, "occurred_on": None, "created_at": NOW - dt.timedelta(days=1)}
    f = _title_follow(delivery="immediate")
    [reader] = rf.due_items([f], [_posting(1), window], set(), "digest", WEDNESDAY, KEY)
    assert [e["event"] for e in reader["follows"][0]["events"]] == ["postings_summary"], \
        "its exam window goes right away, not in the digest"
    [now] = rf.due_items([f], [_posting(1), window], set(), "immediate", MONDAY, KEY)
    assert [e["event"] for e in now["follows"][0]["events"]] == ["exam_window"], "postings are held for the summary"


def test_a_follower_who_unticked_postings_gets_no_summary_and_a_new_one_hears_each(monkeypatch):
    monkeypatch.setattr(rf, "fl", fl)
    assert rf.due_items([_title_follow(options={"postings_open": False})], [_posting(1)], set(), "digest", WEDNESDAY, KEY) == []
    each = _title_follow(params={"postings": "each"}, cadence="daily")
    [reader] = rf.due_items([each], [_posting(1)], set(), "digest", WEDNESDAY, KEY)
    assert reader["follows"][0]["events"][0]["event"] == "posting_new"


def test_a_rolled_up_week_is_listed_posting_by_posting_in_the_summary():
    roll = _posting(9, rollup=True, count=2, records=[{"sentence": "a", "record_url": "u"}, {"sentence": "b", "record_url": "u"}])
    s = fl.postings_summary(_title_follow(), [roll, _posting(1)], False, KEY)
    assert s["sentence"].endswith(": 3") and [r["sentence"] for r in s["records"]] == ["a", "b", "Analyst: posting 1."]


def test_the_summary_links_are_signed_per_follow_and_action():
    sig = fl.postings_sig(KEY, 31, "stop")
    assert fl.postings_ok(KEY, 31, "stop", sig)
    assert not fl.postings_ok(KEY, 32, "stop", sig) and not fl.postings_ok(KEY, 31, "daily", sig)
    assert not fl.postings_ok(KEY, 31, "delete", fl.postings_sig(KEY, 31, "delete")), "only the two actions"
    src = open(os.path.join(API, "routers", "follows.py"), encoding="utf-8").read()
    body = src[src.index("async def postings_link"):src.index("class SentIn")]
    assert "fl.postings_ok(key, body.id, body.action, body.sig)" in body
    assert "if body.apply:" in body, "a GET's peek changes nothing"
    assert '_set_cadence(conn, row["email_hash"], "daily")' in body, "daily means the email is daily (§3b)"
    assert fl.WEEKLY_POSTINGS_WEEKDAY == 2, "Wednesday, the morning after the City's Tuesday file (owner, 2026-12-01)"
    assert fl.is_summary_day(WEDNESDAY) and not fl.is_summary_day(MONDAY)


# ── a job search (J3) ───────────────────────────────────────────────────────────────────────────

def test_a_job_search_holds_the_jobs_pages_filters_and_refuses_an_empty_one():
    f = fl.clean("job_search", "", {"q": "  data  analyst ", "org": "170010012", "min_salary": "$70,000", "ft": "full"})
    assert f["params"] == {"q": "data analyst", "org": "170010012", "min_salary": 70000, "ft": "F"}
    assert f["target"] == fl.clean("job_search", "x", {"ft": "F", "min_salary": 70000, "org": "170010012", "q": "Data Analyst"})["target"], \
        "one spelling per search"
    for bad in ({}, {"org": "Department of Transportation"}, {"min_salary": "lots"}, {"min_salary": "inf"},
                {"min_salary": "nan"}, {"min_salary": "1e400"}):
        try:
            fl.clean("job_search", "", bad)
            raise AssertionError(bad)
        except fl.Invalid:
            pass
    assert fl.job_search_label(f["params"], "Department of Transportation") == \
        'Jobs: "data analyst" · Department of Transportation · $70,000+ · full time'
    assert fl.match_keys("job_search", f["target"]) == {"jobs"}


def test_a_job_search_matches_as_the_jobs_page_filters_with_the_agency_by_id():
    facts = fl.posting_event(_row())["facts"]
    yes = [{"q": "fleet"}, {"q": "analyst"}, {"q": "transportation"}, {"q": "10026"}, {"org": "170010012"},
           {"min_salary": 80000}, {"ft": "F"}]
    no = [{"q": "nurse"}, {"org": "170010013"}, {"min_salary": 80001}, {"ft": "P"}, {"q": "fleet", "ft": "P"}]
    for p in yes:
        assert fl.job_matches(p, facts), p
    for p in no:
        assert not fl.job_matches(p, facts), p
    follow = {"kind": "job_search", "options": {}, "params": {"q": "fleet"}}
    assert fl.wants(follow, {"event": "posting_new", "facts": facts})
    assert not fl.wants(follow, {"event": "posting_new", "facts": {**facts, "rollup": True}}), "a title's roll-up is not a match"


def test_a_titles_roll_up_still_lets_searches_see_each_posting():
    out = fl.posting_events([_row(i) for i in range(7)])
    title_lines = [e for e, _ in out if "title:10026" in e["scope"]]
    search_lines = [e for e, _ in out if e["scope"] == ["jobs", "org:170010012"]]
    assert len(title_lines) == 1 and title_lines[0]["facts"]["rollup"]
    assert len(search_lines) == 7 and {e["dedupe"] for e in search_lines} == {f"posting_new|71{i:04d}" for i in range(7)}
    quiet = fl.posting_events([_row(1)])
    assert quiet[0][0]["scope"] == ["title:10026", "jobs", "org:170010012"], "a single posting is one row for all"


def test_a_busy_job_search_is_one_line_in_an_email(monkeypatch):
    monkeypatch.setattr(rf, "fl", fl)
    search = {"id": 60, "kind": "job_search", "target": "abc", "label": 'Jobs: "analyst"', "delivery": "digest",
              "options": {}, "params": {"q": "analyst"}, "email": "r@example.org", "email_hash": "j" * 64,
              "confirmed_at": NOW - dt.timedelta(days=30), "cadence": "daily", "last_digest_at": None}
    evs = [{**_posting(i), "scope": ["jobs"], "facts": fl.posting_event(_row(i))["facts"]} for i in range(1, 9)]
    [reader] = rf.due_items([search], evs, set(), "digest", TUESDAY, KEY)
    [line] = reader["follows"][0]["events"]
    assert line["event"] == "search_rollup" and line["sentence"] == '8 new City job postings match Jobs: "analyst"'
    assert sorted(line["event_ids"]) == list(range(1, 9))
    [few] = rf.due_items([search], evs[:3], set(), "digest", TUESDAY, KEY)
    assert [e["event"] for e in few["follows"][0]["events"]] == ["posting_new"] * 3, "a quiet search: single items"


# ── Save, and closing soon (J4) ─────────────────────────────────────────────────────────────────

TODAY = dt.date(2026, 12, 1)


def _saved(**kw):
    r = {"job_id": "712345", "title_code": "10026", "agency": "DOT", "post_until": dt.date(2026, 12, 4),
         "last_seen": TODAY, "business_title": "Fleet Analyst", "title": "ANALYST", "agency_name": "Department of Transportation"}
    r.update(kw)
    return r


def test_a_saved_posting_is_noticed_three_days_before_it_is_listed_to_close():
    [e] = fl.closing_events(_saved(), TODAY, TODAY)
    assert e["event"] == "posting_closing" and e["scope"] == ["posting:712345"]
    assert e["sentence"] == "Fleet Analyst at Department of Transportation is listed to close December 4, 2026 (in 3 days)."
    assert e["dedupe"] == "posting_closing|712345|2026-12-04"
    assert fl.closing_events(_saved(post_until=dt.date(2026, 12, 5)), TODAY, TODAY) == [], "four days out: not yet"
    [ext] = fl.closing_events(_saved(post_until=dt.date(2026, 12, 3)), TODAY, TODAY)
    assert "(in 2 days)" in ext["sentence"], "a missed day still says it, with the days left"
    assert fl.closing_events(_saved(post_until=dt.date(2026, 11, 30)), TODAY, TODAY) == [], "closed: nothing"


def test_a_saved_posting_that_leaves_the_list_early_says_so_once():
    [e] = fl.closing_events(_saved(last_seen=dt.date(2026, 11, 24), post_until=dt.date(2027, 1, 19)), TODAY, TODAY)
    assert e["event"] == "posting_unlisted" and "no longer on the City's list" in e["sentence"]
    assert "closes" not in e["sentence"], "never says it closed: it was filled, withdrawn or moved"
    assert fl.closing_events(_saved(last_seen=dt.date(2026, 12, 4), post_until=dt.date(2026, 12, 4)), dt.date(2026, 12, 6),
                             dt.date(2026, 12, 6)) == [], "gone on its closing date: not news"


def test_saving_is_signed_in_only_and_goes_with_the_account():
    assert "saved_posting" in fl.SIGNED_IN_ONLY
    f = fl.clean("saved_posting", " 712345 ")
    assert f["target"] == "712345" and fl.match_keys("saved_posting", "712345") == {"posting:712345"}
    for bad in ("abc", "12", ""):
        try:
            fl.clean("saved_posting", bad)
            raise AssertionError(bad)
        except fl.Invalid:
            pass
    src = open(os.path.join(API, "routers", "follows.py"), encoding="utf-8").read()
    email = src[src.index("async def follow_by_email"):src.index("async def _cadence_of")]
    assert "fl.SIGNED_IN_ONLY" in email, "no email form for a save"
    ask = open(os.path.join(API, "routers", "ask.py"), encoding="utf-8").read()
    forget = ask[ask.index("async def forget_person"):]
    assert 'getattr(_follows, "FORGET_SAVED_SQL", None)' in forget and \
        "await PostgresModelAsync.execute(forget_saved, [person_id])" in forget, "the account-deletion step deletes saves"
    assert "if isinstance(forget_saved, str):" in forget, "never a mocked module's attribute sent to the database"
    assert fl.FORGET_SAVED_SQL.startswith("DELETE FROM follow WHERE kind = 'saved_posting' AND person_id = $1")


def test_a_saved_postings_notice_goes_that_day_whatever_the_cadence(monkeypatch):
    monkeypatch.setattr(rf, "fl", fl)
    f = {"id": 70, "kind": "saved_posting", "target": "712345", "label": "Fleet Analyst", "delivery": "digest",
         "options": {}, "params": {}, "email": "r@example.org", "email_hash": "s" * 64,
         "confirmed_at": NOW - dt.timedelta(days=5), "cadence": "weekly", "last_digest_at": None}
    ev = {"id": 80, "event": "posting_closing", "scope": ["posting:712345"], "facts": {}, "sentence": "closing",
          "record_url": None, "source_url": None, "occurred_on": None, "created_at": NOW}
    [reader] = rf.due_items([f], [ev], set(), "digest", TUESDAY, KEY)
    assert reader["follows"][0]["events"][0]["event"] == "posting_closing", "a weekly reader gets it on a Tuesday"



def test_a_later_saver_still_gets_the_closing_notice(monkeypatch):
    # Review 12-02: the notice is written once per posting and date; one who saved the posting after it
    # was written got nothing, because only events since the follow were sent.
    monkeypatch.setattr(rf, "fl", fl)
    f = {"id": 71, "kind": "saved_posting", "target": "712345", "label": "Fleet Analyst", "delivery": "digest",
         "options": {}, "params": {}, "email": "r@example.org", "email_hash": "s" * 64,
         "confirmed_at": NOW, "cadence": "daily", "last_digest_at": None}
    ev = {"id": 81, "event": "posting_closing", "scope": ["posting:712345"], "facts": {}, "sentence": "closing",
          "record_url": None, "source_url": None, "occurred_on": None, "created_at": NOW - dt.timedelta(hours=6)}
    [reader] = rf.due_items([f], [ev], set(), "digest", TUESDAY, KEY)
    assert reader["follows"][0]["events"][0]["event"] == "posting_closing"
    old = {**ev, "event": "posting_unlisted", "id": 82}
    assert rf.due_items([f], [old], set(), "digest", TUESDAY, KEY) == [], "a past event is still not sent to a new follower"
    src = open(os.path.join(API, "routers", "follows.py"), encoding="utf-8").read()
    assert 'FROM nycjobs WHERE trim("Job ID") = $1' in src, "a posting not yet in the history can still be saved"
# ── a vendor (§5b) ───────────────────────────────────────────────────────────────────────────────

def _vrow(cid, amt, end="06/30/2027", title="Network maintenance", agency="Office of Technology and Innovation",
          registered="11/20/2026"):
    return {"contract_id": cid, "contract_title": title, "agency": agency, "current_amount": amt, "award_amount": amt,
            "end_date": end, "registration_date": registered}


def test_a_vendor_is_its_supplier_id_never_a_name():
    assert fl.clean("vendor", " 1871820 ")["target"] == "1871820"
    for bad in ("Acme Corp", "", "12a"):
        try:
            fl.clean("vendor", bad)
            raise AssertionError(bad)
        except fl.Invalid:
            pass
    assert fl.match_keys("vendor", "1871820") == {"vendor:1871820"}
    src = open(os.path.join(API, "build_follow_events.py"), encoding="utf-8").read()
    assert "vendorids.SQL" in src, "names resolve to a supplier only where they mean exactly one (vendorids)"
    assert "JOIN vendors" not in src


def test_a_vendor_hears_new_contracts_amendments_and_payments_after_its_baseline():
    paid0 = {"CT1858": (100000.0, "2026-11-20")}
    prev = fl.vendor_state([_vrow("CT1-858", 2400000)], paid0)
    assert fl.vendor_events(None, prev, "1871820", "Acme Corp", TODAY) == [], "a new follower's first look is a baseline"
    cur = fl.vendor_state([_vrow("CT1-858", 2600000), _vrow("CT1-999", 500000, title="Help desk")],
                          {"CT1858": (410000.0, "2026-11-27"), "CT1999": (0.0, None)})
    evs = {e["event"]: e for e in fl.vendor_events(prev, cur, "1871820", "Acme Corp", TODAY)}
    assert evs["vendor_contract_new"]["sentence"] == \
        "New contract registered with Acme Corp: Help desk for Office of Technology and Innovation, $500,000 registered amount."
    assert "now has a registered amount of $2,600,000 (it was $2,400,000)" in evs["amount_changed"]["sentence"]
    assert evs["paid"]["sentence"].startswith("The City paid Acme Corp $310,000 more on its contracts")
    assert all(e["scope"] == ["vendor:1871820"] and e["dedupe"].startswith("vendor|1871820|") for e in evs.values()), \
        "its own dedupe: a contract follower's event of the same change never swallows the vendor's"


def test_a_masters_registered_amount_is_never_counted_as_paid():
    st = fl.vendor_state([_vrow("MMA1-111", 9000000), _vrow("CT1-858", 1)],
                         {"MMA1111": (5000000.0, None), "CT1858": (10.0, None)}, lambda cid: cid.startswith("MMA"))
    assert st["paid"] == 10.0 and st["paid_contracts"] == 1


def test_a_vendor_contract_ending_within_six_months_is_said_once_per_end_date():
    st = fl.vendor_state([_vrow("CT1-858", 1, end="03/01/2027")], None)
    [e] = fl.vendor_events(None, st, "1871820", "Acme Corp", TODAY)
    assert e["event"] == "ending_soon" and e["dedupe"] == "vendor|1871820|ending|CT1-858|2027-03-01"



def test_an_old_contract_that_reappears_is_never_announced_as_new():
    # Review 12-02: when a vendor's name stopped resolving and resolved again, every old contract fired
    # as "New contract registered". New needs a recent registration date; an empty name set saves nothing.
    prev = fl.vendor_state([_vrow("CT1-858", 1)], None)
    cur = fl.vendor_state([_vrow("CT1-858", 1), _vrow("CT1-100", 5, registered="03/01/2019")], None)
    assert [e["event"] for e in fl.vendor_events(prev, cur, "1", "Acme", TODAY)] == []
    src = open(os.path.join(API, "build_follow_events.py"), encoding="utf-8").read()
    body = src[src.index("async def vendors("):src.index("async def saved(")]
    assert "if not mine:" in body and body.index("if not mine:") < body.index("INSERT INTO follow_state"), \
        "no state saved for a supplier whose name resolves to nothing"
    router = open(os.path.join(API, "routers", "follows.py"), encoding="utf-8").read()
    assert "raise fl.Invalid(fl.VENDOR_SHARED_NAME)" in router, "a shared-name vendor is refused at follow time"
# ── an organization (§5a option A) ───────────────────────────────────────────────────────────────

def test_an_org_week_says_committed_and_registered_apart_and_counts_amendments():
    new = [{"contract_id": "CT1-1", "title": "Bus shelters", "vendor": "Acme", "value": 40_000_000.0, "master": False},
           {"contract_id": "CT1-2", "title": "Paint", "vendor": "B", "value": 1_200_000.0, "master": False},
           {"contract_id": "MMA1-3", "title": "Laptops", "vendor": "C", "value": 5_000_000.0, "master": True}]
    e = fl.org_week_contracts("170010012", "Department of Transportation", dt.date(2026, 11, 25), new, 4)
    assert e["sentence"] == ("Week of November 23, 2026 at Department of Transportation: 2 contracts registered "
                             "($41,200,000 committed), 1 master agreement ($5,000,000 registered amount, not spend), 4 amended.")
    assert e["dedupe"] == "org_contracts|170010012|2026-11-23" and len(e["facts"]["records"]) == 3
    assert fl.org_week_contracts("1", "X", TODAY, [], 0) is None


def test_org_notices_follow_their_section_and_never_name_private_people():
    r = {"wegov-org-id": "170010012", "RequestID": "20261124001", "SectionName": "Public Hearings and Meetings",
         "ShortTitle": "Bus lane hearing", "start_date_parsed": TODAY, "event_date_parsed": dt.date(2026, 12, 9)}
    e = fl.org_notice_event(r)
    assert e["event"] == "org_hearings" and e["sentence"] == "City Record, Public Hearings and Meetings: Bus lane hearing (December 9, 2026)."
    for sec in fl.NEVER_SECTIONS:
        assert fl.org_notice_event({**r, "SectionName": sec}) is None, sec
    assert not fl.OPTION_ON["org"]["org_notices_other"], "procurement notices are offered off (§5a row 4)"


def test_an_org_follow_hears_its_streams_by_option_and_the_org_itself_always():
    f = {"kind": "org", "options": {"org_postings": False}, "params": {}}
    assert fl.wants(f, {"event": "solicitation_new", "facts": {}})
    assert not fl.wants(f, {"event": "posting_new", "facts": {}})
    assert fl.wants({**f, "options": {}}, {"event": "posting_new", "facts": {}})
    assert not fl.wants({**f, "options": {}}, {"event": "posting_new", "facts": {"rollup": True}}), "a title's roll-up"
    assert fl.wants({**f, "options": {k: False for k in fl.OPTION_ON["org"]}}, {"event": "org_changed", "facts": {}})
    assert "org:170010012" in fl.posting_event(_row())["scope"]
    sol = fl.solicitation_events({"EPIN": "85626P0007", "Procurement Name": "x", "wegov-org-id": "170010012", "RFx Status": "Planned"})
    assert "org:170010012" in sol[0]["scope"]


def test_org_state_streams_are_baselined_then_said_once():
    cur = {"budget": [{"key": "Executive|2027|2026-04-26", "stage": "Executive", "fy": 2027, "published": "2026-04-26",
                       "ps": 1.0e9, "otps": 4.2e8, "total": 1.42e9}],
           "headcount": "2026-11-20", "payroll": {"fy": 2026, "people": 5400}, "mmr": 2026, "datasets": ["abcd-1234"],
           "dataset_rows": [{"uid": "abcd-1234", "name": "Bus lanes"}], "self": {"name": "DOT", "retired": None}}
    assert fl.org_state_events(None, cur, "1", "DOT", TODAY) == []
    old = {"budget": [], "headcount": "2026-05-01", "payroll": {"fy": 2025, "people": 5300}, "mmr": 2025, "datasets": [],
           "self": {"name": "Dept of Transportation", "retired": None}}
    evs = {e["event"]: e for e in fl.org_state_events(old, cur, "1", "DOT", TODAY)}
    assert set(evs) == {"org_budget", "org_headcount", "org_payroll", "org_mmr", "org_datasets", "org_changed"}
    assert "gives DOT $1,420,000,000 (personal services $1,000,000,000, other $420,000,000)" in evs["org_budget"]["sentence"]
    assert evs["org_changed"]["sentence"] == "Dept of Transportation is now named DOT."


def test_every_org_link_is_the_slugged_form_the_routes_answer():
    # Review 12-02: /o/{id} and /o/{id}/budget 404; the routes are /o/{id}-{slug}[/{section}].
    import re as _re
    assert fl.org_slug("Department of Transportation") == "department-of-transportation"
    assert fl.org_url("170010841", "department-of-transportation", "contracts") == \
        "https://databook.nyc/o/170010841-department-of-transportation/procurement-contracts"
    assert fl.org_url("1", None) == "https://databook.nyc/o/1-organization", "never the bare /o/{id}"
    e = fl.org_week_contracts("1", "DOT", TODAY, [{"contract_id": "CT1", "value": 1.0, "master": False}], 0, "dot")
    assert e["record_url"].endswith("/o/1-dot/procurement-contracts")
    old = {"budget": [], "headcount": None, "payroll": None, "mmr": 2025, "datasets": [], "self": {"name": "DOT"}}
    cur = {**old, "mmr": 2026, "payroll": {"fy": 2026, "people": 1}, "headcount": "2026-11-20", "dataset_rows": []}
    for ev in fl.org_state_events(old, cur, "1", "DOT", TODAY, "dot"):
        assert ev["record_url"].startswith("https://databook.nyc/o/1-dot"), ev["record_url"]
    for f in ("modules/follows.py", "routers/follows.py", "build_follow_events.py"):
        src = open(os.path.join(API, f), encoding="utf-8").read()
        assert not _re.search(r'SITE\}/o/\{(org|target)\}["/]', src), f"{f}: an unslugged org URL"
    assert fl.clean("org", "170010841", {"slug": "Dept of Transportation!"})["params"] == {"slug": "dept-of-transportation"}
    router = open(os.path.join(API, "routers", "follows.py"), encoding="utf-8").read()
    assert "That organization is retired" in router, "a retired org is refused"
def test_the_feed_lists_each_posting_even_when_the_email_is_a_weekly_summary():
    legacy = {"id": 31, "kind": "title", "target": "10026", "label": "Analyst", "options": {}, "params": {},
              "confirmed_at": NOW - dt.timedelta(days=30)}
    ev = {**_posting(1), "facts": {"job_id": "1"}, "created_at": NOW - dt.timedelta(days=1)}
    assert not fl.wants(legacy, ev), "the email holds it for the summary"
    assert [u["event"] for u in fl.updates_for([legacy], [ev])] == ["posting_new"], "the Feed shows it now"
    assert fl.updates_for([{**legacy, "options": {"postings_open": False}}], [ev]) == [], "unless postings are unticked"
