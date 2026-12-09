"""Following a Council member (docs/FOLLOWING-EXPANSION-PLAN.md §7; owner 2026-12-04: "build the Council member follow
only; hold agency heads").

Pinned, each a class of mistake:
  - the target is the mirror's person slug, never a free name;
  - a bill's LEAD sponsor is Legistar's first; a parenthesised "(by request of …)" is a note, never a sponsor, and a
    name with no person file is skipped, never guessed;
  - a member hears the bills they lead and their committees' hearings (on), the bills they co-sponsor (off: six
    sponsors on a bill in the median), and never "laid over";
  - committee membership is TODAY's (an ended post is not a seat), and a renamed body keeps both names;
  - the detector selects the bills' sponsors (without them no bill event names a member) and a missing members table
    leaves member follows silent, never fails the run;
  - the reload refuses a members table with too few sitting members and keeps the old one.
"""
import asyncio
import datetime as dt
import importlib.util
import io
import json
import os
import tarfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = os.path.join(ROOT, "api")


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, *path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


fl = _load("_follows_member", "modules", "follows.py")
ch = _load("_councilhearings_member", "modules", "councilhearings.py")
cm = _load("_councilmembers_member", "modules", "councilmembers.py")
TODAY = dt.date(2026, 10, 10)
HOUSING = "Committee on Housing and Buildings"
MEMBERS = {"pierina ana sanchez": "pierina-ana-sanchez", "lincoln restler": "lincoln-restler", "chi a. ossé": "chi-osse"}
BILL = {"file": "Int 0994-2024", "name": "Tenant notices of building work.", "title": "A Local Law ...",
        "committee": HOUSING, "local_law": None,
        "sponsors": ["Pierina Ana Sanchez", "(by request of the Brooklyn Borough President)", "Lincoln Restler",
                     "A Former Member", "Chi A. Ossé", "Lincoln Restler"],
        "history": [{"Date": "2026-10-01", "Action": "Hearing Held by Committee", "BodyName": HOUSING},
                    {"Date": "2026-10-01", "Action": "Laid Over by Committee", "BodyName": HOUSING},
                    {"Date": "2026-10-08", "Action": "Approved by Council", "BodyName": "City Council"}]}


def _follow(target, **options):
    return {"kind": "council_member", "target": target, "params": {}, "options": options}


def test_a_member_is_their_slug_never_a_free_name():
    assert fl.clean("council_member", " Lincoln-Restler ", {})["target"] == "lincoln-restler"
    for bad in ("Lincoln Restler", "restler", "x;drop", ""):
        with pytest.raises(fl.Invalid):
            fl.clean("council_member", bad, {})
    assert fl.clean("council_member", "lincoln-restler", {})["options"] == {
        "member_led": True, "member_hearings": True, "member_cosponsored": False}


def test_the_public_advocate_is_never_called_a_council_member():
    assert fl.member_label("Lincoln  Restler") == "Council Member Lincoln Restler"
    assert fl.member_label("Public Advocate Jumaane Williams") == "Public Advocate Jumaane Williams"


def test_the_lead_is_the_first_sponsor_and_a_note_or_unknown_name_is_never_one():
    assert fl.sponsor_slugs(BILL["sponsors"], MEMBERS) == ("pierina-ana-sanchez", ["lincoln-restler", "chi-osse"])
    assert fl.sponsor_slugs(["(by request of the Mayor)", "Lincoln Restler"], MEMBERS) == ("lincoln-restler", [])
    assert fl.sponsor_slugs(["A Former Member", "Lincoln Restler"], MEMBERS) == (None, ["lincoln-restler"])
    assert fl.sponsor_slugs(BILL["sponsors"], {}) == (None, []), "no members table: no member scope"
    # Legistar's "Althea V.  Stevens" (two spaces) is the person file's "Althea V. Stevens" (review 2026-12-05)
    members = {fl.member_key("Althea V. Stevens"): "althea-v-stevens"} | MEMBERS
    assert fl.sponsor_slugs(["Lincoln Restler", "Althea V.  Stevens"], members) == ("lincoln-restler", ["althea-v-stevens"])
    assert fl.sponsor_slugs([" ALTHEA V.\tStevens "], members) == ("althea-v-stevens", [])


def test_each_bill_event_names_its_sponsors_and_a_member_hears_what_the_options_say():
    ev = fl.council_events(BILL, TODAY, MEMBERS)
    assert [e["event"] for e in ev] == ["council_hearing", "council_laid_over", "council_passed"]
    assert ev[2]["scope"][-3:] == ["member:pierina-ana-sanchez", "member:lincoln-restler", "member:chi-osse"]
    assert ev[2]["facts"]["lead"] == "pierina-ana-sanchez" and ev[2]["facts"]["cosponsors"] == ["lincoln-restler", "chi-osse"]
    assert "lead" not in fl.council_events(BILL, TODAY)[0]["facts"], "without members the events are as before"
    passed, laid = ev[2], ev[1]
    assert fl.wants(_follow("pierina-ana-sanchez"), passed)
    assert not fl.wants(_follow("pierina-ana-sanchez", member_led=False), passed)
    assert not fl.wants(_follow("lincoln-restler"), passed), "co-sponsored is off by default"
    assert fl.wants(_follow("lincoln-restler", member_cosponsored=True), passed)
    assert not fl.wants(_follow("pierina-ana-sanchez"), laid), "laid over is never a member's news"
    assert not fl.wants(_follow("someone-else"), passed)
    assert set(passed["scope"]) & fl.match_keys("council_member", "chi-osse", {})


