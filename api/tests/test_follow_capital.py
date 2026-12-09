"""Following capital projects and a district's projects (docs/FOLLOWING-EXPANSION-PLAN.md §4).

Pinned, each a class of mistake:
  - a phase that changed only in spelling ("(Pre-Design)" / "Pre-Design", a letter's case) is not
    news (measured 12-02: 15 of 352 phase changes between two periods);
  - a budget is news at 5% or more, either way; spending is progress, its own option, off by default;
  - a district line counts exactly what its option names, one line per kind of change, so a follower
    who unticks one never reads a count that includes it; "finishes later" is 90 days or more;
  - an organization hears one line per City update for all of its projects (§5a row 13);
  - a project with a point carries its grid cell (for `near`), never its follower;
  - a project only in the series retired in 2023 cannot be followed (§12 decision 9), with a sentence;
  - the detector reads every project (G5), the newest period against the one before, and a rerun
    writes nothing new (dedupe on project + period + change).
"""
import asyncio
import importlib.util
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = os.path.join(ROOT, "api")


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, *path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _read(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


fl = _load("_follows_capital", "modules", "follows.py")


def _row(phase="Design", fc="06/30/2027", budget=1_000_000.0, spend=0.0):
    return {"phase": phase, "forecast_completion": fc, "budget_usd": budget, "spend_usd": spend}


def test_targets_have_one_spelling_and_say_what_is_wrong():
    assert fl.clean("capital_project", " 850|hbx123 ")["target"] == "850|HBX123"
    assert fl.clean("capital_project", "846|B&GCLUBML")["target"] == "846|B&GCLUBML"
    for bad in ("", "850", "850|", "|HBX", "85000|X", "850|<script>"):
        with pytest.raises(fl.Invalid):
            fl.clean("capital_project", bad)
    assert fl.clean("place_district", "CC:022")["target"] == "cc:22"
    assert fl.clean("place_district", "cd:302")["target"] == "cd:302"
    for bad in ("nta:BK0101", "cd:22", "cd:902", "pp:500", "cc:", "cc:1234"):
        with pytest.raises(fl.Invalid):
            fl.clean("place_district", bad)
    assert fl.district_label("cd:302") == "Brooklyn Community District 2"
    assert fl.district_label("cc:22") == "Council District 22" and fl.district_label("sd:15") == "School District 15"
    assert fl.district_url("cc:22") == "https://databook.nyc/d/cc-22_city-council-district-22"
    assert fl.capital_url("846", "B&G CLUB") == "https://databook.nyc/p/846B%26G%20CLUB"
    assert fl.match_keys("capital_project", "850|HBX123") == {"capital:850|HBX123"}
    assert fl.match_keys("place_district", "cc:22") == {"district:cc:22"}


def test_a_phase_spelled_differently_is_not_news():
    assert fl.capital_changes(_row("(Pre-Design)"), _row("Pre-Design")) == []
    assert fl.capital_changes(_row("Construction procurement"), _row("Construction Procurement")) == []
    [c] = fl.capital_changes(_row("Design"), _row("Construction Procurement"))
    assert c == {"event": "capital_phase", "was": "Design", "now": "Construction Procurement"}
    assert fl.capital_changes(_row("Design"), _row("")) == [], "a phase that went blank is not a new phase"


def test_forecast_budget_and_spend():
    ch = {c["event"]: c for c in fl.capital_changes(_row(fc="06/30/2027", budget=41.2e6, spend=1e6),
                                                       _row(fc="03/31/2028", budget=47.9e6, spend=2e6))}
    assert ch["capital_forecast"]["days"] == 275
    assert ch["capital_budget"]["pct"] == 16 and ch["capital_spend"]["now"] == 2e6
    assert fl.capital_changes(_row(budget=1_000_000), _row(budget=1_049_000)) == [], "under 5% is not news"
    assert fl.capital_changes(_row(budget=1_000_000), _row(budget=950_000))[0]["pct"] == -5
    assert fl.capital_changes(_row(fc=""), _row(fc="03/31/2028")) == [], "a date that appears is not a move"
    assert fl.capital_changes(None, _row()) == [{"event": "capital_new"}]
    s = fl.capital_sentence("Queensboro Bridge ramps", "Department of Transportation",
                            {"event": "capital_budget", "was": 41.2e6, "now": 47.9e6, "pct": 16}, "202605")
    assert s == ("Queensboro Bridge ramps: budget changed from $41.2M to $47.9M (+16%) "
                 "(Department of Transportation, the City's Capital Projects Dashboard for May 2026).")
    s = fl.capital_sentence("Ramps", None, {"event": "capital_forecast", "was": "2027-06-30", "now": "2028-03-31", "days": 275},
                            "202605")
    assert "from June 30, 2027 to March 31, 2028 (9 months later)" in s
    # Spending is progress, not news: offered, off by default (§4).
    assert fl.clean("capital_project", "850|X")["options"]["capital_spend"] is False


def _projects():
    return [
        {"agency_key": "841", "fms_id": "A1", "name": "Bridge ramps", "agency": "DOT", "lat": 40.7512, "lng": -73.9401,
         "districts": ["cc:22", "cd:401"], "prev": _row("Design", "06/30/2027"), "cur": _row("Construction", "12/31/2027")},
        {"agency_key": "841", "fms_id": "A2", "name": "Bus depot", "agency": "DOT", "lat": None, "lng": None,
         "districts": ["cc:22"], "prev": _row(fc="06/30/2027"), "cur": _row(fc="07/30/2027")},
        {"agency_key": "850", "fms_id": "B1", "name": "Library roof", "agency": "NYPL", "lat": None, "lng": None,
         "districts": ["cc:22"], "prev": None, "cur": _row()},
    ]


def test_project_events_carry_their_cell_and_districts_hear_one_line_per_kind():
    evs = fl.capital_events(_projects(), "202605")
    a1 = [e for e in evs if e["facts"]["project"] == "841|A1"]
    assert {e["event"] for e in a1} == {"capital_phase", "capital_forecast"}
    assert all(e["scope"] == ["capital:841|A1", "cell:4075|-7395"] for e in a1)
    assert all(e["scope"] == ["capital:841|A2"] for e in evs if e["facts"]["project"] == "841|A2"), "no point, no cell"
    assert len({e["dedupe"] for e in evs}) == len(evs)
    roll = fl.capital_rollups(evs, "202605", {"841|A1": ("170010012", "Department of Transportation", "department-of-transportation"),
                                              "841|A2": ("170010012", "Department of Transportation", "department-of-transportation")})
    cc = {e["event"]: e for e in roll if e["scope"] == ["district:cc:22"]}
    assert set(cc) == {"capital_new", "capital_phase", "capital_later"}, "A2 moved 30 days: not 'later' for a district"
    assert cc["capital_later"]["facts"]["count"] == 1 and cc["capital_new"]["facts"]["count"] == 1
    assert cc["capital_new"]["sentence"] == "Council District 22: 1 capital project is new in the City's Capital Projects Dashboard for May 2026."
    assert all(e["facts"]["rollup"] and e["record_url"].startswith("https://databook.nyc/d/") for e in cc.values())
    [org] = [e for e in roll if e["scope"] == ["org:170010012"]]
    assert org["event"] == "capital_update" and org["facts"]["count"] == 2
    assert org["sentence"].startswith("Department of Transportation: 2 of its capital projects changed in the City's May 2026 update")
    assert org["record_url"] == "https://databook.nyc/o/170010012-department-of-transportation/projects"


def test_each_follow_hears_what_it_ticked():
    f = {"kind": "place_district", "options": {"capital_new": False}, "params": {}}
    assert not fl.wants(f, {"event": "capital_new", "facts": {}})
    assert fl.wants(f, {"event": "capital_later", "facts": {}})
    p = {"kind": "capital_project", "options": {}, "params": {}}
    assert fl.wants(p, {"event": "capital_phase", "facts": {}}) and fl.wants(p, {"event": "capital_new", "facts": {}})
    assert not fl.wants(p, {"event": "capital_spend", "facts": {}}), "spending is off unless ticked"
    o = {"kind": "org", "options": {"org_capital": False}, "params": {}}
    assert not fl.wants(o, {"event": "capital_update", "facts": {}})
    assert fl.wants({"kind": "org", "options": {}, "params": {}}, {"event": "capital_update", "facts": {}})


def test_a_retired_series_project_is_refused_with_a_sentence():
    src = _read("api", "routers", "follows.py")
    body = src[src.index('if kind == "capital_project":'):src.index('if kind == "place_district":')]
    assert "not row[\"in_current_plan\"] and not row[\"in_dashboard\"]" in body and "fl.CAPITAL_RETIRED" in body
    view = _read("app", "resources", "views", "capitalproject.blade.php")
    assert "retired in October 2023" in view and "kind=\"capital_project\"" in view


class CConn:
    def __init__(self):
        self.events = {}
        self.ran = set()

    def transaction(self):
        class T:
            async def __aenter__(s):
                return s

            async def __aexit__(s, *exc):
                return False
        return T()

    async def execute(self, sql, *a):
        if "'detector'" in sql:
            self.ran.add(a[0])

    async def fetchval(self, sql, *a):
        if "kind = 'detector'" in sql:
            return 1 if a[0] in self.ran else None
        if sql == fl.INSERT_EVENT_SQL:
            if a[8] in self.events:
                return None
            self.events[a[8]] = {"event": a[0], "news": a[7]}
            return len(self.events)

    async def fetch(self, sql, *a):
        if "SELECT DISTINCT period" in sql:
            return [{"period": "202605"}, {"period": "202601"}]
        if "h.period = $1" in sql:
            return [{"agency_key": "841", "fms_id": "A1", **_row("Construction" if a[0] == "202605" else "Design")},
                    {"agency_key": "841", "fms_id": "A9", **_row()}] if a[0] == "202605" else \
                [{"agency_key": "841", "fms_id": "A1", **_row("Design")}]
        if "period < $1" in sql:
            return [{"agency_key": "841", "fms_id": "A1"}]
        if "FROM capital_projects p" in sql:
            return [{"agency_key": "841", "fms_id": "A1", "description": "Bridge ramps", "agency": "DOT", "org_id": "170010012",
                     "org_slug_name": "Department of Transportation", "lat": 40.75, "lng": -73.94}]
        if "FROM capital_project_districts" in sql:
            return [{"agency_key": "841", "fms_id": "A1", "dist_type": "cc", "dist": "22"}]
        return []


def test_the_detector_baselines_then_writes_a_period_once():
    d = _load("_bfe_cap", "build_follow_events.py")
    d.fl = fl
    conn = CConn()
    res = asyncio.run(d.capital(conn))
    assert res["capital_baseline"] and res["capital_projects_read"] == 2
    assert {v["news"] for v in conn.events.values()} == {False}
    assert set(conn.events) >= {"capital|841|A1|202605|capital_phase", "capital|841|A9|202605|capital_new",
                                "district|cc:22|202605|capital_phase", "capital_update|170010012|202605"}
    conn.ran.add("capital")
    assert asyncio.run(d.capital(conn))["capital_events"] == 0, "the same period read again writes nothing"


def test_the_detector_fails_when_it_reads_nothing():
    d = _load("_bfe_cap2", "build_follow_events.py")
    d.fl = fl

    class Empty(CConn):
        async def fetch(self, sql, *a):
            return []
    with pytest.raises(d._Rollback):
        asyncio.run(d.capital(Empty()))


def test_a_project_and_a_district_have_public_feeds():
    assert fl.feed_key("capital:850|hbx123") == "capital:850|HBX123"
    assert fl.feed_key("district:CC:22") == "district:cc:22"
    with pytest.raises(fl.Invalid):
        fl.feed_key("district:nta:BK0101")
    routes = _read("app", "routes", "web.php")
    assert "->name('feed.capital')" in routes and "->name('feed.district')" in routes
