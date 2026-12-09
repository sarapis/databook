"""A job posting's borough (modules/workborough; docs/FOLLOWING-EXPANSION-PLAN.md §3a J3; owner,
2026-12-01/02: "the borough has to be right for the posting, not guessed", option 2: the lookup plus
a reviewed list of ambiguous City office addresses).

Pinned, each a class of mistake:
  - a borough is set only when certain: the reviewed list, or the words confirmed by the lookup, or
    every strong match in one borough; two boroughs, no match, or words against lookup set nothing;
  - every reviewed row says how we know (the owner reviews the file), in one of the five boroughs or
    "All boroughs";
  - a failed lookup is retried, never stored as "no borough"; the api's hook never calls the web;
  - a borough search hears only postings with that borough (or all boroughs), never an unknown one.
"""
import asyncio
import datetime as dt
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = os.path.join(ROOT, "api")


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, *path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


wb = _load("_workborough", "modules", "workborough.py")
fl = _load("_follows_boro", "modules", "follows.py")


def test_a_borough_is_set_only_when_certain():
    rv = wb.load_reviewed()
    assert wb.decide("42-09 28th Street", [("Queens", 0.9), ("Manhattan", 0.9)], rv) == (None, "several boroughs")
    assert wb.decide("59 Maiden Lane", [("Manhattan", 0.95), ("Brooklyn", 0.4)], rv) == ("Manhattan", "lookup")
    assert wb.decide("198 E161St Street Bronx N.Y.", [("Bronx", 0.9), ("Manhattan", 0.9)], rv) == ("Bronx", "words and lookup")
    assert wb.decide("101-07 Farragut Road, Brooklyn", [("Queens", 0.9)], rv) == (None, "words and lookup disagree")
    assert wb.decide("Somewhere", [], rv) == (None, "lookup found nothing")
    assert wb.decide("100 Gold Street", [("Brooklyn", 0.9), ("Manhattan", 0.9)], rv) == ("Manhattan", "reviewed")
    assert wb.decide("  100   GOLD street ", None, rv) == ("Manhattan", "reviewed"), "one spelling; the list needs no lookup"
    assert wb.decide("59 Maiden Lane", None, rv) == (None, "not looked up")


def test_every_reviewed_row_says_how_we_know():
    rv = wb.load_reviewed()
    assert len(rv) >= 14
    for loc, (b, ev) in rv.items():
        assert b in wb.BOROUGHS + (wb.ALL,), loc
        assert len(ev) > 30, f"{loc}: say how we know"
    assert rv[wb.norm("NYC - All Boroughs")][0] == wb.ALL
    assert fl.JOB_BOROUGHS == wb.BOROUGHS and fl.ALL_BOROUGHS == wb.ALL, "one spelling of the boroughs"


def test_the_sql_spelling_of_a_location_is_the_pythons():
    bjs = _load("_bjs_boro", "build_job_snapshot.py")
    assert bjs.NORM_SQL == r"lower(btrim(regexp_replace({c}, '\s+', ' ', 'g')))"
    assert wb.norm(" 1 Centre  St.,\tN.Y. ") == "1 centre st., n.y."


class _Conn:
    def __init__(self, in_file, known=()):
        self.in_file, self.known, self.inserted, self.ran = in_file, list(known), [], []

    async def execute(self, q, *a):
        self.ran.append(q)
        if q.startswith("INSERT INTO work_location_borough (location, borough, how, candidates"):
            self.inserted.append(a[:3])

    async def fetch(self, q, *a):
        if "FROM work_location_borough" in q:
            return [{"location": k} for k in self.known]
        return [{"work_location": w} for w in self.in_file]

    async def fetchval(self, q, *a):
        return True if "to_regclass" in q else 0

    async def fetchrow(self, q, *a):
        return {"listed": 10, "with_borough": 8, "reviewed": 2}


