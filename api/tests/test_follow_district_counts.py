"""A district's week in counts (docs/FOLLOWING-EXPANSION-PLAN.md §6, §6a; Phase 6).

Pinned, each a class of mistake:
  - busy streams are ONE line a week per district, never single events, written once per district and week;
  - the week is the last FULL week that ended a few days ago (the City publishes behind), never this one;
  - the count uses the district tab's own filter over the tab's own copy (`opendata.where_duck`), so the line and
    the page count the same rows ("302" matches the copy's '2' and '02' in Brooklyn, never another borough's 2);
  - a stream whose copy is missing or lacks the type's filter columns is LEFT OUT, never said as 0; no stream read
    means no event;
  - 311 is never copied (owner, 2026-12-03): it is counted LIVE, one Socrata count per district or place, with the
    tab's own SoQL filter or `within_circle`; a failed count leaves 311 out, never 0;
  - a borough, a police precinct and a ZIP code can be followed (count line only); an invented one cannot;
  - a copy whose newest row does not reach the week's Friday has not published that week: LEFT OUT, never 0 (NYPD
    publishes quarterly; until 12-05 a precinct's line said "0 NYPD complaints reported" every week since 10-01);
  - a quarterly stream is its own line once per district and quarter, for its newest FULL quarter;
  - a restaurant inspection is one restaurant on one day, never a violation row; a rodent inspection is an Initial or
    Compliance visit, never baiting or a clean-up (owner, 2026-12-04: rodents, evictions, restaurants join the lines).
"""
import asyncio
import datetime as dt
import importlib.util
import json
import os

import pytest

duckdb = pytest.importorskip("duckdb")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = os.path.join(ROOT, "api")


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, *path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


fl = _load("_follows_counts", "modules", "follows.py")
od = _load("_opendata_counts", "modules", "opendata.py")
TODAY = dt.date(2026, 12, 3)            # a Thursday
WEEK = dt.date(2026, 11, 23)
FRESH = lambda key, today: "2099-12-31"          # a live source published past every week (its own test below)


def test_the_week_is_the_last_full_week_that_ended_days_ago():
    assert fl.count_week(TODAY) == WEEK
    assert fl.count_week(dt.date(2026, 12, 2)) == WEEK, "Wednesday: Sunday the 29th is three days back"
    assert fl.count_week(dt.date(2026, 12, 1)) == dt.date(2026, 11, 16), "Tuesday: last week is not in yet"
    assert all(fl.count_week(TODAY + dt.timedelta(days=i)).weekday() == 0 for i in range(7))


def test_service_districts_are_followable_for_their_count_line():
    assert fl.clean("place_district", "BB:3")["target"] == "bb:3"
    assert fl.clean("place_district", "pp:061")["target"] == "pp:61"
    assert fl.clean("place_district", "zipcode:11385")["target"] == "zipcode:11385"
    for bad in ("bb:7", "pp:0", "pp:500", "zipcode:1138", "fb:12", "x"):
        with pytest.raises(fl.Invalid):
            fl.clean("place_district", bad)
    assert fl.district_label("bb:3") == "Brooklyn" and fl.district_label("pp:61") == "Police Precinct 61"
    assert fl.district_label("zipcode:11385") == "ZIP code 11385"
    assert fl.district_url("pp:61").endswith("/d/pp-61_police-precinct-61")
    assert fl.feed_key("district:pp:61") == "district:pp:61"


def test_the_line_says_what_was_read_and_nothing_else():
    e = fl.district_counts_event("cd:302", WEEK, [("hpd-violations", 312, 48), ("dob-permits", 1, None)])
    assert e["sentence"] == ("Week of November 23, 2026 in Brooklyn Community District 2: 312 HPD violations "
                             "(48 class C, immediately hazardous), 1 DOB permit issued.")
    assert e["dedupe"] == "district_counts|cd:302|2026-11-23" and e["scope"] == ["district:cd:302"]
    assert e["occurred_on"] == "2026-11-29"
    fl.event_args(e, True)
    assert fl.district_counts_event("cd:302", WEEK, []) is None, "nothing read is no line, never zeros"
    f = {"kind": "place_district", "options": {}, "params": {}}
    assert fl.wants(f, e) and not fl.wants({**f, "options": {"district_counts": False}}, e)


def _offline(key, where):
    raise ConnectionError("tests never reach Socrata")


