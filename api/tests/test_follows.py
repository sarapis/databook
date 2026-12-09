"""Following (docs/FOLLOWING-PLAN.md §5): modules/follows.py, routers/follows.py, build_follow_events.py.

Pinned, each a class of mistake:
  - PRIVATE: a follower's address and list number never reach an event row, a log line, the MCP
    (every table REVOKEd and checked), or anyone else's view; a stop forgets the address AND the
    list number; the keys are FOLLOW_SECRET's, not Turnstile's;
  - a list position hears its own agency's certifications (and the list's own news), never
    another agency's; the margin and the "past mine" choice hold; the sentence says how far a
    certification went, never "you were reached";
  - a detector's first run is a baseline nobody is emailed; a follower is never sent an event
    from before they followed, nor one twice; a weekly digest goes on Mondays only, once a day;
  - every literal route is declared before a route with a parameter (#1194).
"""
import asyncio
import datetime as dt
import importlib.util
import json
import os
import re
from decimal import Decimal

import pytest

import routers.follows as r

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = os.path.join(ROOT, "api")


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, *path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


fl = _load("_follows", "modules", "follows.py")
SECRET = "f" * 40
KEY = fl.hash_key(SECRET)
NOW = dt.datetime(2026, 11, 9, 12, 0, tzinfo=dt.timezone.utc)
MONDAY, TUESDAY = dt.date(2026, 11, 9), dt.date(2026, 11, 10)