def test_a_hearing_reaches_its_committees_sitting_members_through_one_option():
    EVENT = {"ID": 22900, "BodyName": HOUSING, "Date": "2026-12-09T10:00:00-05:00", "Location": "250 Broadway",
             "AgendaStatusName": "Final", "LastModified": "2026-12-01T10:00:00Z", "InSiteURL": "https://x",
             "Items": [{"MatterFile": "Int 0994-2024", "MatterName": "Tenant notices", "MatterType": "Introduction"}]}
    now = dt.datetime(2026, 12, 2, 20, 0, tzinfo=ch.NY)
    ev = ch.hearing_events(None, ch.row_from_event("x.json", EVENT), now)[0]
    with_members = fl.hearing_with_members(ev, {HOUSING: ["pierina-ana-sanchez", "chi-osse"]})
    assert with_members["facts"]["members"] == ["chi-osse", "pierina-ana-sanchez"]
    assert "member:chi-osse" in with_members["scope"] and not any(x.startswith("member:") for x in ev["scope"]), "a copy, never the event"
    assert fl.wants(_follow("chi-osse"), with_members)
    assert not fl.wants(_follow("chi-osse", member_hearings=False), with_members)
    assert not fl.wants(_follow("lincoln-restler"), with_members), "not on the committee"
    assert fl.hearing_with_members(ev, {}) is ev


def _person(slug, name, records):
    return {"Slug": slug, "FullName": name, "ID": 7, "OfficeRecords": records}


def _post(body, start, end, title="Committee Member"):
    return {"BodyName": body, "Start": start, "End": end, "Title": title}


def test_a_member_row_is_today_seats_only():
    recs = [_post("City Council", "2022-01-01", "2029-12-31", "Council Member"),
            _post(HOUSING, "2024-01-01", "2029-12-31"),
            _post("Committee on Finance", "2022-01-01", "2023-12-31"),
            _post("Subcommittee on Zoning and Franchises", "2024-01-01", "2029-12-31")]
    r = cm.member_row(_person("pierina-ana-sanchez", "Pierina  Ana Sanchez", recs), TODAY)
    assert r["slug"] == "pierina-ana-sanchez" and r["name"] == "Pierina Ana Sanchez" and r["current"]
    assert r["committees"] == [HOUSING, "Subcommittee on Zoning and Franchises"], "the ended Finance post is not a seat"
    gone = cm.member_row(_person("a-former", "A Former", [_post("City Council", "2018-01-01", "2021-12-31")]), TODAY)
    assert gone["current"] is False and gone["committees"] == []
    assert cm.member_row(_person("", "", recs), TODAY) is None


def test_the_people_files_load_one_row_per_slug(monkeypatch):
    rcl = _load("_rcl_member", "refresh_council_legislation.py")
    rows = {"lincoln-restler": {"slug": "lincoln-restler", "name": "Lincoln Restler", "person_id": "1", "current": True, "committees": []}}
    monkeypatch.setattr(rcl.cm, "member_row", lambda p, today: rows.get(p.get("Slug")))
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for name, body in (("mirror/people/lincoln-restler.json", {"Slug": "lincoln-restler"}),
                           ("mirror/people/nobody.json", {"Slug": "nobody"}),
                           ("mirror/introduction/2024/x.json", {"Slug": "lincoln-restler"}),
                           ("mirror/people/bad.json", None)):
            data = b"{not json" if body is None else json.dumps(body).encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    assert rcl.parse_people(buf.getvalue(), TODAY) == [rows["lincoln-restler"]]
    assert rcl.MIN_SITTING == 40, "51 seats: fewer than 40 sitting is a broken parse, and the table is kept"


def test_the_detector_reads_sponsors_and_members_and_tags_hearings():
    d = _load("_bfe_member", "build_follow_events.py")
    d.fl, d.ch = fl, ch
    assert "sponsors" in d.COUNCIL_ROWS_SQL, "without the sponsors no bill event names a member"
    inserted = []

    class Conn:
        async def fetchval(self, sql, *a):
            return True

        async def fetch(self, sql, *a):
            if sql == d.COUNCIL_MEMBERS_SQL:
                return [{"slug": "pierina-ana-sanchez", "name": "Pierina Ana Sanchez", "committees": [HOUSING]},
                        {"slug": "lincoln-restler", "name": "Lincoln Restler", "committees": None}]
            return [{**BILL, "history": json.dumps(BILL["history"])}]

    async def insert(conn, events, news=False):
        inserted.extend(events)
        return len(events)

    got = {}

    async def hearings(conn, now=None, by_committee=None):
        got["by_committee"] = by_committee
        return {}
    d._insert, d.council_hearings = insert, hearings
    out = asyncio.run(d.council(Conn(), TODAY))
    assert out["council_members"] == 2 and got["by_committee"] == {HOUSING: ["pierina-ana-sanchez"]}
    assert inserted[-1]["facts"]["lead"] == "pierina-ana-sanchez" and inserted[-1]["facts"]["cosponsors"] == ["lincoln-restler"]