def _dw():
    dw = _load("_districtweek", "modules", "districtweek.py")
    dw.fl, dw.od = fl, od
    dw.socrata_count_live, dw.socrata_count = dw.socrata_count, _offline   # a test without a stub never hits the network
    dw.socrata_points = _offline
    return dw


def _copy(base, key, rows):
    cols = od.copy_columns(key)
    con = duckdb.connect()
    con.execute("CREATE TABLE t (" + ", ".join(f'"{c}" VARCHAR' for c in cols) + ")")
    for r in rows:
        con.execute("INSERT INTO t VALUES (" + ", ".join("?" for _ in cols) + ")", [r.get(c) for c in cols])
    con.execute(f"COPY t TO '{od.copy_file(key, base)}' (FORMAT PARQUET)")
    con.close()


def test_the_counts_use_the_tabs_own_filters_and_leave_out_a_missing_copy(tmp_path):
    base = str(tmp_path)
    hpd = [{"sid": str(i), "inspectiondate": d, "class": c, "boroid": b, "communityboard": cb}
           for i, (d, c, b, cb) in enumerate([
               ("2026-11-23T00:00:00.000", "C", "3", "2"), ("2026-11-29T00:00:00.000", "B", "3", "02"),
               ("2026-11-30T00:00:00.000", "C", "3", "2"),          # next week
               ("2026-11-24T00:00:00.000", "C", "1", "2")])]        # Manhattan's 2
    _copy(base, "hpd-violations", hpd)
    _copy(base, "nypd-complaints", [{"sid": "1", "rpt_dt": "2026-11-25T00:00:00.000", "addr_pct_cd": "61"},
                                    {"sid": "2", "rpt_dt": "2026-11-30T00:00:00.000", "addr_pct_cd": "61"}])
    with open(od.copy_state_file(base), "w") as fh:
        json.dump({"hpd-violations": {"last_success": "x"}, "nypd-complaints": {"last_success": "x"}}, fh)
    asked = []
    live = {"311-requests": 40, "evictions": 7, "restaurant-inspections": 9}

    def get(key, where):
        asked.append((key, where))
        if "11385" in where:
            raise TimeoutError("Socrata did not answer")
        return live[key]

    out, unread = _dw().count_copies(["cd:302", "pp:61", "zipcode:11385"], WEEK, base, get=get, newest=FRESH)
    assert out["cd:302"] == [("hpd-violations", 2, 1), ("311-requests", 40, None), ("evictions", 7, None),
                             ("restaurant-inspections", 9, None)]
    assert out["pp:61"] == [("nypd-complaints", 1, None), ("311-requests", 40, None)], "HPD has no precinct filter"
    assert out["zipcode:11385"] == [("hpd-violations", 0, 0)], "a copy that can answer says 0; a failed live count is left out"
    assert unread == ["dob-permits", "311-requests", "rodent-inspections", "evictions", "restaurant-inspections"]
    assert [k for k, _ in asked] == ["311-requests"] * 3 + ["evictions"] * 2 + ["restaurant-inspections"] * 2, \
        "the live streams, once per district each maps (evictions and restaurants have no precinct)"
    cd = next(w for k, w in asked if k == "311-requests" and "community_board" in w)
    assert cd.startswith("(" + od.where_clause("311-requests", "cd", "302") + ")"), "the tab's own SoQL filter"
    assert "created_date >= '2026-11-23' AND created_date < '2026-11-30'" in cd


def test_a_copy_without_the_types_filter_column_is_left_out(tmp_path):
    base = str(tmp_path)
    con = duckdb.connect()
    con.execute("COPY (SELECT '1' AS sid, '2026-11-24' AS inspectiondate, 'C' AS class, '3' AS boroid, '2' AS communityboard "
                "UNION ALL SELECT '2', '2026-11-30', 'B', '1', '5') "
                f"TO '{od.copy_file('hpd-violations', base)}' (FORMAT PARQUET)")
    con.close()
    with open(od.copy_state_file(base), "w") as fh:
        json.dump({"hpd-violations": {"last_success": "x"}}, fh)
    out, _ = _dw().count_copies(["cd:302", "zipcode:11385"], WEEK, base, get=_offline, newest=FRESH)
    assert out["cd:302"] == [("hpd-violations", 1, 1)]
    assert out["zipcode:11385"] == [], "an old copy without `zip` cannot answer a ZIP code: never 0"