def _read(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


# ── what a follow is ─────────────────────────────────────────────────────────

def test_a_list_position_keeps_the_fraction_and_snaps_its_margin():
    f = fl.clean("list_position", "8518|70467|72", {"list_no": "142.5", "margin": 7}, {"near": False})
    assert f["target"] == "8518|70467|72"
    assert f["params"] == {"list_no": 142.5, "margin": fl.DEFAULT_MARGIN}, "a split tie (142.5) is a list number"
    assert f["options"] == {"near": False, "past": True, "expiring": True}
    assert fl.clean("list_position", "300|70112|", {"list_no": 3})["target"] == "0300|70112|*", "no agency = any agency"


@pytest.mark.parametrize("kind,target,params,options", [
    ("list_position", "8518|70467|72", {"list_no": "abc"}, {}),
    ("list_position", "8518|70467|72", {"list_no": 0}, {}),
    ("list_position", "8518|70467", {"list_no": 3}, {}),
    ("title", "ABCDEFG", {}, {}),
    ("title", "70467", {}, {"exam_window": False, "list_established": False, "certified": False, "postings_open": False}),
    ("vendor", "x", {}, {}),
])
def test_what_is_not_a_follow_is_refused_with_a_sentence(kind, target, params, options):
    with pytest.raises(fl.Invalid):
        fl.clean(kind, target, params, options)


def test_an_agency_follower_hears_its_agency_and_the_whole_list_never_another_agency():
    cert = fl.certified_event({"cert_issue_no": "92546", "exam_key": "8518", "title_code": "70467",
                               "agency_code": "72", "certified": dt.date(2026, 10, 30), "reached": Decimal("140.5")},
                              "CAPTAIN (CORRECTION)", "Department of Correction")
    other = {**cert, "scope": ["title:70467", "list:8518|70467", "list:8518|70467|57"]}
    est = fl.established_event({"exam_key": "8518", "title_code": "70467", "established": dt.date(2022, 9, 21), "names": 255})
    mine = fl.match_keys("list_position", "8518|70467|72")
    anyone = fl.match_keys("list_position", "8518|70467|*")
    title = fl.match_keys("title", "70467")
    assert mine & set(cert["scope"]) and mine & set(est["scope"]) and not mine & set(other["scope"])
    assert anyone & set(cert["scope"]) and anyone & set(other["scope"]) and anyone & set(est["scope"])
    assert title & set(cert["scope"]) and title & set(est["scope"])


def _lp(no, margin=25, **opts):
    return {"kind": "list_position", "params": {"list_no": no, "margin": margin},
            "options": {"near": True, "past": True, "expiring": True, **opts}}


def _cert(reached):
    return {"event": "certified", "facts": {"reached": reached}}


def test_the_margin_and_the_past_choice_decide_who_hears_a_certification():
    assert not fl.wants(_lp(142), _cert(100)), "42 away is outside a 25 margin"
    assert fl.wants(_lp(142), _cert(120))
    assert fl.wants(_lp(142), _cert(150))
    assert not fl.wants(_lp(142, near=False), _cert(120))
    assert not fl.wants(_lp(142, past=False), _cert(150))
    assert fl.wants(_lp(142), {"event": "list_established", "facts": {}})
    assert not fl.wants(_lp(142, expiring=False), {"event": "list_expiring", "facts": {}})
    assert not fl.wants({"kind": "title", "options": {"certified": False}}, _cert(5))


def test_the_personal_line_says_how_far_it_went_never_that_you_were_reached():
    assert fl.personal_line(_lp(142.5), _cert(Decimal("150"))) == "Your list number is 142.5; this certification reached 150, past it."
    assert fl.personal_line(_lp(142), _cert(130)) == "Your list number is 142; this certification reached 130, 12 short of it."
    # The list's 12-month high beside it, only where it says more than this certification (owner, 2026-12-03).
    year = {"event": "certified", "facts": {"reached": 130, "high_12m": Decimal("161")}}
    assert fl.personal_line(_lp(142), year) == ("Your list number is 142; this certification reached 130, 12 short of it. "
                                                "The highest number certified from this list in the last 12 months is 161.")
    assert fl.personal_line(_lp(142), {"event": "certified", "facts": {"reached": 130, "high_12m": 130}}).endswith("12 short of it.")
    src_sql = _read("api", "build_follow_events.py")
    assert "RANGE BETWEEN INTERVAL '365 days' PRECEDING AND CURRENT ROW) AS high_12m" in src_sql
    e = fl.certified_event({"cert_issue_no": "1", "exam_key": "8518", "title_code": "70467", "agency_code": "72",
                            "certified": None, "reached": 130, "high_12m": 161}, "CAPTAIN", "NYPD")
    assert e["facts"]["high_12m"] == 161
    said = [fl.personal_line(_lp(n), _cert(r)) for n in (5, 142, 142.5) for r in (1, 130, 142, 150)]
    src = "\n".join([s or "" for s in said] + [_read("app", "resources", "views", "emails", f) for f in
                                                ("follow-digest.blade.php", "follow-digest-text.blade.php")]
                    + [_read("app", "resources", "views", "sub", "list-track.blade.php").split("--}}", 1)[1]])
    for bad in ("you were reached", "you have been reached", "your turn", "you will be called"):
        assert bad not in src.lower(), bad


def test_no_event_carries_a_list_number_or_an_address():
    cert = fl.certified_event({"cert_issue_no": "1", "exam_key": "8518", "title_code": "70467", "agency_code": "72",
                               "certified": dt.date(2026, 10, 30), "reached": 140}, "X", "Y")
    assert set(cert["facts"]) == {"exam_key", "title_code", "agency_code", "agency", "cert_issue_no", "certified", "reached", "high_12m", "title"}, \
        "high_12m is the list's public figure (any agency), never a follower's number"
    cols = re.search(r"CREATE TABLE IF NOT EXISTS follow_event \((.*?)\);", fl.DDL, re.S).group(1)
    for private in ("email", "list_no", "person", "follow_id"):
        assert private not in cols, private


# ── detectors' pure halves ───────────────────────────────────────────────────

def test_a_title_baseline_is_never_news_and_a_new_window_is():
    cur = {"next_exam_open": "2027-03-01", "next_exam_close": "2027-03-23", "open_postings": 2}
    assert fl.title_events(None, cur, "10026", "ADMINISTRATIVE STAFF ANALYST") == []
    evs = fl.title_events({"next_exam_open": None, "open_postings": 0}, cur, "10026", "ADMINISTRATIVE STAFF ANALYST")
    assert [e["event"] for e in evs] == ["exam_window"], "postings are their own detector now (J2)"
    assert evs[0]["sentence"] == ("Administrative Staff Analyst: an application window opens March 1, 2027 "
                                  "and closes March 23, 2027.")
    assert fl.title_events(cur, cur, "10026", "X") == [], "nothing changed, nothing said"


def test_a_certification_prints_a_split_tie_as_the_list_does():
    e = fl.certified_event({"cert_issue_no": "92546", "exam_key": "05524", "title_code": "31121", "agency_code": "57",
                            "certified": dt.date(2026, 10, 30), "reached": Decimal("6.100")}, "X", None)
    assert e["sentence"].endswith("up to list number 6.1.") and "agency 57" in e["sentence"]
    assert e["dedupe"] == "certified|92546|05524|31121|57"


def test_an_expiry_notice_is_inside_ninety_days_and_again_after_an_extension():
    row = {"exam_key": "8518", "title_code": "70467", "latest_expiry": dt.date(2027, 1, 20)}
    assert fl.expiring_event(row, dt.date(2026, 10, 1)) is None
    a = fl.expiring_event(row, dt.date(2026, 11, 9))
    b = fl.expiring_event({**row, "latest_expiry": dt.date(2027, 2, 1)}, dt.date(2026, 11, 9))
    assert a and b and a["dedupe"] != b["dedupe"]
    assert fl.expiring_event({**row, "latest_expiry": dt.date(2026, 11, 1)}, dt.date(2026, 11, 9)) is None


def test_list_outcomes_keeps_the_fraction_and_the_rollup_floors_it():
    lo = _read("api", "build_list_outcomes.py")
    assert '"reached": _number(r.get("reached"))' in lo and "reached numeric" in lo
    assert "floor(max(reached))::int" in _read("api", "build_title_rollups.py")


# ── delivery ─────────────────────────────────────────────────────────────────

def _follow(**kw):
    return {"id": 7, "kind": "list_position", "target": "8518|70467|72", "label": "Captain", "delivery": "digest",
            "options": {"near": True, "past": True, "expiring": True}, "params": {"list_no": 142, "margin": 25},
            "email": "r@example.org", "email_hash": "h" * 64, "confirmed_at": NOW - dt.timedelta(days=3),
            "cadence": "weekly", "last_digest_at": None, **kw}


def _event(i, reached, created=NOW - dt.timedelta(days=1), agency="72"):
    return {"id": i, "event": "certified", "scope": ["title:70467", "list:8518|70467", f"list:8518|70467|{agency}"],
            "facts": {"reached": reached}, "sentence": f"s{i}", "record_url": "u", "source_url": "s",
            "occurred_on": dt.date(2026, 10, 30), "created_at": created}


def test_due_sends_each_new_wanted_event_once_and_nothing_from_before_the_follow():
    events = [_event(1, 130), _event(2, 150), _event(3, 50), _event(4, 150, agency="57"),
              _event(5, 150, created=NOW - dt.timedelta(days=9))]
    [reader] = r.due_items([_follow()], events, {(7, 2)}, "digest", MONDAY, KEY)
    [f] = reader["follows"]
    assert [e["id"] for e in f["events"]] == [1], "2 was sent, 3 is too far, 4 another agency, 5 before the follow"
    assert f["events"][0]["personal"] == "Your list number is 142; this certification reached 130, 12 short of it."
    assert reader["manage"]["sig"] == fl.manage_sig(KEY, "h" * 64) and f["unsub_sig"] == fl.unsub_sig(KEY, 7)


def test_a_weekly_digest_goes_on_monday_once_and_a_daily_one_any_day():
    ev = [_event(1, 130)]
    assert r.due_items([_follow()], ev, set(), "digest", TUESDAY, KEY) == []
    assert r.due_items([_follow(cadence="daily")], ev, set(), "digest", TUESDAY, KEY)
    assert r.due_items([_follow(last_digest_at=NOW)], ev, set(), "digest", MONDAY, KEY) == []
    assert r.due_items([_follow(delivery="immediate")], ev, set(), "immediate", TUESDAY, KEY), "right away is any day"


def test_a_stop_forgets_the_address_and_the_list_number():
    assert "email = ''" in fl.UNSUB_SQL and "params = '{}'::jsonb" in fl.UNSUB_SQL and "email_hash = ''" in fl.UNSUB_SQL
    assert "unsubscribed_at IS NOT NULL" in fl.PURGE_DELIVERY_SQL


def test_the_keys_are_follow_secrets_never_turnstiles():
    src = _read("api", "modules", "follows.py")
    assert 'os.environ.get("FOLLOW_SECRET"' in src and "TURNSTILE" not in src
    assert fl.hash_key("") is None and fl.hash_key("a") != fl.hash_key("b")
    assert fl.manage_ok(KEY, "h" * 64, fl.manage_sig(KEY, "h" * 64)) and not fl.manage_ok(KEY, "g" * 64, fl.manage_sig(KEY, "h" * 64))
    assert not fl.unsub_ok(None, 7, "x" * 32)
    assert "FOLLOW_SECRET: ${FOLLOW_SECRET:-}" in _read("docker-compose.yml")


# ── privacy, as title_follow pins it ─────────────────────────────────────────

def test_every_table_is_revoked_from_the_mcp_and_checked():
    src = _read("api", "modules", "follows.py")
    assert set(fl.TABLES) == set(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", fl.DDL))
    assert "await mcpprivate.revoke(conn, TABLES)" in src     # the one REVOKE-and-prove step (test_mcpprivate.py)


def test_the_router_and_the_detector_are_the_only_readers():
    readers = set()
    pat = re.compile(r"\b(?:FROM|JOIN|INTO|UPDATE)\s+(?:follow|follow_event|follow_delivery|follow_reader|follow_state)\b")
    for base, _, files in os.walk(API):
        if "tests" in base:
            continue
        for f in files:
            if f.endswith(".py") and pat.search(open(os.path.join(base, f), encoding="utf-8").read()):
                readers.add(f)
    assert readers == {"follows.py", "build_follow_events.py"}, readers
    assert "follow_event" not in _read("api", "mcp_server.py")


def test_no_log_line_names_an_address_or_a_list_number():
    for p in (("api", "routers", "follows.py"), ("api", "build_follow_events.py")):
        for line in re.findall(r"logger\.\w+\((.*)\)", _read(*p)):
            assert "email" not in line.lower() and "list_no" not in line, line


def test_every_machine_route_needs_the_key_and_nothing_private_is_cached():
    src = _read("api", "routers", "follows.py")
    for path in ("/follows/email", "/follows/confirm", "/follows/peek", "/follows/unsubscribe", "/follows/manage",
                 "/restricted/follows/due", "/restricted/follows/sent", "/restricted/follows/stats",
                 "/restricted/follows/attach", "/restricted/follows/without-account",
                 "/restricted/follows/project-post", "/restricted/follows/project-grant", "/restricted/follows/project-stop",
                 "/restricted/follows/project-leave", "/restricted/follows/member-follows",
                 "/restricted/follows/project-followers"):
        body = src[src.index(f'"{path}"'):]
        body = body[:body.index("\n@router") if "\n@router" in body else len(body)]
        assert "await require_editor(request)" in body, path
    oce = [m for m in re.findall(r'@router\.\w+\("([^"]+)"', src) if m.startswith("/oce/")]
    assert oce == ["/oce/follows/feed", "/oce/follows/solicitations-feed", "/oce/follows/popular", "/oce/follows/council-find",
                   "/oce/follows/list-agencies"], \
        "only public facts sit under the edge cache"
    pop = src[src.index('"/oce/follows/popular"'):]
    pop = pop[:pop.index("\n@router")]
    assert "HAVING count(*) >= $1" in pop and "fl.POPULAR_MIN" in pop and "email" not in pop, "counts only, never a small group"
    for path in [p for p in oce if p != "/oce/follows/popular"]:
        body = src[src.index(f'"{path}"'):]
        body = body[:body.index("\n@router") if "\n@router" in body else len(body)]
        assert "email" not in body and "FROM follow " not in body and "list_no" not in body, path


def test_literal_routes_come_before_parameter_routes():
    paths = [(sorted(rt.methods)[0], rt.path) for rt in r.router.routes]
    for i, (m, p) in enumerate(paths):
        if "{" in p:
            prefix = p[:p.index("{")]
            later = [q for mm, q in paths[i + 1:] if mm == m and q.startswith(prefix) and "{" not in q]
            assert not later, f"{m} {p} would take {later}"


# ── the detector job ─────────────────────────────────────────────────────────

POSTING = {"job_id": "712345", "title_code": "10026", "org_id": "170010012", "agency": "DEPT OF TRANSPORTATION",
           "posted": dt.date(2026, 11, 20), "post_until": dt.date(2027, 1, 19), "positions": 3,
           "first_seen": dt.date(2026, 11, 25), "business_title": "Fleet Analyst", "salary_from": Decimal("65000"),
           "salary_to": Decimal("80000"), "salary_frequency": "Annual", "full_time": "F", "title": "ANALYST",
           "agency_name": "Department of Transportation"}


class DConn:
    """A fake database for build_follow_events: just what the detectors read and write."""

    def __init__(self, ran=(), state=None):
        self.ran, self.state, self.events, self.sql = set(ran), dict(state or {}), {}, []
        self.postings_age, self.postings = 1, [POSTING]

    def transaction(self):
        class T:
            async def __aenter__(s):
                return s

            async def __aexit__(s, *exc):
                return False
        return T()

    async def execute(self, sql, *a):
        self.sql.append(sql)
        if sql.startswith("UPDATE follow_event f SET facts"):
            for d, h in zip(*a):
                if d in self.events and "high_12m" not in self.events[d]["facts"]:
                    self.events[d]["facts"]["high_12m"] = h
        if sql.startswith("INSERT INTO follow_state") and "'detector'" in sql:
            self.ran.add(a[0])
        elif sql.startswith("INSERT INTO follow_state"):
            self.state[a[0]] = json.loads(a[1])

    async def fetchval(self, sql, *a):
        if "FROM follow_state WHERE kind = 'detector'" in sql:
            return 1 if a[0] in self.ran else None
        if sql == fl.INSERT_EVENT_SQL:
            if a[8] in self.events:
                return None
            self.events[a[8]] = {"event": a[0], "news": a[7], "facts": json.loads(a[2])}
            return len(self.events)
        if "job_posting_seen" in sql and "max(last_seen)" in sql:
            return self.postings_age
        if "job_posting_seen" in sql:
            return True                                    # the table exists and holds postings
        if "FROM council_bills" in sql or "FROM council_hearings" in sql:
            return True                                    # the Council copy holds bills and hearings (none lately)
        return None

    async def fetch(self, sql, *a):
        if sql.startswith("SELECT dedupe, facts ? 'high_12m'"):
            return [{"dedupe": k, "has_high": "high_12m" in v.get("facts", {})}
                    for k, v in self.events.items() if v["event"] == "certified"]
        if sql.startswith("SELECT title_code, title, next_exam_open"):
            return [{"title_code": "10026", "title": "ANALYST", "next_exam_open": dt.date(2027, 3, 1),
                     "next_exam_close": None, "open_postings": 0}]
        if "FROM follow_state WHERE kind = 'title'" in sql:
            return [{"target": k, "state": json.dumps(v)} for k, v in self.state.items()]
        if "FROM list_certification c" in sql:
            return [{"cert_issue_no": "1", "exam_key": "8518", "title_code": "70467", "agency_code": "72",
                     "certified": dt.date(2026, 10, 30), "reached": Decimal("140"), "agency_name": "DOC", "title": "CAPTAIN"}]
        if "SELECT dedupe FROM follow_event" in sql:
            return [{"dedupe": k} for k, v in self.events.items() if v["event"] == "certified"]
        if 'FROM solicitations' in sql:
            return [{"EPIN": "85626P0007", "Procurement Name": "Cloud hosting", "wegov-org-name": "OTI",
                     "Procurement Method": "RFP", "Industry": "", "RFx Status": "Planned", "Due Date": ""}]
        if "SELECT dedupe FROM follow_event WHERE event IN" in sql:
            return [{"dedupe": k} for k, v in self.events.items() if v["event"].startswith("solicitation")]
        if "FROM job_posting_seen p" in sql:
            return self.postings
        if "SELECT DISTINCT period FROM capital_project_history" in sql:
            return [{"period": "202605"}, {"period": "202601"}]
        if "FROM capital_project_history h WHERE h.source = 'dashboard' AND h.period = $1" in sql:
            return [{"agency_key": "841", "fms_id": "HB1070", "phase": "Design" if a[0] == "202601" else "Construction",
                     "forecast_completion": "06/30/2027", "budget_usd": 1e6, "spend_usd": 0.0}]
        if "FROM title_list" in sql:
            return [{"title_code": "70467", "exam_no": "8518", "established": dt.date(2022, 9, 21),
                     "latest_expiry": dt.date(2030, 1, 1), "names": 255, "title": "CAPTAIN"}]
        return []


@pytest.fixture
def det(monkeypatch):
    d = _load("_bfe", "build_follow_events.py")
    monkeypatch.setattr(d, "fl", fl)                  # conftest's `modules` is a MagicMock
    monkeypatch.setattr(d, "examschedule", _load("_es", "modules", "examschedule.py"))
    monkeypatch.setattr(d, "ch", _load("_ch", "modules", "councilhearings.py"))
    monkeypatch.setattr(d, "contractgrain", _load("_cg", "modules", "contractgrain.py"))

    async def ensure(conn):
        return True
    monkeypatch.setattr(fl, "ensure", ensure)
    # The DOB NOW copy is not here: one new building, as the copy would give it.
    monkeypatch.setattr(d, "_read_permits", lambda followed: ([{
        "job": "B00012345", "kind": "nb", "job_type": "New Building", "first_day": "2026-11-20", "house_no": "12",
        "street_name": "EXAMPLE STREET", "bbl": "3012340001", "bin": "3123456", "latitude": 40.68, "longitude": -73.95,
        "net": 24.0}], "2026-11-27"))
    return d


def test_the_first_run_is_a_baseline_and_the_next_one_is_news(det):
    conn = DConn()
    res = asyncio.run(det.build(conn, apply=True, today=MONDAY))
    assert res["status"] == "ok" and res["titles_baseline"] and res["lists_baseline"]
    assert {v["news"] for v in conn.events.values()} == {False}, "history goes to the feeds, never to an inbox"
    conn.state["10026"]["next_exam_open"] = "2026-01-01"           # the window moved since
    res = asyncio.run(det.build(conn, apply=True, today=MONDAY))
    assert res["title_events"] == 1 and res["certified_events"] == 0, "a certification is written once"
    assert res["solicitation_events"] == 0 and res["contracts_followed"] == 0
    assert [v["news"] for k, v in conn.events.items() if k.startswith("exam_window")] == [True]


def test_a_certification_stored_before_the_12_month_high_gains_it_once(det):
    conn = DConn()
    asyncio.run(det.build(conn, apply=True, today=MONDAY))
    certs = [k for k, v in conn.events.items() if v["event"] == "certified"]
    assert certs
    for k in certs:                                    # as stored before 12-03
        conn.events[k]["facts"].pop("high_12m")
    res = asyncio.run(det.build(conn, apply=True, today=MONDAY))
    assert res["certified_events"] == 0 and res["certified_high_backfilled"] == len(certs)
    assert all("high_12m" in conn.events[k]["facts"] for k in certs)
    res = asyncio.run(det.build(conn, apply=True, today=MONDAY))
    assert res["certified_high_backfilled"] == 0, "once filled, never again"


def test_a_dry_run_writes_nothing(det):
    conn = DConn()
    res = asyncio.run(det.build(conn, apply=False, today=MONDAY))
    assert res["status"] == "dry-run"
    src = _read("api", "build_follow_events.py")
    body = src[src.index("async def build("):]
    assert body.index("if not apply:\n                await fl.ensure(conn)") > body.index("async with conn.transaction():"), \
        "a dry run's DDL is inside the rolled-back transaction"


def test_one_failing_detector_never_stops_the_others(det):
    # Review 12-02: the postings detector raised (its history stopped) and rolled back every
    # detector's events, so no follow email went at all. Each runs in its own savepoint now.
    class Stale(DConn):
        pass
    conn = Stale()
    conn.postings_age = 40
    res = asyncio.run(det.build(conn, apply=True, today=MONDAY))
    assert res["status"] == "fail" and res["failed"] == ["postings"] and "40 days ago" in res["error"]
    assert res.get("titles_read") == 1 and res.get("certifications_read") == 1, "the others still ran"
    assert conn.ran >= {"titles", "lists", "solicitations"} and "postings" not in conn.ran, \
        "a failed detector's run is not recorded, so its next run is still its baseline"


def test_a_detector_that_read_nothing_fails(det):
    class Empty(DConn):
        async def fetch(self, sql, *a):
            return []
    res = asyncio.run(det.build(Empty(), apply=True, today=MONDAY))
    assert res["status"] == "fail" and "read 0" in res["error"]


def test_title_follows_move_in_once_keeping_their_confirm_link():
    src = _read("api", "routers", "follows.py")
    body = src[src.index("async def migrate_title_follows"):src.index("async def _label")]
    assert "NOT EXISTS (SELECT 1 FROM follow f WHERE f.legacy_title_follow_id = t.id)" in body
    assert "r[\"confirm_hash\"]" in body, "a link already emailed still confirms"


# ── Phase 2: contracts and solicitation searches ─────────────────────────────

def test_a_search_has_one_spelling_and_matches_like_the_list_page():
    a = fl.clean("search", "", {"q": "  Cloud   Hosting ", "method": "RFP"})
    b = fl.clean("search", "", {"q": "cloud hosting", "method": "rfp"})
    assert a["target"] == b["target"] and a["params"] == {"q": "Cloud Hosting", "method": "RFP"}
    with pytest.raises(fl.Invalid):
        fl.clean("search", "", {"q": "  "})
    p = a["params"]
    assert fl.search_matches(p, {"name": "Cloud-hosting services for DOITT", "method": "rfp"})
    assert not fl.search_matches(p, {"name": "Cloud hosting", "method": "Competitive Sealed Bid"})
    assert not fl.search_matches(p, {"name": "Crowd hosting", "method": "RFP"})
    assert fl.match_keys("search", a["target"]) == {"solicitations"}
    assert fl.search_label(p) == 'Solicitations: "Cloud Hosting" · RFP'


def test_a_solicitation_is_news_once_when_it_appears_and_once_when_released():
    row = {"EPIN": "85626P0007", "Procurement Name": "Cloud hosting", "wegov-org-name": "OTI", "Procurement Method": "RFP",
           "RFx Status": "Released", "Due Date": "9/18/2026 2:00:00 PM"}
    evs = fl.solicitation_events(row)
    assert [e["event"] for e in evs] == ["solicitation_new", "solicitation_released"]
    assert evs[1]["sentence"] == "OTI: Cloud hosting (RFP) is open for responses, responses due September 18, 2026."
    assert {e["dedupe"] for e in evs} == {"solicitation_new|85626P0007", "solicitation_released|85626P0007"}
    assert fl.solicitation_events({**row, "EPIN": ""}) == []
    follow = {"kind": "search", "params": {"q": "cloud"}, "options": {"solicitation_new": False, "solicitation_released": True}}
    assert not fl.wants(follow, evs[0]) and fl.wants(follow, evs[1])


def test_a_contract_hears_its_amendment_and_extension_and_six_months_ahead():
    cur = fl.contract_state({"current_amount": 250000.0, "award_amount": 100000.0, "end_date": "06/30/2027"})
    assert cur == {"value": 250000.0, "end": "2027-06-30"}
    assert fl.contract_state({"current_amount": None, "award_amount": 5.0, "end_date": "2027-06-30"}) == {"value": 5.0, "end": None}
    today = dt.date(2026, 11, 9)
    assert fl.contract_events(None, cur, "CT1-858-1", "Cloud", today) == [], "first look: a baseline"
    evs = fl.contract_events({"value": 100000.0, "end": "2026-12-31"}, cur, "CT1-858-1", "Cloud", today)
    assert [e["event"] for e in evs] == ["amount_changed", "end_changed"]
    assert evs[0]["sentence"] == "Cloud: the registered amount is now $250,000 (it was $100,000)."
    soon = fl.contract_events(None, {"value": 1.0, "end": "2027-03-01"}, "CT1-858-1", "Cloud", today)
    assert [e["event"] for e in soon] == ["ending_soon"]
    assert fl.contract_id(" ct1-858-20268800001 ") == "CT1-858-20268800001"
    with pytest.raises(fl.Invalid):
        fl.contract_id("x';--")


def test_contracts_are_read_through_the_contract_grain_never_the_amendment_rows():
    for p in (("api", "build_follow_events.py"), ("api", "routers", "follows.py")):
        src = _read(*p)
        assert "FROM contracts" not in src, p
        assert "contractgrain.current_sql(" in src, p


def test_a_contract_hears_when_the_city_pays_more_and_only_then():
    today = dt.date(2026, 11, 9)
    row = {"current_amount": 250000.0, "award_amount": 100000.0, "end_date": "06/30/2028"}
    before = fl.contract_state(row)                                   # followed before payments were
    first = fl.contract_state(row, 1000.0, "2026-10-15")
    assert first == {"value": 250000.0, "end": "2028-06-30", "paid": 1000.0, "last_payment": "2026-10-15", "master": False}
    assert fl.contract_events(before, first, "CT1-1", "Cloud", today) == [], "the first paid figure is a baseline"
    more = fl.contract_state(row, 1500.5, "2026-11-02")
    [ev] = fl.contract_events(first, more, "CT1-1", "Cloud", today)
    assert ev["event"] == "paid" and ev["dedupe"] == "paid|CT1-1|1500.5"
    assert ev["sentence"] == "Cloud: the City has now paid $1,500 on it, up $500. The latest payment is dated November 2, 2026."
    assert "registered" not in ev["sentence"], "paid is never called the registered amount"
    assert fl.contract_events(more, first, "CT1-1", "Cloud", today) == [], "a fall (a correction) is not a payment"
    assert fl.contract_events(more, fl.contract_state(row), "CT1-1", "Cloud", today) == [], "unknown is not $0"
    m = fl.contract_events(fl.contract_state(row, 10.0, None, master=True), fl.contract_state(row, 30.0, None, master=True),
                           "MMA1-1", "Laptops", today)
    assert m[0]["sentence"] == "Laptops: Checkbook NYC now reports $30 spent to date on this master agreement, up $20."
    assert fl.wants({"kind": "contract", "options": {}}, ev), "an older follow (no paid option saved) hears it"
    assert not fl.wants({"kind": "contract", "options": {"paid": False}}, ev)
    assert fl.norm_contract_key("ct1-858-2026") == "CT18582026"


def test_contract_payments_are_city_payments_and_a_masters_are_checkbooks():
    src = _read("api", "build_follow_events.py")
    assert "FROM contract_spend" in src, "the contract page's own paid figure (City payments only)"
    assert "checkbook_master_spent" in src and "checkbook_masters " not in src
    assert "contractkind.is_master(" in src
    assert "read_parquet" not in src and "check_amount" not in src, "never re-sum the lake here (spendgrain)"
    # The panel's options are the kinds file's (G1, test_follow_kinds.py), rendered by the one component.
    assert "FollowKinds::options($kind)" in _read("app", "resources", "views", "components", "db", "follow.blade.php")
    assert "<x-db.follow" in _read("app", "resources", "views", "sub", "follow-panel.blade.php")


def test_the_detector_reads_only_followed_contracts():
    src = _read("api", "build_follow_events.py")
    assert "kind = 'contract' AND confirmed_at IS NOT NULL" in src and "unsubscribed_at IS NULL" in src


def test_a_solicitation_first_seen_released_is_one_line_not_two():
    f = {**_follow(kind="search", target="x", params={"q": "cloud"}, options={}), "delivery": "immediate"}
    facts = {"epin": "85626P0002", "name": "Cloud hosting renewal", "method": "RFP"}
    ev = [{"id": 2, "event": "solicitation_released", "scope": ["solicitations"], "facts": facts, "sentence": "open",
           "record_url": "u", "source_url": "s", "occurred_on": None, "created_at": NOW - dt.timedelta(hours=1)},
          {"id": 1, "event": "solicitation_new", "scope": ["solicitations"], "facts": facts, "sentence": "new",
           "record_url": "u", "source_url": "s", "occurred_on": None, "created_at": NOW - dt.timedelta(hours=1)}]
    [reader] = r.due_items([f], ev, set(), "immediate", MONDAY, KEY)
    assert [e["sentence"] for e in reader["follows"][0]["events"]] == ["open"]
    assert r.due_items([f], ev, {(7, 2)}, "immediate", MONDAY, KEY) == [], "nor its twin on the next run"


# ── review 2026-11-09 ────────────────────────────────────────────────────────

def test_a_moved_request_keeps_its_resend_age_so_the_purge_spares_its_fresh_link():
    src = _read("api", "routers", "follows.py")
    body = src[src.index("async def migrate_title_follows"):src.index("async def _label")]
    assert "coalesce(t.reissued_at, t.created_at) AS created_at" in body
    assert not os.path.exists(os.path.join(ROOT, "app", "app", "Console", "Commands", "TitlesReissueConfirmations.php")), \
        "the re-send command wrote title_follow, which nothing reads after the move"


def test_stop_all_forgets_every_follow_of_the_address_and_the_reader_row():
    assert "WHERE email_hash = $1 AND email_hash <> ''" in fl.STOP_ALL_SQL and "params = '{}'::jsonb" in fl.STOP_ALL_SQL
    assert "DELETE FROM follow_reader" in fl.PURGE_READER_SQL
    src = _read("api", "routers", "follows.py")
    body = src[src.index('"/follows/stop-all"'):]
    body = body[:body.index("\n@router")]
    assert "fl.manage_ok(" in body and "await require_editor(request)" in body and "fl.PURGE_READER_SQL" in body
    unsub = src[src.index('"/follows/unsubscribe"'):]
    assert "fl.PURGE_READER_SQL" in unsub[:unsub.index("\n@router")]


def test_one_spelling_of_an_exam_number_for_follows_and_events():
    es = _load("_es2", "modules", "examschedule.py")
    for raw in ("300", "8518", "05524", "M-123", " 4519 "):
        assert fl.exam_key(raw) == es.exam_key(raw), raw
    assert "lpad(trim(exam_no)" not in _read("api", "routers", "follows.py")


def test_a_bad_margin_is_the_default_never_a_500():
    assert fl.clean("list_position", "8518|70467|72", {"list_no": 5, "margin": "lots"})["params"]["margin"] == fl.DEFAULT_MARGIN


def test_a_contract_changing_back_is_news_again():
    a = fl.contract_events({"value": 1.0, "end": None}, {"value": 2.0, "end": None}, "CT1-1", "X", dt.date(2026, 11, 9))
    b = fl.contract_events({"value": 1.0, "end": None}, {"value": 2.0, "end": None}, "CT1-1", "X", dt.date(2026, 12, 9))
    assert a[0]["dedupe"] != b[0]["dedupe"]


def test_a_search_follow_cannot_be_changed_into_another_search():
    src = _read("api", "routers", "follows.py")
    assert 'new_params = {} if row["kind"] in fl.WORD_SEARCH_KINDS' in src
    assert set(fl.WORD_SEARCH_KINDS) == {"search", "council_topic", "notices"}


# ── Phase 3: the signed-in side ──────────────────────────────────────────────

def test_updates_are_a_readers_own_wanted_events_since_each_follow_newest_first():
    f1 = _follow(id=7)                                          # list position 142, agency 72, confirmed 3 days ago
    f2 = {**_follow(id=8, kind="title", target="70467", options={}, params={}), "confirmed_at": NOW - dt.timedelta(hours=2)}
    events = [_event(1, 130), _event(2, 50), _event(3, 150, created=NOW - dt.timedelta(hours=1)),
              _event(4, 130, created=NOW - dt.timedelta(days=5))]
    got = [u for u in fl.updates_for([f1, f2], events) if not u["before"]]
    assert [(u["id"], u["follow_id"]) for u in got] == [(3, 7), (3, 8), (1, 7)], \
        "2 is outside the margin; 4 predates both; the title follow (2h old) sees only 3"
    assert got[0]["personal"] == "Your list number is 142; this certification reached 150, past it." and got[1]["personal"] is None


def test_a_new_follow_brings_its_last_30_days_marked_before_and_never_new():
    """Owner, 2026-12-03: a new follow shows its recent history at once, not after the next morning's run."""
    f = {**_follow(id=8, kind="title", target="70467", options={}, params={}), "confirmed_at": NOW - dt.timedelta(hours=2)}
    events = [_event(1, 130, created=NOW - dt.timedelta(hours=1)), _event(2, 130, created=NOW - dt.timedelta(days=5)),
              _event(3, 130, created=NOW - dt.timedelta(days=fl.HISTORY_DAYS + 1))]
    got = fl.updates_for([f], events)
    assert [(u["id"], u["before"]) for u in got] == [(1, False), (2, True)], "5 days back comes; 31 days back does not"
    assert r._is_new(got[0], None) and not r._is_new(got[1], None), "history is never counted as new"
    src = _read("api", "routers", "follows.py")
    assert "- dt.timedelta(days=fl.HISTORY_DAYS)" in src, "the query reads back far enough to find it"


def test_the_updates_routes_are_the_readers_own_and_mark_seen_only_when_asked():
    src = _read("api", "routers", "follows.py")
    for path in ('"/follows/mine/updates"', '"/follows/mine/unseen"'):
        body = src[src.index(path):]
        body = body[:body.index("\n@router")]
        assert "await _person(request)" in body and "fl.email_hash(key, person.email)" in body, path
    upd = src[src.index('"/follows/mine/updates"'):]
    upd = upd[:upd.index("\n@router")]
    assert "if mark_seen and not getattr(request.state, \"viewing_as\", False):" in upd and "last_seen_at = now()" in upd
    assert "WHERE (email_hash = $1 OR person_id = $2) AND email_hash <> ''" in r.MY_FOLLOWS_SQL
    assert "ADD COLUMN IF NOT EXISTS last_seen_at" in fl.DDL


# ── /admin/people's followers (admin only) ───────────────────────────────────

def _frow(h, email, at, confirmed=None, stopped=None, person=None, label="", kind="title", target="70467"):
    return {"email_hash": h, "email": email, "person_id": person, "kind": kind, "target": target, "label": label,
            "created_at": at, "confirmed_at": confirmed, "unsubscribed_at": stopped}


def test_followers_group_by_address_and_count_each_status():
    t = lambda d: NOW - dt.timedelta(days=d)
    rows = [  # newest first, as FOLLOWERS_SQL orders them
        _frow("a", "New@Example.com", t(0), label="Oiler"),
        _frow("b", "b@example.com", t(1), confirmed=t(1), person=7, label="Firefighter"),
        _frow("a", "new@example.com", t(2), confirmed=t(2), label=""),
        _frow("a", "new@example.com", t(5), confirmed=t(5), stopped=t(3), label="Clerk"),
    ]
    out = fl.followers(rows)
    assert [e["email"] for e in out] == ["New@Example.com", "b@example.com"], "newest address first, newest spelling"
    a = out[0]
    assert (a["active"], a["waiting"], a["stopped"]) == (1, 1, 1)
    assert a["person_id"] is None and out[1]["person_id"] == 7
    assert a["first_at"] == t(5).isoformat() and a["last_at"] == t(0).isoformat()
    assert [f["status"] for f in a["follows"]] == ["waiting", "active", "stopped"]
    assert a["follows"][1]["label"] == "title 70467", "an unlabelled follow still says what it is"


def test_followers_show_at_most_the_newest_follows_of_one_address():
    rows = [_frow("a", "a@x.org", NOW - dt.timedelta(minutes=i), confirmed=NOW) for i in range(fl.MAX_FOLLOWS_SHOWN + 5)]
    e = fl.followers(rows)[0]
    assert e["active"] == fl.MAX_FOLLOWS_SHOWN + 5, "every follow is counted"
    assert len(e["follows"]) == fl.MAX_FOLLOWS_SHOWN, "only the newest are listed"


def test_the_followers_endpoint_needs_a_signed_in_admin_and_is_never_cached():
    src = _read("api", "routers", "follows.py")
    body = src[src.index("async def admin_followers"):src.index("# ── public: feeds")]
    assert '@router.get("/restricted/follows/followers"' in src, "under /restricted, never the edge-cached /oce/"
    assert 'await gate(request, "admin")' in body and "if person is None" in body, \
        "addresses are personal data: the machine key alone must not read them"
    assert "headers=NO_STORE" in body


def test_a_projects_export_is_its_email_followers_for_its_project_admin_only():
    """D5, owner 2026-12-03: the export reads follows (subscriptions became `project` follows in #1574), only the
    followers who get email, and only for that project's Project admin (the app adds the admin's switch)."""
    src = _read("api", "routers", "follows.py")
    body = src[src.index("async def project_export"):]
    body = body[:body.index("\n@router")]
    assert '@router.get("/restricted/follows/project-export"' in src, "under /restricted, never the edge-cached /oce/"
    assert 'await gate(request, "person")' in body and "if person is None" in body
    assert 'ps.project_access(person, project)["project_admin"]' in body
    assert "headers=NO_STORE" in body
    sql = src[src.index("PROJECT_EXPORT_SQL = "):src.index("@router.get(\"/restricted/follows/project-export\"")]
    for must in ("kind = 'project'", "confirmed_at IS NOT NULL", "unsubscribed_at IS NULL", "delivery <> 'none'"):
        assert must in sql, must


# ── 2026-11-25 walkthrough: readable titles, what was chosen, what happened lately ──

@pytest.mark.parametrize("raw,readable", [
    ("SUPERVISOR'S HELPER", "Supervisor's Helper"),                 # str.title() made it "Supervisor'S"
    ("STEAM FITTER'S HELPER", "Steam Fitter's Helper"),
    ("EMERGENCY MEDICAL SPECIALIST-EMT", "Emergency Medical Specialist-EMT"),
    ("COMMISSIONER OF CHILDREN'S SERVICES", "Commissioner of Children's Services"),
    ("DIRECTOR, NYC MAYOR'S OFFICE OF THE ARTS", "Director, NYC Mayor's Office of the Arts"),
    ("COMPUTER SYSTEMS MANAGER II", "Computer Systems Manager II"),
    ("CLERICAL AIDE (DC37)", "Clerical Aide (DC37)"),
    ("PROJECT PLANNER (MA)", "Project Planner (MA)"),
    ("IT PROJECT MANAGER", "IT Project Manager"),
    ("OF COUNSEL", "Of Counsel"),                                    # a first word is never lower case
    ("Police Officer", "Police Officer"),                            # mixed case is the source's own
])
def test_a_title_reads_as_words_keeping_apostrophes_and_acronyms(raw, readable):
    assert fl._readable(raw) == readable


def test_the_emails_list_only_the_changes_a_follow_chose():
    assert fl.chosen("title", {"certified": False, "postings_open": False}) == [
        "An exam's application window is announced", "A new eligible list is established"]
    assert fl.chosen("title", {}) == [l for _, l in fl.OPTIONS["title"]], "an option not named is on (fl.clean's default)"
    assert fl.chosen("nothing", {}) == []


def test_lately_is_the_newest_few_baseline_included_and_a_search_only_its_matches():
    def ev(i, event, on, news=True, facts=None):
        return {"id": i, "event": event, "facts": json.dumps(facts or {}), "sentence": f"s{i}", "record_url": "r", "source_url": "s",
                "occurred_on": on, "created_at": NOW, "news": news}
    rows = [ev(1, "certified", dt.date(2026, 11, 2), news=False), ev(2, "certified", None), ev(3, "x", dt.date(2026, 1, 1)),
            ev(4, "y", dt.date(2025, 12, 1))]
    out = fl.lately("title", {}, rows)
    assert [(e["sentence"], e["on"], e["news"]) for e in out] == [("s1", "2026-11-02", False), ("s2", "2026-11-09", True), ("s3", "2026-01-01", True)], \
        "a baseline row is context; an event with no day of its own is dated the day it was seen"
    sol = [ev(5, "solicitation_new", None, facts={"name": "Cloud hosting"}), ev(6, "solicitation_new", None, facts={"name": "Snow removal"})]
    assert [e["sentence"] for e in fl.lately("search", {"q": "cloud"}, sol)] == ["s5"]
    assert "scope && $1::text[]" in fl.LATELY_SQL and "news" not in fl.LATELY_SQL.split("WHERE")[1], "baseline rows are not filtered out"


def test_the_feeds_list_news_never_a_detectors_first_run():
    src = _read("api", "routers", "follows.py")
    for path in ("/oce/follows/feed", "/oce/follows/solicitations-feed"):
        body = src[src.index(f'"{path}"'):]
        body = body[:body.index("\n@router")]
        assert " AND news " in body, path


def test_the_welcome_payload_is_sent_once_and_only_to_the_app():
    src = _read("api", "routers", "follows.py")
    body = src[src.index('"/follows/confirm"'):]
    body = body[:body.index("\n@router")]
    assert "if first and key:" in body and '"email": row["email"]' in body, "the address goes back only on the first confirm"
    assert "await require_editor(request)" in body


def test_relabelling_replaces_only_a_leading_old_spelling_and_is_idempotent():
    pair = (fl._old_readable("PLUMBER'S HELPER"), fl._readable("PLUMBER'S HELPER"))
    assert pair == ("Plumber'S Helper", "Plumber's Helper")
    assert fl.relabelled("Plumber'S Helper, exam 5105 list", pair) == "Plumber's Helper, exam 5105 list"
    assert fl.relabelled("Plumber's Helper, exam 5105 list", pair) is None, "already respelled: untouched"
    assert fl.relabelled("Cloud hosting (CT1-858-20268800001)", pair) is None
    assert fl.relabelled("Police Officer", ("Police Officer", "Police Officer")) is None