def test_lookups_come_before_the_transaction_within_a_budget_and_a_failure_is_retried():
    bjs = _load("_bjs_boro2", "build_job_snapshot.py")
    bjs.workborough = wb
    c = _Conn(["59 Maiden Lane", "Unreachable Pl", "100 Gold Street", "1 Known Pl"], known=["1 known pl"])
    calls = []

    def look(loc):
        calls.append(loc)
        return None if loc.startswith("Unreachable") else [("Manhattan", 0.95)]
    got = asyncio.run(bjs.lookups(c, look))
    assert calls == ["59 Maiden Lane", "Unreachable Pl"], "never a known or reviewed location"
    assert c.ran == [], "the lookups write nothing: they run before the transaction"
    res = asyncio.run(bjs.boroughs(c, dt.date(2026, 12, 2), got))
    assert c.inserted == [("59 maiden lane", "Manhattan", "lookup")], "a failed lookup is not stored as 'no borough'"
    assert res["lookups_failed"] == 1 and res["locations_looked_up"] == 1
    assert sum(1 for q in c.ran if q == bjs.REVIEWED_UPSERT) == len(wb.load_reviewed()), "the list is applied every run"
    # The budget: a run stops looking up once its time is spent; the rest wait for the next run.
    ticks = iter([0, 0, 500, 500, 500])
    few = asyncio.run(bjs.lookups(_Conn(["A St", "B St", "C St"]), lambda loc: [], budget=10, clock=lambda: next(ticks)))
    assert list(few) == ["A St"]
    src = open(os.path.join(API, "build_job_snapshot.py"), encoding="utf-8").read()
    build = src[src.index("async def build("):src.index("async def snapshot_job_postings_hook")]
    assert build.index("await lookups(") < build.index("async with conn.transaction():"), "before the transaction"
    hook = src[src.index("async def snapshot_job_postings_hook"):src.index("async def main")]
    assert "lookup" not in hook, "the api's hook applies known boroughs only"


def test_a_new_posting_waits_for_its_borough_then_goes_without_one():
    src = open(os.path.join(API, "build_follow_events.py"), encoding="utf-8").read()
    bfe = _load("_bfe_boro", "build_follow_events.py")
    assert bfe.BOROUGH_WAIT_DAYS == 3
    assert "p.borough IS NOT NULL" in bfe.POSTINGS_WAIT_SQL and "FROM work_location_borough c" in bfe.POSTINGS_WAIT_SQL
    assert "first_seen <= current_date - 3" in bfe.POSTINGS_WAIT_SQL, "it waits at most three days"
    assert "POSTINGS_WAIT_SQL if waits else POSTINGS_SQL" in src


def test_a_borough_search_hears_only_postings_in_that_borough():
    facts = {"business_title": "Analyst", "title": "Analyst", "agency": "DOT", "borough": "Queens"}
    assert fl.job_matches({"borough": "Queens"}, facts)
    assert not fl.job_matches({"borough": "Bronx"}, facts)
    assert not fl.job_matches({"borough": "Queens"}, {**facts, "borough": None}), "an unknown borough is left out"
    assert fl.job_matches({"borough": "Bronx"}, {**facts, "borough": "All boroughs"})
    f = fl.clean("job_search", "", {"borough": "Queens", "q": "analyst"})
    assert f["params"] == {"q": "analyst", "borough": ["Queens"]}, "one borough is a list of one"
    assert fl.job_search_label(f["params"]) == 'Jobs: "analyst" · Queens'
    try:
        fl.clean("job_search", "", {"borough": "Long Island"})
        raise AssertionError("not a borough")
    except fl.Invalid:
        pass


def test_a_job_search_can_follow_several_boroughs():
    """Owner, 2026-12-02: a reader picks any number of boroughs; one spelling per choice."""
    facts = {"business_title": "Analyst", "title": "Analyst", "agency": "DOT", "borough": "Queens"}
    f = fl.clean("job_search", "", {"borough": ["Queens", "Bronx", "Queens", " "]})
    assert f["params"] == {"borough": ["Bronx", "Queens"]}, "deduped, in the five's order"
    assert f["target"] == fl.clean("job_search", "", {"borough": ["Bronx", "Queens"]})["target"], "same choice, one follow"
    assert fl.job_search_label(f["params"]) == "Jobs: Bronx or Queens"
    assert fl.job_matches(f["params"], facts)
    assert fl.job_matches(f["params"], {**facts, "borough": "Bronx"})
    assert not fl.job_matches(f["params"], {**facts, "borough": "Manhattan"})
    assert not fl.job_matches(f["params"], {**facts, "borough": None}), "an unknown borough is still left out"
    assert fl.job_matches(f["params"], {**facts, "borough": "All boroughs"})
    assert fl.job_matches({"borough": []}, {**facts, "borough": None}), "none chosen is any borough"
    assert fl.job_matches({"q": "analyst", "borough": "Queens"}, facts), "a follow stored before holds a string"
    for bad in (["Queens", "Long Island"], [None, 3], {"x": 1}):
        try:
            got = fl.clean("job_search", "", {"q": "a", "borough": bad})
            assert bad == {"x": 1} and got["params"] == {"q": "a"}, bad      # not a list: no borough
        except fl.Invalid:
            assert bad != {"x": 1}, bad