def test_the_detector_writes_one_line_per_followed_district():
    d = _load("_bfe_counts3", "build_follow_events.py")
    d.fl = fl
    inserted = []

    class Conn:
        async def fetch(self, sql, *a):
            return [{"target": "cd:302"}, {"target": "pp:61"}]

        async def fetchval(self, sql, *a):
            inserted.append(a)
            return 1

    def count(targets, week):
        assert week == WEEK
        return {"cd:302": [("hpd-violations", 3, 1)], "pp:61": []}, ["dob-permits"]

    def quarter(targets):
        return {"nypd-complaints": (dt.date(2026, 7, 1), {"pp:61": (1204, 310)})}, []

    out = asyncio.run(d.districts(Conn(), TODAY, count=count, quarter=quarter))
    assert out["district_count_events"] == 2 and out["district_copies_unread"] == ["dob-permits"]
    assert out["district_quarters"] == {"nypd-complaints": "2026-07-01"}
    assert "districts" in d.DETECTORS


# ── near a place, as counts (§6b) ────────────────────────────────────────────────────────────────────────────
HOME = (40.6890, -73.9900)          # a point in Brooklyn; 0.01° of latitude is ~0.69 mile


def _pt(i, d, lat, lng, **kw):
    return {"sid": str(i), "latitude": None if lat is None else str(lat), "longitude": None if lng is None else str(lng),
            **kw, **d}


def test_the_near_line_counts_within_the_radius_and_says_the_radius():
    e = fl.near_counts_event("41", "0.5", WEEK, [("hpd-violations", 45, 6), ("311-requests", 210, None)])
    assert e["sentence"] == ("Week of November 23, 2026 within ½ mile: 45 HPD violations (6 class C, immediately "
                             "hazardous), 210 requests to 311.")
    assert e["scope"] == ["nearweek:41"] and e["dedupe"] == "near_counts|41|0.5|2026-11-23"
    assert "lat" not in e["facts"] and "lng" not in e["facts"], "the point stays in the follow's params"
    assert fl.near_counts_event("41", "0.5", WEEK, []) is None
    f = {"kind": "near", "target": "41", "options": {}, "params": {"lat": HOME[0], "lng": HOME[1], "radius": "0.5"}}
    assert "nearweek:41" in fl.match_keys("near", "41", f["params"])
    assert fl.wants(f, e)
    assert not fl.wants({**f, "options": {"near_counts": False}}, e)
    assert not fl.wants({**f, "params": {**f["params"], "radius": "1"}}, e), "another radius's line is not this one's"


def test_the_copies_are_counted_by_distance_and_311_by_socrata_within_circle(tmp_path):
    base = str(tmp_path)
    day = {"inspectiondate": "2026-11-24T00:00:00.000"}
    hpd = [_pt(1, {**day, "class": "C"}, HOME[0] + 0.001, HOME[1]),          # ~0.07 mi
           _pt(2, {**day, "class": "B"}, HOME[0] + 0.006, HOME[1]),          # ~0.41 mi: inside ½, outside ¼
           _pt(3, {**day, "class": "C"}, HOME[0] + 0.02, HOME[1]),           # ~1.4 mi
           _pt(4, {"inspectiondate": "2026-12-01T00:00:00.000", "class": "C"}, HOME[0], HOME[1])]   # next week
    _copy(base, "hpd-violations", hpd)
    # a rodent copy: only Initial and Compliance visits are inspections (bait and clean-ups are not)
    _copy(base, "rodent-inspections", [
        _pt(1, {"inspection_date": "2026-11-24", "inspection_type": "Initial", "result": "Failed for Rat Activity"}, HOME[0], HOME[1]),
        _pt(2, {"inspection_date": "2026-11-24", "inspection_type": "Treatments", "result": "Bait applied"}, HOME[0], HOME[1]),
        _pt(3, {"inspection_date": "2026-11-28", "inspection_type": "Compliance", "result": "Passed"}, HOME[0], HOME[1])])
    with open(od.copy_state_file(base), "w") as fh:
        json.dump({"hpd-violations": {"last_success": "x"}, "rodent-inspections": {"last_success": "x"}}, fh)
    places = {("41", "0.5"): (HOME[0], HOME[1], "0.5"), ("42", "0.25"): (HOME[0], HOME[1], "0.25")}
    asked, fetched = [], []

    def get(key, where):
        asked.append(where)
        return 210 if "805)" in where else 60

    def points(key, where):
        fetched.append((key, where))
        if key == "evictions":
            return [(HOME[0] + 0.006, HOME[1]), (HOME[0] + 0.001, HOME[1]), (40.80, -73.95)] + [(HOME[0], HOME[1])] * 7
        return [(HOME[0], HOME[1]), None]                  # restaurants: half without a point this week

    out, unread = _dw().count_near(places, WEEK, base, get=get, points=points, newest=FRESH)
    assert out[("41", "0.5")] == [("hpd-violations", 2, 1), ("311-requests", 210, None), ("rodent-inspections", 2, 1),
                                  ("evictions", 9, None)]
    assert out[("42", "0.25")] == [("hpd-violations", 1, 1), ("311-requests", 60, None), ("rodent-inspections", 2, 1),
                                   ("evictions", 8, None)]
    assert unread == ["dob-permits", "restaurant-inspections"], "no copy, or under 90% with a point: left out"
    assert [k for k, _ in fetched] == ["evictions", "restaurant-inspections"], "a live stream's week is fetched ONCE"
    assert fetched[0][1] == "executed_date >= '2026-11-23' AND executed_date < '2026-11-30'"
    assert asked[0].startswith("(within_circle(location, 40.68900, -73.99000, 805))"), "½ mile is 805 m"

    def down(key, where):
        raise OSError("no route")

    out, unread = _dw().count_near(places, WEEK, base, get=down, points=down, newest=FRESH)
    assert out[("41", "0.5")] == [("hpd-violations", 2, 1), ("rodent-inspections", 2, 1)]
    assert unread == ["dob-permits", "311-requests", "evictions", "restaurant-inspections"], \
        "a failed live count is left out, never 0"


