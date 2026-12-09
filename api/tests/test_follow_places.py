"""Following a building and what happens near a place (docs/FOLLOWING-EXPANSION-PLAN.md §6, §6b).

Pinned, each a class of mistake:
  - a building is followed by its lot's BBL (records spell an address many ways); its BIN only links
    the page;
  - a `near` follow's point and radius are private params: never its target, an event or a URL; a
    follow without its point hears nothing (stopping blanks params);
  - `near` hears only QUIET streams singly (capital changes, new buildings, demolitions), and only
    inside its radius: the grid cells find candidates, the distance decides;
  - a lot's first look is its baseline; afterwards a record is news when its id is new AND it is
    recent (api2 backfills old records), and more than five of a kind in one run is one line;
  - a building's events print what the building page prints, never a respondent's or owner's name;
  - a detector that read nothing fails (api2 answered for no lot; a DOB copy with no permit).
"""
import asyncio
import datetime as dt
import importlib.util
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


def _read(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


fl = _load("_follows_places", "modules", "follows.py")
TODAY = dt.date(2026, 12, 2)
HOME = {"lat": 40.6782, "lng": -73.9442, "radius": "0.5", "name": "Home"}


def test_a_building_is_followed_by_its_lot():
    f = fl.clean("place_building", "3012340001", {"bin": "3123456", "owner": "x"})
    assert f["target"] == "3012340001" and f["params"] == {"bin": "3123456"}, "only the BIN is kept, to link the page"
    assert fl.clean("place_building", "3012340001.0", {"bin": "3000000"})["params"] == {}, "x000000 is no building"
    for bad in ("", "301234000", "6012340001", "3012340001; --"):
        with pytest.raises(fl.Invalid):
            fl.clean("place_building", bad)
    assert fl.match_keys("place_building", "3012340001") == {"building:3012340001"}
    assert fl.building_url("3012340001", "3123456") == "https://databook.nyc/building/3123456"
    assert fl.building_url("3012340001", None) == "https://databook.nyc/owner/3012340001"


def test_near_keeps_its_point_private_and_its_choices_few():
    f = fl.clean("near", "42", dict(HOME, radius="1.0", extra="no"))
    assert f["target"] == "42" and f["params"] == {"lat": 40.6782, "lng": -73.9442, "radius": "1", "name": "Home"}
    assert fl.near_label(f["params"]) == "Within 1 mile of Home"
    assert fl.clean("near", "42", {"lat": 40.7, "lng": -73.9})["params"]["radius"] == "0.5", "half a mile by default"
    for target, params in (("x", HOME), ("42", {}), ("42", dict(HOME, lat=34.05, lng=-118.24)), ("42", dict(HOME, radius="5"))):
        with pytest.raises(fl.Invalid):
            fl.clean("near", target, params)
    assert "near" in fl.SIGNED_IN_ONLY
    assert fl.match_keys("near", "42") == set(), "without its point a near follow hears nothing"
    cells = fl.match_keys("near", "42", HOME)
    assert fl.cell_of(HOME["lat"], HOME["lng"]) in cells and 2 <= len(cells) <= 9
    assert len(fl.match_keys("near", "42", dict(HOME, radius="1"))) > len(cells)


def _ev(event, lat, lng, **facts):
    return {"event": event, "facts": {"lat": lat, "lng": lng, **facts}}


def test_near_hears_quiet_streams_inside_its_radius_only():
    f = {"kind": "near", "params": HOME, "options": {}}
    close, far = (40.6800, -73.9442), (40.7000, -73.9442)          # ~0.12 mi and ~1.5 mi north
    assert fl.wants(f, _ev("capital_phase", *close))
    assert not fl.wants(f, _ev("capital_phase", *far))
    assert fl.wants(f, _ev("dob_permit", *close, kind="nb")) and fl.wants(f, _ev("dob_permit", *close, kind="dm"))
    assert not fl.wants(f, _ev("dob_permit", *close, kind="alt")), "alterations are a busy stream"
    assert not fl.wants(f, _ev("capital_spend", *close)), "spending is progress, never near news"
    assert not fl.wants(f, _ev("capital_forecast", *close, days=30)) and fl.wants(f, _ev("capital_forecast", *close, days=120))
    assert not fl.wants(f, _ev("capital_new", *close, rollup=True)), "a district's roll-up has no point of its own"
    assert not fl.wants(f, {"event": "capital_new", "facts": {}}), "no point, no near"
    assert not fl.wants(dict(f, options={"near_new_buildings": False}), _ev("dob_permit", *close, kind="nb"))
    assert fl.miles_between(40.6782, -73.9442, 40.6927, -73.9442) == pytest.approx(1.0, abs=0.01)


def test_near_updates_and_welcome_lines_go_through_the_distance():
    follows = [{"id": 1, "kind": "near", "target": "42", "label": "Within ½ mile of Home", "params": HOME, "options": {},
                "confirmed_at": dt.datetime(2026, 11, 1)}]
    cell = fl.cell_of(*_ev("x", 40.6800, -73.9442)["facts"].values())
    events = [{"id": i, "event": "dob_permit", "scope": [cell], "facts": {"kind": "nb", "lat": lat, "lng": -73.9442},
               "sentence": "s", "record_url": None, "source_url": None, "occurred_on": None, "created_at": dt.datetime(2026, 12, 1)}
              for i, lat in ((10, 40.6800), (11, 40.6899))]          # the second is in a cell it hears, ~0.8 mi away
    assert [u["id"] for u in fl.updates_for(follows, events)] == [10]
    rows = [dict(e, news=True) for e in events]
    assert len(fl.lately("near", HOME, rows)) == 1
    src = _read("api", "routers", "follows.py")
    assert src.count('fl.match_keys(f["kind"], f["target"], f["params"])') == 2
    assert src.count('fl.match_keys(row["kind"], row["target"], _params(row["params"]))') == 2


def _hpd(vid, day, cls="C", desc="NO HEAT"):
    return {"ViolationID": vid, "InspectionDate": day, "Class": cls, "NOVDescription": desc}


def test_a_lot_baselines_then_hears_new_recent_records_once():
    rows = {"hpd_violations": [_hpd(1, "2015-02-04"), _hpd(2, "2026-11-20")], "hpd_vacate_orders": [],
            "housing_litigations": [{"LitigationID": 7, "CaseOpenDate": "2025-08-07", "CaseType": "CONH",
                                     "Respondent": "SOME LANDLORD LLC"}]}
    ev, state = fl.building_events(None, rows, "2028520033", "27 Example Street, Bronx", "2012345", TODAY)
    assert ev == [] and state["hpd_violations"] == ["1", "2"], "the first look is the baseline"
    rows["hpd_violations"] += [_hpd(3, "2026-11-28"), _hpd(4, "2026-11-29", "A", "PAINT"), _hpd(5, "2025-01-02")]
    rows["housing_litigations"].append({"LitigationID": 8, "CaseOpenDate": "2026-11-30", "CaseType": "Heat and Hot Water",
                                        "Respondent": "SOME LANDLORD LLC"})
    ev, state2 = fl.building_events(state, rows, "2028520033", "27 Example Street, Bronx", "2012345", TODAY)
    got = {e["event"]: e for e in ev}
    assert set(got) == {"hpd_violation_c", "hpd_violation", "hpd_litigation"}, "old record 5 is history, not news"
    assert got["hpd_violation_c"]["sentence"] == ("27 Example Street, Bronx: an HPD violation, class C (immediately "
                                                  "hazardous): NO HEAT (inspected November 28, 2026).")
    assert "LANDLORD" not in got["hpd_litigation"]["sentence"], "never a respondent's name"
    assert got["hpd_violation_c"]["scope"] == ["building:2028520033"]
    assert got["hpd_violation_c"]["record_url"] == "https://databook.nyc/building/2012345"
    assert fl.building_events(state2, rows, "2028520033", "a", None, TODAY)[0] == [], "each record once"
    f = {"kind": "place_building", "options": {}}
    assert fl.wants(f, got["hpd_violation_c"]) and not fl.wants(f, got["hpd_violation"]), "class A/B/I is off by default"


def test_a_lot_not_read_keeps_what_it_saw_and_many_new_records_are_one_line():
    prev = {"hpd_violations": ["1"], "housing_litigations": ["7"]}
    rows = {"hpd_violations": [_hpd(i, "2026-11-25") for i in range(1, 9)]}
    ev, state = fl.building_events(prev, rows, "2028520033", "27 Example Street, Bronx", None, TODAY)
    assert state["housing_litigations"] == ["7"], "a table api2 did not answer for keeps its state"
    assert len(ev) == 1 and ev[0]["facts"]["rollup"] and ev[0]["facts"]["count"] == 7
    assert ev[0]["sentence"] == "27 Example Street, Bronx: 7 new class C (immediately hazardous) HPD violations."


def test_a_permit_reaches_its_lot_and_its_cell():
    r = {"job": "B00012345", "kind": "nb", "job_type": "New Building", "first_day": "2026-11-20", "house_no": "12",
         "street_name": "EXAMPLE STREET", "bbl": "3012340001", "bin": "3123456", "latitude": 40.68, "longitude": -73.95, "net": 24.0}
    e = fl.permit_event(r)
    assert e["scope"] == ["building:3012340001", fl.cell_of(40.68, -73.95)] and e["dedupe"] == "dob_permit|B00012345"
    assert e["sentence"] == ("DOB issued the first permit for a new building at 12 Example Street, adding 24 homes "
                             "(November 20, 2026; job B00012345).")
    alt = fl.permit_event(dict(r, kind="alt", net=500.0))
    assert "homes" not in alt["sentence"], "an alteration's homes are DOB's form entries, never stated"
    assert fl.permit_event(dict(r, kind=None)) is None
    assert fl.wants({"kind": "place_building", "options": {}}, e)


class BConn:
    def __init__(self):
        self.events, self.ran, self.state = {}, set(), {}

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
        elif "'building'" in sql:
            self.state[a[0]] = a[1]

    async def fetchval(self, sql, *a):
        if "kind = 'detector'" in sql:
            return 1 if a[0] in self.ran else None
        if sql == fl.INSERT_EVENT_SQL:
            if a[8] in self.events:
                return None
            self.events[a[8]] = {"event": a[0], "news": a[7]}
            return len(self.events)

    async def fetch(self, sql, *a):
        if "kind = 'place_building'" in sql:
            return [{"target": "2028520033", "label": "27 Example Street, Bronx", "bin": None}]
        if "kind = 'building'" in sql:
            import json
            return [{"target": k, "state": json.loads(v)} for k, v in self.state.items()]
        return []


def test_the_building_detector_baselines_then_writes_news():
    d = _load("_bfe_bld", "build_follow_events.py")
    d.fl = fl
    conn = BConn()
    got = {"hpd_violations": [_hpd(1, "2026-11-01")], "hpd_vacate_orders": [], "housing_litigations": []}

    async def fetch(bbl):
        return got
    res = asyncio.run(d.buildings(conn, TODAY, fetch))
    assert res["buildings_read"] == 1 and res["building_events"] == 0
    got["hpd_violations"].append(_hpd(2, "2026-11-30"))
    res = asyncio.run(d.buildings(conn, TODAY, fetch))
    assert res["building_events"] == 1 and conn.events["building|2028520033|hpd_violations|2"]["news"] is True

    async def down(bbl):
        return {t: None for t, *_ in fl.BUILDING_TABLES}
    with pytest.raises(d._Rollback, match="answered for none"):
        asyncio.run(d.buildings(conn, TODAY, down))


def test_the_permits_detector_fails_on_an_empty_window():
    d = _load("_bfe_perm", "build_follow_events.py")
    d.fl = fl
    with pytest.raises(d._Rollback, match="no first permit"):
        asyncio.run(d.permits(BConn(), lambda followed: ([], "2026-11-27")))
    src = _read("api", "build_follow_events.py")
    assert "unnest(string_split(?, chr(10)))" in src, "the followed lots reach DuckDB as one string (CLAUDE.md)"


def test_an_update_carries_its_point_only_when_the_detector_stored_one_in_the_city():
    """The Feed's map (WORKSPACE-PLAN §2) pins only updates with a stored point; one outside the city's
    box, or none, is an update with no place."""
    assert fl.event_point({"facts": {"lat": 40.712345678, "lng": -73.98765432}}) == {"lat": 40.71235, "lng": -73.98765}
    assert fl.event_point({"facts": {"lat": "40.7", "lng": "-73.9"}}) == {"lat": 40.7, "lng": -73.9}
    for facts in ({}, {"lat": None, "lng": -73.9}, {"lat": 0, "lng": 0}, {"lat": 42.6, "lng": -73.75}, {"lat": "x", "lng": "y"}):
        assert fl.event_point({"facts": facts}) is None, facts
    assert fl.event_point({}) is None


# ── a school (§6c; Phase 5) ─────────────────────────────────────────────────────────────────────────────────

CAMPUS = [{"dbn": "15K146", "code": "K146", "name": "P.S. 146", "lat": 40.68, "lng": -73.99},
          {"dbn": "15K497", "code": "K497", "name": "M.S. 497", "lat": 40.68, "lng": -73.99}]


def _sca(**kw):
    r = {"bldg": "K146", "description": "FY26 ROOF REPLACEMENT", "dsf": "DSF0001", "phase": "Construction",
         "status": "PNS", "planned_end": "PNS", "budget": "PNS"}
    return r | kw


def test_a_school_is_its_dbn_and_keeps_only_its_pages_address():
    f = fl.clean("school", " 15k146 ", {"code": "k146", "slug": "P.S. 146!", "x": 1})
    assert f["target"] == "15K146" and f["params"] == {"code": "K146", "slug": "ps146"}
    with pytest.raises(fl.Invalid):
        fl.clean("school", "K146", {})
    assert fl.clean("school", "15K146", {"code": "nope"})["params"] == {}
    assert fl.match_keys("school", "15K146") == {"school:15K146"}


def test_sca_first_look_is_a_baseline_then_each_change_is_news_and_codes_are_never_compared():
    rows = [_sca(), _sca(description="FY24 BATHROOMS", status="In-Progress", planned_end="6/30/2026", budget="100000")]
    ev, st = fl.sca_events(None, rows, "K146", CAMPUS)
    assert ev == [] and len(st["phases"]) == 2
    later = [_sca(status="In-Progress", planned_end="FTK"),                       # started; a code is not a date
             _sca(description="FY24 BATHROOMS", status="Complete", planned_end="12/31/2026", budget="104000"),
             _sca(description="FY27 BOILER", dsf="DSF0009")]                       # a new project
    ev, st2 = fl.sca_events(st, later, "K146", CAMPUS)
    kinds = sorted(e["event"] for e in ev)
    assert kinds == ["sca_later", "sca_phase", "sca_phase", "sca_project"], kinds   # budget +4%: not news
    for e in ev:
        assert e["scope"][:2] == ["school:15K146", "school:15K497"], "a campus: every school there hears it"
        assert e["sentence"].startswith("P.S. 146 and M.S. 497: ")
        assert e["facts"]["lat"] == 40.68 and e["scope"][-1].startswith("cell:")
        assert e["record_url"].endswith("/s/K146-p-s-146")
    assert any("was completed" in e["sentence"] for e in ev) and any("184 days later" in e["sentence"] for e in ev)
    assert len({e["dedupe"] for e in ev}) == len(ev)
    assert fl.sca_events(st2, later, "K146", CAMPUS)[0] == [], "the same rows again: nothing"
    bigger = [r | ({"budget": "130000"} if r["description"] == "FY24 BATHROOMS" else {}) for r in later]
    ev, _ = fl.sca_events(st2, bigger, "K146", CAMPUS)
    assert [e["event"] for e in ev] == ["sca_budget"] and "$104,000 to $130,000" in ev[0]["sentence"]


def test_a_cafeteria_inspection_is_one_event_a_day_stated_never_graded():
    today = dt.date(2026, 12, 3)
    old = [{"date": "2026-03-01T00:00:00", "code": "", "description": ""}]
    ev, st = fl.cafeteria_events(None, old, "3011110001", CAMPUS, today)
    assert ev == [] and st == {"days": ["2026-03-01"]}
    rows = old + [{"date": "11/20/2026", "code": "04L", "description": "Evidence of mice"},
                  {"date": "11/20/2026", "code": "08A", "description": "Not vermin proof"},
                  {"date": "11/25/2026", "code": None, "description": None},
                  {"date": "2026-08-01", "code": "", "description": ""}]                 # first seen, but too old
    ev, st = fl.cafeteria_events(st, rows, "3011110001", CAMPUS, today)
    assert [e["sentence"] for e in ev] == [
        "P.S. 146 and M.S. 497: the Health Department inspected the school cafeteria on November 20, 2026; 2 violations recorded, including “Evidence of mice”.",
        "P.S. 146 and M.S. 497: the Health Department inspected the school cafeteria on November 25, 2026; no violations recorded."]
    assert all(e["event"] == "cafeteria" and e["occurred_on"] for e in ev)
    assert fl.cafeteria_events(st, rows, "3011110001", CAMPUS, today)[0] == []


def test_the_school_detector_reads_a_campus_and_survives_an_unreadable_cafeteria_table():
    reg = [{"dbn": "15K146", "code": "K146", "name": "P.S. 146", "bldg": "K146", "bbl": "3011110001", "lat": 40.68, "lng": -73.99},
           {"dbn": "15K497", "code": "K497", "name": "M.S. 497", "bldg": "K146", "bbl": "3011110001", "lat": 40.68, "lng": -73.99}]
    states, written = {}, []

    class Tx:
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False

    class Conn:
        def transaction(self): return Tx()
        async def fetch(self, sql, *a):
            if "FROM school_register" in sql:
                return reg
            if "scacapitalprojectschedules" in sql:
                assert a[0] == ["K146"]
                return [_sca()]
            if "dohmhinspections" in sql:
                raise RuntimeError('relation "dohmhinspections" does not exist')
            if "follow_state" in sql:
                return [{"target": t, "state": s} for (k, t), s in states.items() if k == a[0]]
            raise AssertionError(sql)
        async def execute(self, sql, *a):
            if "follow_state" in sql:
                states[(a[0], a[1])] = json.loads(a[2])
                written.append(a[0])

    async def no_insert(conn, events, news=True):
        return len(events)

    d = _load("_bfe_sch", "build_follow_events.py")
    d.fl = fl
    orig = d._insert
    d._insert = no_insert
    try:
        out = asyncio.run(d.schools(Conn(), dt.date(2026, 12, 3)))
    finally:
        d._insert = orig
    assert out["schools_followed"] == 2 and out["school_buildings"] == 1 and out["sca_phases_read"] == 1
    assert out["cafeteria_rows_read"] is None, "the cafeteria table unreadable is reported, not a failure"
    assert written == ["sca_building"] and out["school_events"] == 0


# ── a facility (§6d; Phase 5) ───────────────────────────────────────────────────────────────────────────────

FAC = {"lat": 40.70001, "lng": -73.95001, "bbl": "3012340001"}


def test_a_facility_keeps_only_its_public_point_and_lot_and_hears_its_building_and_cells():
    f = fl.clean("facility", "abc123def456", {"lat": "40.70001", "lng": "-73.95001", "bbl": "3012340001.0", "name": "x"})
    assert f["target"] == "abc123def456" and f["params"] == FAC
    assert fl.clean("facility", "abc123def456", {"lat": 0, "lng": 0})["params"] == {}
    with pytest.raises(fl.Invalid):
        fl.clean("facility", "a'b", {})
    keys = fl.match_keys("facility", "abc123def456", FAC)
    assert {"facility:abc123def456", "building:3012340001"} <= keys and any(k.startswith("cell:") for k in keys)


def test_a_facility_hears_capital_work_at_it_its_own_lots_permits_and_never_a_neighbours():
    f = {"kind": "facility", "params": FAC, "options": {}}
    at = {"event": "capital_phase", "facts": {"lat": 40.7005, "lng": -73.95}}            # ~55 m
    far = {"event": "capital_phase", "facts": {"lat": 40.7030, "lng": -73.95}}           # ~330 m
    assert fl.wants(f, at) and not fl.wants(f, far)
    assert fl.wants(f, {"event": "dob_permit", "facts": {"bbl": "3012340001", "kind": "alt"}})
    assert not fl.wants(f, {"event": "dob_permit", "facts": {"bbl": "3012340002", "kind": "nb"}}), "next door"
    assert fl.wants(f, {"event": "hpd_violation_c", "facts": {}}) and not fl.wants(f, {"event": "hpd_violation", "facts": {}})
    assert not fl.wants({**f, "options": {"facility_capital": False}}, at)
    assert fl.wants(f, {"event": "facility_changed", "facts": {}})


def test_a_facility_record_baselines_then_states_each_change_and_never_says_closed():
    row = {"facname": "BROOKLYN PUBLIC LIBRARY - DEKALB", "factype": "PUBLIC LIBRARY", "opname": "Brooklyn Public Library",
           "overagency": "NYC Department of Cultural Affairs", "capacity": None}
    ev, st = fl.facility_events(None, row, "u1", "Dekalb Library", TODAY)
    assert ev == [] and st["opname"] == "Brooklyn Public Library"
    ev, st = fl.facility_events(st, row | {"opname": "NYC Parks", "capacity": "120"}, "u1", "Dekalb Library", TODAY)
    assert [e["sentence"] for e in ev] == [
        "Dekalb Library: City Planning's Facilities Database now gives who runs it as NYC Parks (it was Brooklyn Public Library).",
        "Dekalb Library: City Planning's Facilities Database now gives its capacity as 120."]
    ev, st2 = fl.facility_events(st, None, "u1", "Dekalb Library", TODAY)
    assert [e["event"] for e in ev] == ["facility_unlisted"] and "closed" not in ev[0]["sentence"].split(":")[0]
    assert "no longer lists" in ev[0]["sentence"]
    assert fl.facility_events(st2, None, "u1", "Dekalb Library", TODAY)[0] == [], "said once"
    ev, _ = fl.facility_events(st2, row, "u1", "Dekalb Library", TODAY)
    assert [e["facts"]["field"] for e in ev] == ["listed"]
    assert fl.facility_label("PS 321 WILLIAM PENN") == "PS 321 William Penn"


def test_the_facility_detector_refuses_an_empty_database():
    d = _load("_bfe_fac", "build_follow_events.py")
    d.fl = fl

    class Conn:
        async def fetch(self, sql, *a):
            return [{"target": "u1", "label": "Dekalb Library"}] if "FROM follow" in sql else []
        async def fetchval(self, sql, *a):
            return False
    with pytest.raises(d._Rollback):
        asyncio.run(d.facilities(Conn(), TODAY))


# ── who runs a facility (round 2, owner 2026-12-04 item 6) ─────────────────────────────────────────────────────
def test_a_facility_hears_its_operators_new_or_re_amounted_contracts_through_one_option():
    f = {"kind": "facility", "params": FAC, "options": {}}
    new = {"event": "vendor_contract_new", "facts": {"vendor": "111", "contract_id": "CT1-1"}}
    amended = {"event": "amount_changed", "facts": {"vendor": "111", "contract_id": "CT1-1", "value": 2, "was": 1}}
    assert fl.wants(f, new) and fl.wants(f, amended)
    assert not fl.wants({**f, "options": {"facility_operator": False}}, new)
    for ev in ("paid", "ending_soon"):
        assert not fl.wants(f, {"event": ev, "facts": {"vendor": "111"}}), f"{ev} is a vendor follow's news, not the facility's"
    assert fl.OPTION_ON["facility"]["facility_operator"] is True


def test_the_vendor_detector_watches_followed_facilities_operators_and_tags_their_events():
    d = _load("_bfe_operators", "build_follow_events.py")
    d.fl = fl
    assert "optype, '') <> 'Public'" in d.facility_operators_sql(), "a City-run facility's operator is an agency, never a vendor"
    assert "m.nm = lower(trim(d.opname))" in d.facility_operators_sql(), "the unique-name map, never a fuzzy fold"
    old = fl.vendor_state([], None)
    state_rows, inserted = [{"target": "111", "state": json.dumps(old)}], []

    class Conn:
        async def fetchval(self, sql, *a):
            return True

        async def fetch(self, sql, *a):
            if sql == d.FOLLOWED_VENDORS_SQL:
                return []
            if sql == d.facility_operators_sql():
                return [{"uid": "u2", "vendor_id": "111"}, {"uid": "u1", "vendor_id": "111"}]
            if "follow_state" in sql:
                return state_rows
            if "AS sid" in sql:
                return [{"sid": "111", "name": "CAMBA INC"}]
            if "vendor_id = ANY" in sql:
                return [{"nm": "camba inc", "vendor_id": "111"}]
            return [{"contract_id": "CT1-1", "contract_title": "Shelter services", "agency": "DHS", "current_amount": 5.0,
                     "award_amount": 5.0, "end_date": "06/30/2030", "registration_date": "11/20/2026", "nm": "camba inc"}]

        async def execute(self, sql, *a):
            return None

    async def paid(conn, ids):
        return {}

    async def insert(conn, events, news=False):
        inserted.extend(events)
        return len(events)
    d._paid, d._insert = paid, insert
    out = asyncio.run(d.vendors(Conn(), TODAY))
    assert out["vendors_followed"] == 0 and out["facility_operators"] == 1
    [e] = [e for e in inserted if e["event"] == "vendor_contract_new"]
    assert e["scope"] == ["vendor:111", "facility:u1", "facility:u2"]
    assert set(e["scope"]) & fl.match_keys("facility", "u1", {})
