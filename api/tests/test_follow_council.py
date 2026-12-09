"""Following a Council bill or a committee (docs/FOLLOWING-EXPANSION-PLAN.md §7, Phase 6).

Pinned, each a class of mistake:
  - a bill is followed by its file ("Int 0994-2024"); a number without its year names a bill in every session
    and is refused;
  - an action is news only within COUNCIL_NEWS_DAYS of the run: the mirror's history goes back to 1997;
  - a committee hears the actions OF that committee (its hearings and votes), and the bills referred to it;
    a bill's follower hears every mapped action; "laid over" is off by default for both;
  - only Legistar's named actions are events; an unknown action is never guessed at;
  - an EMPTY council_bills (a failed reload) fails the run, never reads as "nothing happened".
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


fl = _load("_follows_council", "modules", "follows.py")
ch = _load("_councilhearings", "modules", "councilhearings.py")
TODAY = dt.date(2026, 10, 10)
HOUSING = "Committee on Housing and Buildings"
BILL = {"file": "Int 0994-2024", "name": "Tenant notices of building work.", "title": "A Local Law ...",
        "committee": HOUSING, "local_law": "2026/101", "history": [
            {"Date": "2024-07-18", "Action": "Introduced by Council", "BodyName": "City Council"},
            {"Date": "2026-10-01", "Action": "Hearing Held by Committee", "BodyName": HOUSING},
            {"Date": "2026-10-01", "Action": "Laid Over by Committee", "BodyName": HOUSING},
            {"Date": "2026-10-08", "Action": "Approved by Council", "BodyName": "City Council"},
            {"Date": "2026-10-09", "Action": "Signed Into Law by Mayor", "BodyName": "Mayor"},
            {"Date": "2026-10-09", "Action": "Printed Item Laid on Desk", "BodyName": "Legislative Documents Unit"}]}


def test_a_bill_is_its_file_with_its_year_and_a_committee_its_full_name():
    assert fl.clean("council_bill", "int. no. 994-2024-A", {})["target"] == "Int 0994-2024"
    for bad in ("994", "Int 0-2024", "Res 12-2024", "x"):
        with pytest.raises(fl.Invalid):
            fl.clean("council_bill", bad, {})
    assert fl.clean("council_committee", "Committee  on Housing and Buildings", {})["target"] == HOUSING
    with pytest.raises(fl.Invalid):
        fl.clean("council_committee", "Housing", {})
    assert fl.council_bill_url("Int 0994-2024") == "https://intro.nyc/0994-2024"


def test_only_recent_named_actions_are_events_and_each_names_its_bill_and_committee():
    ev = fl.council_events(BILL, TODAY)
    assert [e["event"] for e in ev] == ["council_hearing", "council_laid_over", "council_passed", "council_mayor"]
    assert all(e["scope"][0] == "bill:Int 0994-2024" for e in ev)
    assert ev[0]["scope"] == ["bill:Int 0994-2024", f"committee:{HOUSING}", "council_topics"]
    assert ev[0]["sentence"] == ("Int 0994-2024 (Tenant notices of building work.) had a hearing at the "
                                 "Committee on Housing and Buildings on October 1, 2026.")
    assert ev[-1]["sentence"].endswith("was signed into law by the Mayor, as Local Law 101 of 2026 on October 9, 2026.")
    assert len({e["dedupe"] for e in ev}) == 4
    assert fl.council_events(BILL, TODAY + dt.timedelta(days=fl.COUNCIL_NEWS_DAYS + 9)) == [], "old news"


def test_a_follower_hears_what_the_kind_says_and_laid_over_is_off_by_default():
    ev = {e["event"]: e for e in fl.council_events(BILL, TODAY)}
    bill = {"kind": "council_bill", "target": "Int 0994-2024", "params": {}, "options": {}}
    com = {"kind": "council_committee", "target": HOUSING, "params": {}, "options": {}}
    assert fl.wants(bill, ev["council_passed"]) and fl.wants(bill, ev["council_hearing"])
    assert not fl.wants(bill, ev["council_laid_over"]) and not fl.wants(com, ev["council_laid_over"])
    assert fl.wants({**bill, "options": {"council_laid_over": True}}, ev["council_laid_over"])
    assert fl.wants(com, ev["council_hearing"])
    assert f"committee:{HOUSING}" in fl.match_keys("council_committee", HOUSING, {})
    assert "bill:Int 0994-2024" in fl.match_keys("council_bill", "Int 0994-2024", {})


def test_the_council_detector_reads_recent_bills_and_refuses_an_empty_mirror():
    d = _load("_bfe_council", "build_follow_events.py")
    d.fl, d.ch = fl, ch
    seen = {}

    class Conn:
        def __init__(self, empty=False):
            self.empty = empty

        async def fetch(self, sql, *a):
            seen["since"] = a[0]
            return [{**BILL, "history": json.dumps(BILL["history"])}]

        async def fetchval(self, sql, *a):
            if "EXISTS" in sql:
                return not self.empty
            if "to_regclass" in sql:
                return False               # no council_members yet: member follows hear nothing, the run goes on
            return 1

        async def execute(self, sql, *a):
            return None

    async def no_hearings(conn, now=None, by_committee=None):
        return {}
    d.council_hearings = no_hearings
    out = asyncio.run(d.council(Conn(), TODAY))
    assert out["council_actions"] == 4 and out["council_members"] == 0 and seen["since"] == "2026-09-26"
    with pytest.raises(d._Rollback):
        asyncio.run(d.council(Conn(empty=True), TODAY))
    assert "council" in d.DETECTORS


# ── hearings: the stored calendar (modules/councilhearings) ─────────────────────────────────────────────────
NOW = dt.datetime(2026, 12, 2, 20, 0, tzinfo=ch.NY)
EVENT = {"ID": 22900, "BodyName": HOUSING, "Date": "2026-12-09T10:00:00-05:00", "Location": "250 Broadway, Room 2",
         "AgendaStatusName": "Final", "MinutesStatusName": "Draft", "LastModified": "2026-12-01T10:00:00Z",
         "InSiteURL": "https://legistar.council.nyc.gov/MeetingDetail.aspx?LEGID=22900",
         "Items": [{"MatterFile": "Int 0994-2024", "MatterName": "Tenant notices", "MatterType": "Introduction", "AgendaSequence": 1},
                   {"MatterFile": "T2026-1234", "MatterName": "Oversight: heat complaints", "MatterType": "Oversight", "AgendaSequence": 2},
                   {"Title": "Roll Call", "AgendaSequence": 3, "RollCall": [{"FullName": "A Member", "Value": "Present"}]}]}


def test_a_hearing_row_keeps_its_agenda_never_its_roll_call():
    r = ch.row_from_event("x.json", EVENT)
    assert r["event_id"] == 22900 and r["status"] == "" and ch.bills_of(r) == ["Int 0994-2024"]
    assert "Roll" not in json.dumps(r["matters"]) and "Member" not in json.dumps(r["matters"])
    assert ch.row_from_event("x.json", dict(EVENT, AgendaStatusName="Deferred"))["status"] == "deferred"
    assert ch.row_from_event("x.json", {"ID": 1}) is None


def test_a_hearing_is_news_when_scheduled_moved_or_deferred_and_said_once_each():
    r = ch.row_from_event("x.json", EVENT)
    ev = ch.hearing_events(None, r, NOW)
    assert [e["facts"]["change"] for e in ev] == ["scheduled"]
    assert ev[0]["sentence"] == ("Committee on Housing and Buildings: hearing scheduled December 9, 2026, 10:00 am, "
                                 "250 Broadway, Room 2, on 1 bill and 1 other item.")
    assert ev[0]["scope"] == [f"committee:{HOUSING}", "bill:Int 0994-2024"]
    st = ch.hearing_state(r)
    assert ch.hearing_events(st, r, NOW) == [], "unchanged"
    moved = dict(r, starts_at=r["starts_at"] + dt.timedelta(days=1))
    ev = ch.hearing_events(st, moved, NOW)
    assert [e["facts"]["change"] for e in ev] == ["moved"] and "moved to December 10, 2026, 10:00 am" in ev[0]["sentence"]
    deferred = dict(r, status="deferred")
    ev = ch.hearing_events(st, deferred, NOW)
    assert [e["facts"]["change"] for e in ev] == ["deferred"]
    assert ch.hearing_events(ch.hearing_state(deferred), deferred, NOW) == [], "said once"
    assert ch.hearing_events(None, deferred, NOW) == [], "first seen deferred: never 'scheduled'"
    assert ch.hearing_events(None, r, NOW + dt.timedelta(days=10)) == [], "already held"
    assert ch.hearing_events(None, r, NOW - dt.timedelta(days=ch.UPCOMING_DAYS + 1)) == [], "too far ahead"


def test_both_council_kinds_hear_a_scheduled_hearing_through_one_option():
    ev = ch.hearing_events(None, ch.row_from_event("x.json", EVENT), NOW)[0]
    bill = {"kind": "council_bill", "target": "Int 0994-2024", "params": {}, "options": {}}
    com = {"kind": "council_committee", "target": HOUSING, "params": {}, "options": {}}
    assert fl.wants(bill, ev) and fl.wants(com, ev)
    assert not fl.wants({**com, "options": {"council_hearing_scheduled": False}}, ev)
    assert set(ev["scope"]) & fl.match_keys("council_bill", "Int 0994-2024", {})


def test_the_calendar_is_rfc5545_new_york_time_one_uid_per_hearing_and_deferred_is_cancelled():
    r = ch.row_from_event("x.json", EVENT)
    d = dict(ch.row_from_event("y.json", dict(EVENT, ID=22901, AgendaStatusName="Deferred", LastModified="2026-12-02T10:00:00Z")))
    body = ch.calendar([r, d], name="NYC Council: " + HOUSING, stamp=NOW, page_url="https://databook.nyc/council",
                       synced="2026-12-02 18:00 UTC")
    lines = body.split("\r\n")
    assert lines[0] == "BEGIN:VCALENDAR" and lines[-2] == "END:VCALENDAR" and body.endswith("\r\n")
    assert all(len(l.encode()) <= 75 for l in lines)
    assert "DTSTART;TZID=America/New_York:20261209T100000" in lines
    assert "UID:council-hearing-22900@databook.nyc" in lines and "UID:council-hearing-22901@databook.nyc" in lines
    unfolded = body.replace("\r\n ", "")
    assert "SUMMARY:Deferred: Committee on Housing and Buildings hearing" in unfolded
    assert unfolded.count("STATUS:CANCELLED") == 1 and unfolded.count("STATUS:CONFIRMED") == 1
    assert "LOCATION:250 Broadway\\, Room 2" in unfolded
    seq = [int(l.split(":")[1]) for l in lines if l.startswith("SEQUENCE:")]
    assert seq[1] > seq[0], "a later edit raises SEQUENCE"
    assert "BEGIN:VTIMEZONE" in lines


def test_the_calendar_takes_the_iso_strings_the_async_select_returns():
    # PostgresModelAsync.select JSON-round-trips rows: a timestamptz arrives as a string (500 on prod 12-03).
    r = dict(ch.row_from_event("x.json", EVENT))
    as_text = dict(r, starts_at=str(r["starts_at"]))
    assert isinstance(as_text["starts_at"], str)
    body = ch.calendar([as_text], name="x", stamp=NOW, page_url="https://databook.nyc/council")
    assert "DTSTART;TZID=America/New_York:20261209T100000" in body.split("\r\n")
    assert ch.as_datetime("2026-12-02T14:34:40Z") == dt.datetime(2026, 12, 2, 14, 34, 40, tzinfo=dt.timezone.utc)


def test_the_calendar_route_is_public_refuses_junk_and_never_caches_a_failure():
    src = open(os.path.join(API, "routers", "council_calendar.py"), encoding="utf-8").read()
    assert 'status_code=503' in src and '"Cache-Control": "no-store"' in src
    assert "email" not in src and "follow " not in src.lower().replace("follows", "")
    main = open(os.path.join(API, "main.py"), encoding="utf-8").read()
    assert "app.include_router(council_calendar_router)" in main