def test_a_copy_whose_week_mostly_lacks_points_is_left_out(tmp_path, monkeypatch):
    base = str(tmp_path)
    # HPD with too few points this week (a copy written before it kept them): left out, never undercounted
    _copy(base, "hpd-violations", [_pt(i, {"inspectiondate": "2026-11-28T08:00:00.000", "class": "C"},
                                       *(HOME if i == 0 else (None, None))) for i in range(5)])
    with open(od.copy_state_file(base), "w") as fh:
        json.dump({"hpd-violations": {"last_success": "x"}}, fh)
    out, unread = _dw().count_near({("41", "0.5"): (HOME[0], HOME[1], "0.5")}, WEEK, base, get=lambda k, w: 1, newest=FRESH)
    assert out[("41", "0.5")] == [("311-requests", 1, None)]
    assert unread == ["hpd-violations", "dob-permits", "rodent-inspections", "evictions", "restaurant-inspections"]


def test_the_live_count_sends_credentials_only_to_socrata(monkeypatch):
    dw = _dw()
    dw.socrata_count = dw.socrata_count_live
    seen = {}

    class R:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'[{"n": "438"}]'

    def urlopen(req, timeout):
        seen["url"], seen["headers"], seen["timeout"] = req.full_url, dict(req.header_items()), timeout
        return R()

    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(od, "socrata_credentials", lambda env=None: ("token", "tok123"))
    assert dw.socrata_count("311-requests", "within_circle(location, 40.68900, -73.99000, 805)") == 438
    assert seen["url"].startswith("https://data.cityofnewyork.us/resource/erm2-nwe9.json?")
    assert "count%28%2A%29" in seen["url"] and seen["headers"].get("X-app-token") == "tok123"
    assert seen["headers"]["User-agent"] == "databook.nyc follow counts" and seen["timeout"] == dw.LIVE_TIMEOUT


def test_the_near_detector_reads_only_follows_that_asked_and_never_writes_the_point():
    d = _load("_bfe_near", "build_follow_events.py")
    d.fl = fl
    inserted = []

    class Conn:
        async def fetch(self, sql, *a):
            assert sql == d.FOLLOWED_NEAR_SQL
            return [{"target": "41", "params": json.dumps({"lat": HOME[0], "lng": HOME[1], "radius": "0.5"}), "options": "{}"},
                    {"target": "42", "params": {"lat": HOME[0], "lng": HOME[1]}, "options": {"near_counts": False}},
                    {"target": "43", "params": {}, "options": {}}]

        async def fetchval(self, sql, *a):
            inserted.append(a)
            return 1

    def count(places, week):
        assert week == WEEK and set(places) == {("41", "0.5")}
        return {("41", "0.5"): [("dob-permits", 6, None)]}, []

    out = asyncio.run(d.near_counts(Conn(), TODAY, count=count))
    assert out["near_count_events"] == 1 and out["near_followed"] == 1
    assert not any(str(HOME[0]) in str(a) for a in inserted), "the point is never written"
    assert d.DETECTORS.index("near_counts") > d.DETECTORS.index("districts")


def test_a_live_stream_stops_asking_after_two_failures_in_a_row(tmp_path):
    """Socrata down must not cost every follow its full timeout: two failures in a row and 311 is left out."""
    asked = []

    def flaky(key, where):
        asked.append(where)
        if len(asked) == 2:
            return 5                     # one success resets the run
        raise TimeoutError("Socrata did not answer")

    dw = _dw()
    targets = ["cd:302", "cd:303", "cd:304", "cd:305", "cd:306", "cd:307"]
    out, unread = dw.count_copies(targets, WEEK, str(tmp_path), get=lambda k, w: flaky(k, w) if k == "311-requests" else 1 / 0, newest=FRESH)
    assert len(asked) == 4, "fail, succeed, fail, fail: then stop"
    assert out["cd:303"] == [("311-requests", 5, None)] and "311-requests" in unread
    assert all(out[t] == [] for t in targets if t != "cd:303")

    asked.clear()
    places = {(str(i), "0.5"): (HOME[0], HOME[1], "0.5") for i in range(6)}
    out, unread = dw.count_near(places, WEEK, str(tmp_path), get=lambda k, w: asked.append(w) or 1 / 0, points=_offline, newest=FRESH)
    assert len(asked) == dw.LIVE_GIVE_UP and "311-requests" in unread


# ── round 2 (owner, 2026-12-04): NYPD's quarters, rodents, evictions, restaurants ─────────────────────────────────
def test_a_copy_that_has_not_published_the_week_is_left_out_never_0(tmp_path):
    base = str(tmp_path)
    # NYPD's newest complaint is September 30: the week of November 23 is not published, so it is unknown, not 0
    _copy(base, "nypd-complaints", [{"sid": "1", "rpt_dt": "2026-09-30T00:00:00.000", "addr_pct_cd": "61"}])
    with open(od.copy_state_file(base), "w") as fh:
        json.dump({"nypd-complaints": {"last_success": "x"}}, fh)
    out, unread = _dw().count_copies(["pp:61"], WEEK, base, get=lambda k, w: 12, newest=FRESH)
    assert out["pp:61"] == [("311-requests", 12, None)], "never '0 NYPD complaints reported'"
    assert "nypd-complaints" in unread
    # a copy that reaches the Friday counts the week (the weekend may still be thin; the City publishes behind)
    _copy(base, "nypd-complaints", [{"sid": "1", "rpt_dt": "2026-11-27T00:00:00.000", "addr_pct_cd": "61"}])
    out, _ = _dw().count_copies(["pp:61"], WEEK, base, get=lambda k, w: 12, newest=FRESH)
    assert out["pp:61"][0] == ("nypd-complaints", 1, None)


def test_the_newest_full_quarter():
    dw = _dw()
    for newest, want in [("2026-09-30", "2026-07-01"), ("2026-10-02", "2026-07-01"), ("2026-12-31", "2026-10-01"),
                         ("2026-03-30", "2025-10-01"), ("2026-01-15", "2025-10-01"), ("2026-06-30", "2026-04-01")]:
        assert dw.last_quarter(dt.date.fromisoformat(newest)).isoformat() == want, newest
    assert dw.quarter_end(dt.date(2026, 10, 1)) == dt.date(2027, 1, 1)


def test_the_quarter_is_counted_with_the_tabs_filter_and_said_once(tmp_path):
    base = str(tmp_path)
    rows = [("2026-07-02", "61", "FELONY"), ("2026-09-30", "61", "MISDEMEANOR"), ("2026-09-15", "62", "FELONY"),
            ("2026-06-30", "61", "FELONY")]          # the quarter before
    _copy(base, "nypd-complaints", [{"sid": str(i), "rpt_dt": d + "T00:00:00.000", "addr_pct_cd": p, "law_cat_cd": c,
                                     "boro_nm": "BROOKLYN"} for i, (d, p, c) in enumerate(rows)])
    with open(od.copy_state_file(base), "w") as fh:
        json.dump({"nypd-complaints": {"last_success": "x"}}, fh)
    out, unread = _dw().count_quarters(["pp:61", "bb:3", "cd:302"], base)
    q, by = out["nypd-complaints"]
    assert q == dt.date(2026, 7, 1) and unread == []
    assert by == {"pp:61": (2, 1), "bb:3": (3, 2)}, "a community district has no NYPD filter: no line"
    e = fl.district_quarter_event("pp:61", "nypd-complaints", q, 2, 1)
    assert e["sentence"] == ("NYPD's figures for July–September 2026 in Police Precinct 61: 2 NYPD complaints reported "
                             "(1 felony).")
    assert e["event"] == "district_counts" and e["scope"] == ["district:pp:61"] and e["occurred_on"] == "2026-09-30"
    assert e["dedupe"] == "district_quarter|pp:61|nypd-complaints|2026-07-01", "once per district and quarter"
    fl.event_args(e, True)
    # no copy: unread, never a line of zeros
    out, unread = _dw().count_quarters(["pp:61"], str(tmp_path / "none"))
    assert out == {} and unread == ["nypd-complaints"]


def test_a_rodent_inspection_is_a_visit_and_a_restaurant_inspection_is_a_day(tmp_path):
    base = str(tmp_path)
    _copy(base, "rodent-inspections", [
        {"sid": "1", "inspection_date": "2026-11-24", "inspection_type": "Initial", "result": "Failed for Rat Activity",
         "boro_code": "3", "community_board": "2"},
        {"sid": "2", "inspection_date": "2026-11-24", "inspection_type": "Treatments", "result": "Bait applied",
         "boro_code": "3", "community_board": "2"},
        {"sid": "3", "inspection_date": "2026-11-28", "inspection_type": "Compliance", "result": "Passed",
         "boro_code": "3", "community_board": "2"}])
    with open(od.copy_state_file(base), "w") as fh:
        json.dump({"rodent-inspections": {"last_success": "x"}}, fh)
    out, _ = _dw().count_copies(["cd:302"], WEEK, base, get=lambda k, w: 3, newest=FRESH)
    assert ("rodent-inspections", 2, 1) in out["cd:302"], "bait is not an inspection; one found rat activity"
    assert fl.count_bits([("rodent-inspections", 2, 1), ("evictions", 1, None), ("restaurant-inspections", 379, None)]) == \
        "2 rodent inspections (1 found rat activity), 1 eviction carried out, 379 restaurant inspections"
    p = od.follow_count_params("restaurant-inspections", "x")
    assert p["$select"] == "count(distinct camis || inspection_date) AS n", "inspections, not violation rows"
    assert od.follow_count_params("311-requests", "x")["$select"] == "count(*) AS n"
    pts = od.follow_points_params("restaurant-inspections", "x")
    assert pts["$group"] == "camis, inspection_date" and "max(latitude) AS lat" in pts["$select"], "one point per inspection"
    assert "$group" not in od.follow_points_params("evictions", "x")
    assert set(fl.NEAR_COUNT_STREAMS) >= {"rodent-inspections", "evictions", "restaurant-inspections"}
    assert od.copy_columns("rodent-inspections")[-2:] == ["latitude", "longitude"], "the copy keeps its point"


def test_a_future_dated_row_or_a_bait_row_never_makes_a_week_look_published(tmp_path):
    # Review 2026-12-05: the rodent copy holds "Treatments / Bait applied" rows dated 2045-08-28 (x12) and 2029-01-01.
    # A plain max() read every week as covered, while the newest inspection was 11-28: the 12-09 run would have
    # written a partial week, and its dedupe would have locked it.
    base = str(tmp_path)
    rows = [{"sid": "1", "inspection_date": "2026-11-26", "inspection_type": "Initial", "result": "Passed",
             "boro_code": "3", "community_board": "2"},
            {"sid": "2", "inspection_date": "2045-08-28", "inspection_type": "Treatments", "result": "Bait applied",
             "boro_code": "3", "community_board": "2"},
            {"sid": "3", "inspection_date": "2026-12-04", "inspection_type": "Initial", "result": "Passed",
             "boro_code": "3", "community_board": "2"},
            {"sid": "4", "inspection_date": "2026-12-02", "inspection_type": "Treatments", "result": "Bait applied",
             "boro_code": "3", "community_board": "2"}]
    _copy(base, "rodent-inspections", rows)
    with open(od.copy_state_file(base), "w") as fh:
        json.dump({"rodent-inspections": {"last_success": "x"}}, fh)
    week = dt.date(2026, 11, 30)
    # Run on 12-03: newest inspection up to today is 11-26 (12-04 is tomorrow, 2045 is the future): not published
    out, unread = _dw().count_copies(["cd:302"], week, base, get=lambda k, w: 1, newest=FRESH, today=dt.date(2026, 12, 3))
    assert "rodent-inspections" in unread and not any(k == "rodent-inspections" for k, *_ in out["cd:302"])
    # bait on 12-02 is no inspection: still not published through Friday 12-04 on 12-03
    # On 12-05 the 12-04 inspection is in: the week counts
    out, unread = _dw().count_copies(["cd:302"], week, base, get=lambda k, w: 1, newest=FRESH, today=dt.date(2026, 12, 5))
    assert ("rodent-inspections", 1, 0) in out["cd:302"] and "rodent-inspections" not in unread
    rows[2]["inspection_type"] = "Treatments"          # its only in-week row is bait: never covered by it
    _copy(base, "rodent-inspections", rows)
    _, unread = _dw().count_copies(["cd:302"], week, base, get=lambda k, w: 1, newest=FRESH, today=dt.date(2026, 12, 5))
    assert "rodent-inspections" in unread


def test_a_live_stream_not_yet_published_through_the_week_is_left_out(tmp_path):
    # Review 2026-12-05: evictions are filed after the fact. A live stream counts a week only once its source's newest
    # date (up to today) reaches the week's Friday; a failed read of that date is unread too, never 0.
    newest = {"311-requests": "2026-12-02T10:00:00.000", "evictions": "2026-11-25T00:00:00.000",
              "restaurant-inspections": "2026-11-28T00:00:00.000"}
    out, unread = _dw().count_copies(["cd:302"], WEEK, str(tmp_path), get=lambda k, w: 5,
                                     newest=lambda k, today: newest[k])
    assert [k for k, *_ in out["cd:302"]] == ["311-requests", "restaurant-inspections"]
    assert "evictions" in unread

    def down(k, today):
        raise TimeoutError("no answer")
    out, unread = _dw().count_copies(["cd:302"], WEEK, str(tmp_path), get=lambda k, w: 5, newest=down)
    assert out["cd:302"] == [] and {"311-requests", "evictions", "restaurant-inspections"} <= set(unread)
    places = {("41", "0.5"): (40.69, -73.98, "0.5")}
    out, unread = _dw().count_near(places, WEEK, str(tmp_path), get=lambda k, w: 5,
                                   points=lambda k, w: [(40.69, -73.98)] * 10, newest=lambda k, today: newest[k])
    assert "evictions" in unread and ("restaurant-inspections", 10, None) in out[("41", "0.5")]
    dw = _dw()
    asked = []
    dw._socrata = lambda key, params: asked.append(params) or [{"d": "2026-11-27T10:00:00.000"}]
    assert dw.socrata_reached("evictions", "2026-11-27", dt.date(2026, 12, 3)) == "2026-11-27T10:00:00.000"
    p = asked[0]
    assert p["$where"].endswith(">= '2026-11-27' AND executed_date < '2026-12-04'"), "a future-dated row never counts"
    assert p["$limit"] == 1 and "$order" not in p and "max(" not in p["$select"], \
        "a bounded read of one row: Socrata refuses a sort or max() over all of 311"
    dw._socrata = lambda key, params: []
    assert not dw._live_covers("evictions", WEEK, dt.date(2026, 12, 3), None), "nothing filed since Friday yet"
    tries = []

    def flaky(key, params):
        tries.append(1)
        if len(tries) < 3:
            raise TimeoutError("503")
        return [{"d": "2026-11-28T00:00:00.000"}]
    dw._socrata, dw.REACHED_BACKOFF = flaky, 0
    assert dw._live_covers("evictions", WEEK, dt.date(2026, 12, 3), None) and len(tries) == 3, "a passing 503 is retried"
    tries.clear()
    dw._socrata = lambda key, params: tries.append(1) or (_ for _ in ()).throw(TimeoutError("503"))
    assert not dw._live_covers("evictions", WEEK, dt.date(2026, 12, 3), None) and len(tries) == dw.REACHED_TRIES
    dw._socrata = lambda key, params: [{"d": "2026-11-28T00:00:00.000"}]
    assert dw._live_covers("evictions", WEEK, dt.date(2026, 12, 3), None)
