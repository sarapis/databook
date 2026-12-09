"""The News page's rules, from the gaps real data showed on 2026-12-07 (docs/PROJECT-NEWS-PLAN.md §7).

Pinned, each a class of mistake:
  - the lead is the release the most newsrooms posted in the last LEAD_DAYS, not the newest (newest-first led with a
    statement on a senator over the Mayor's Court Street bike lanes, which DOT posted too); a statement leads only
    when no release is there; digests, transcripts and newsletters never lead or head a column; the four beside the
    lead spread over groups and newsrooms; a group's column takes one row per newsroom before a second (the
    District Attorneys' column was all Queens);
  - a headline in capitals reads in normal case; a board meeting's name loses its officers, its cancelled mark,
    a trailing date and a "CB7"/"Committee Meeting:" prefix, and is never stripped to nothing;
  - the calendar shows one hearing once: the Council's joint hearing (one Legistar event per committee) is one row,
    a deferred event is never merged into a held one, the City Record's copy of a Council hearing is dropped, one
    body's hearing filed by two agencies is one row, and a dated notice that is no hearing is no event;
  - "In the data" is counted citywide from the source tables, never from follow_event, and a master agreement's
    registered amount is never added to committed money;
  - the newsrooms the probe missed (old register addresses) are read: the Public Advocate's streamed press grid, the
    Brooklyn and Manhattan Borough Presidents' feeds, Staten Island's Borough President (never its District
    Attorney's page of newspaper clippings).
"""
import datetime as dt
import importlib.util
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = os.path.join(ROOT, "api")


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, *path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


cn = _load("_citynews_rules", "modules", "citynews.py")
cn.fl = _load("_follows_rules", "modules", "follows.py")
cn.datetext = _load("_datetext_rules", "modules", "datetext.py")
cn.displaycase = _load("_displaycase_rules", "modules", "displaycase.py")
nc = _load("_newscalendar_rules", "modules", "newscalendar.py")
nc.crolnotice = _load("_crolnotice_rules", "modules", "crolnotice.py")
dn = _load("_datanews_rules", "modules", "datanews.py")
dn.contractkind = _load("_contractkind_rules", "modules", "contractkind.py")
TODAY = dt.date(2026, 12, 7)


def _item(title, group, source, date, also=()):
    return {"title": title, "url": f"https://x/{source}/{title[:20]}", "date": date, "group": group, "source": source,
            "publisher": source, "also": list(also)}


# ── the lead, the four beside it, and the columns ────────────────────────────────────────────────────────────────

ITEMS = [
    _item("Statement From Mayor Mamdani on Senator Chuck Schumer", "mayor", "mayor", "2026-12-06"),
    _item("Your Weekly Update – December 4, 2026", "das", "queensda", "2026-12-04"),
    _item("Defendant indicted on murder charges", "das", "queensda", "2026-12-04"),
    _item("Mayor Mamdani Announces Protected Bike Lane Expansion on Court Street", "mayor", "mayor", "2026-12-04",
          also=["Department of Transportation"]),
    _item("NYCHA cuts ribbon on West Brighton Houses", "agencies", "nycha", "2026-12-04"),
    _item("Council Approves E-Bike Safety Legislation", "council", "council", "2026-12-03"),
    _item("Hate crime charges in Rego Park", "das", "queensda", "2026-12-03"),
    _item("Safeguards for AI chatbots", "das", "manhattanda", "2026-12-03"),
    _item("Transcript: Mayor Mamdani Unveils Open for Production", "mayor", "mayor", "2026-12-03"),
    _item("Comptroller report on capital debt", "elected", "comptroller", "2026-12-01"),
]


def test_the_lead_is_the_release_most_newsrooms_posted_not_the_newest():
    f = cn.front_page(ITEMS, TODAY)
    assert f["lead"]["title"].startswith("Mayor Mamdani Announces Protected Bike Lane")


def test_a_statement_leads_only_when_no_release_is_in_the_window():
    only = [ITEMS[0], _item("Statement on the budget", "council", "council", "2026-12-06")]
    assert cn.front_page(only, TODAY)["lead"]["source"] == "mayor"           # the Mayor first among statements
    mixed = only + [_item("Parks opens a new pool", "agencies", "parks", "2026-12-05")]
    assert cn.front_page(mixed, TODAY)["lead"]["title"] == "Parks opens a new pool"


def test_digests_and_transcripts_never_lead_or_head_a_column():
    f = cn.front_page(ITEMS, TODAY)
    shown = [f["lead"]] + f["top"] + [i for col in f["columns"].values() for i in col]
    assert not any(cn.routine(i) for i in shown)
    assert cn.routine({"title": "New York by the Numbers Monthly Outlook No. 119"})
    assert not cn.routine({"title": "Mayor announces weekly trash pickup changes"})


def test_the_top_four_spread_over_groups_before_repeating_one():
    f = cn.front_page(ITEMS, TODAY)
    groups = [i["group"] for i in f["top"]]
    assert len(f["top"]) == 4 and len({i["source"] for i in f["top"]}) == 4
    assert groups[:3] == sorted(set(groups[:3]), key=groups.index), groups        # first three: three groups


def test_a_column_takes_one_row_per_newsroom_before_a_second():
    old = [_item("Mayor opens a library", "mayor", "mayor", "2026-11-26"),
           _item("Queens case one", "das", "queensda", "2026-11-25"),
           _item("Queens case two", "das", "queensda", "2026-11-24"),
           _item("Queens case three", "das", "queensda", "2026-11-23"),
           _item("Manhattan case", "das", "manhattanda", "2026-11-20")]
    f = cn.front_page(old, TODAY)
    assert f["lead"]["title"] == "Mayor opens a library" and f["top"] == []    # nothing in the lead window
    assert [i["title"] for i in f["columns"]["das"]] == ["Queens case one", "Manhattan case"]


# ── how titles read ──────────────────────────────────────────────────────────────────────────────────────────────

def test_a_headline_in_capitals_reads_in_normal_case_and_others_as_written():
    t = cn.shown_title("NYPD ANNOUNCES FEWEST SHOOTING INCIDENTS IN RECORDED HISTORY")
    assert t != t.upper() and t.startswith("NYPD")
    assert cn.shown_title("Mayor Mamdani Unveils a PLAN") == "Mayor Mamdani Unveils a PLAN"


def test_a_board_meeting_name_loses_officers_marks_dates_and_prefixes():
    cases = {
        "LAND USE & HOUSING – Eugene Yoo, Chair; Katy Bordonaro, Vice Chair": "Land Use & Housing",
        "LANDMARKS – Chenault Spence, Chair; Susan Gammie, Vice Chair": "Landmarks",
        "CANCELED: Clinton/Hell’s Kitchen Land Use Committee (CHKLU)": "Clinton/Hell’s Kitchen Land Use Committee (CHKLU)",
        "CANNABIS LICENSING CANCELLED- Mar Fitzgerald, Chair; Patricia Laraia, Vice Chair — IN PERSON ONLY": "Cannabis Licensing",
        "Environmental Protection & Climate Resiliency Committee (CANCELLED)": "Environmental Protection & Climate Resiliency Committee",
        "CB7 Monthly Board Meeting – December 16": "Monthly Board Meeting",
        "Committee Meeting: Arts and Culture": "Arts and Culture",
        "Full Board": "Full Board",
    }
    for raw, want in cases.items():
        assert cn.tidy_meeting(raw) == want, raw
    assert cn.tidy_meeting("CANCELLED") == "CANCELLED"                           # never stripped to nothing


def test_the_page_reads_the_cancelled_mark_before_tidying_it_away():
    src = {"id": "cb2", "org_id": "1", "name": "Board 2", "reader": "wp-events"}
    row = {"source": "cb2", "url": "https://cb2.example/e/1", "title": "CANCELED: Landmarks, December 9, 2026, 6:30 pm",
           "published_on": "2026-12-09"}
    m = cn.news_page_payload([], {}, [], [src], [row], TODAY)["meetings"][0]
    assert m["cancelled"] and m["title"] == "Landmarks"


# ── the calendar: each hearing once ──────────────────────────────────────────────────────────────────────────────

def _h(eid, body, at, room, status="", topic="Youth Workforce Development"):
    return {"event_id": eid, "body_name": body, "starts_at": f"2026-12-10T{at}:00-05:00", "location": room,
            "status": status, "legistar_url": f"https://legistar/{eid}",
            "matters": [{"file": f"T{eid}", "name": f"Oversight - {topic}.", "type": "Oversight"}]}


COUNCIL = [
    _h(1, "Committee on Children and Youth", "11:00", "250 Broadway - Hearing Room 3"),
    _h(2, "Committee on Civil Service and Labor", "11:00", "250 Broadway - Hearing Room 3"),
    _h(3, "Committee on Workforce Development", "11:00", "250 Broadway  - Hearing Room 3"),
    _h(4, "Committee on Public Safety", "10:00", "Council Chambers - City Hall", topic="Teen Takeovers"),
    _h(5, "Committee on Civil and Human Rights", "10:00", "Council Chambers - City Hall", status="deferred",
       topic="Citywide Racial Equity Planning"),
]


def test_a_joint_hearing_is_one_row_naming_every_committee():
    items, counts = nc.council(COUNCIL)
    joint = [i for i in items if i["joint"]]
    assert len(joint) == 1 and joint[0]["title"] == "Youth Workforce Development"
    assert joint[0]["committees"] == ["Children and Youth", "Civil Service and Labor", "Workforce Development"]
    assert counts == {"listings": 5, "hearings": 2, "deferred": 1}


def test_a_deferred_event_is_never_merged_into_a_held_one_in_the_same_room():
    items, _ = nc.council(COUNCIL)
    chambers = [i for i in items if i["time"] == "10:00 am"]
    assert len(chambers) == 2 and sorted(i["deferred"] for i in chambers) == [False, True]


def _n(rid, title, when, agency, kind="Public Hearings"):
    return {"RequestID": rid, "ShortTitle": title, "EventDate": when, "TypeOfNoticeDescription": kind,
            "wegov-org-name": agency, "wegov-org-id": "1"}


CROL = [
    _n("a", "12-8-26 Subcommittee on Zoning and Franchises meeting", "12/08/2026 10:00:00 AM", "City Council"),
    _n("b", "NOTICE OF A FRANCHISE AND CONCESSION REVIEW COMMITTEE (FCRC) PUBLIC HEARING", "12/07/2026 02:30:00 PM",
       "Office of Technology and Innovation"),
    _n("c", "A notice of a FCRC hearing on a proposed street furniture franchise", "12/07/2026 02:30:00 PM",
       "Department of Transportation"),
    _n("d", "LPC Advisory Report", "12/09/2026 12:00:00 AM", "Landmarks Preservation Commission", kind="Notice"),
    _n("e", "Dining Out NYC public hearing", "12/10/2026 11:00:00 AM", "Department of Transportation"),
]


def test_the_city_record_drops_council_copies_merges_one_body_and_skips_non_hearings():
    items, counts = nc.city_record(CROL)
    assert counts == {"notices": 5, "council_dropped": 1, "merged": 1, "not_events": 1}
    fcrc = [i for i in items if "FCRC" in i["title"]]
    assert len(fcrc) == 1 and fcrc[0]["also"] == ["Department of Transportation"]
    assert fcrc[0]["time"] == "2:30 pm"


def test_the_calendar_is_soonest_first_and_counts_only_what_will_be_held():
    meetings = [{"date": "2026-12-10", "time": "6:30 pm", "title": "Landmarks", "board": "Manhattan CB 2",
                 "cancelled": False, "url": "m1", "org_id": 1},
                {"date": "2026-12-10", "time": "5:30 pm", "title": "Cannabis Licensing", "board": "Manhattan CB 2",
                 "cancelled": True, "url": "m2", "org_id": 1}]
    cal = nc.calendar(COUNCIL, CROL, meetings, TODAY)
    days = [(i["date"], nc._minutes(i["time"])) for i in cal["items"]]
    assert days == sorted(days)
    held_on_10 = sum(1 for i in cal["items"] if i["date"] == "2026-12-10" and not (i["deferred"] or i["cancelled"]))
    assert cal["counts"]["per_day"]["2026-12-10"] == held_on_10
    assert "_at" not in cal["items"][0]


# ── In the data ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_in_the_data_reads_source_tables_never_follow_event():
    for sql in (dn.CONTRACTS_SQL, dn.AMENDED_SQL, dn.LISTS_SQL, dn.EXAMS_SQL, dn.BILLS_SQL):
        assert "follow_event" not in sql
    assert "DISTINCT ON (contract_id)" in dn.CONTRACTS_SQL                       # one row per contract


def test_a_masters_registered_amount_is_never_added_to_committed_money():
    rows = [{"contract_id": "CT185620261234567", "agency_id": "1", "contract_title": "Repairs", "vendor_name": "A",
             "value": 1_000_000.0},
            {"contract_id": "MMA185620261111111", "agency_id": "2", "contract_title": "IT master", "vendor_name": "B",
             "value": 50_000_000.0}]
    p = dn.payload(TODAY, rows, 3, [], [], [])
    c = p["contracts"]
    assert (c["committed_count"], c["committed"], c["masters"], c["masters_registered_amount"]) == (1, 1_000_000.0, 1,
                                                                                                    50_000_000.0)
    assert c["committed_agencies"] == 1, "the agencies beside committed money are the ordinary contracts' (audit H7)"
    assert c["amended"] == 3 and p["from"] == "2026-12-01" and p["to"] == "2026-12-07"


# ── newsrooms the probe missed ───────────────────────────────────────────────────────────────────────────────────

STREAMED = b"""<html><body><main><h1>Press</h1></main><footer>f</footer>
<div hidden id="S:0"><div><h2><a href="/press/rikers"><div><div>December 7th, 2026 | Latest</div>
<div>NYC Public Advocate's Statement on the Death at Rikers Island</div></div></a></h2>
<div><a href="/press/senator"><div><p><span>December 6th, 2026</span></p><h3>NYC PUBLIC ADVOCATE'S STATEMENT ON SENATOR SCHUMER</h3></div></a></div>
</div></div></body></html>"""


def test_a_streamed_press_grid_of_card_links_is_read():
    items = cn.read_dated_list(STREAMED, "https://advocate.nyc.gov/press/")
    got = sorted((i["published_on"], i["title"]) for i in items)
    assert got == [("2026-12-06", "NYC PUBLIC ADVOCATE'S STATEMENT ON SENATOR SCHUMER"),
                   ("2026-12-07", "NYC Public Advocate's Statement on the Death at Rikers Island")]
    assert all(i["url"].startswith("https://advocate.nyc.gov/press/") for i in items)


def test_the_newsrooms_the_probe_missed_are_read():
    seed = json.load(open(os.path.join(API, "seed", "feed_sources.json")))
    by_org = {s["org_id"]: s for s in seed["sources"]}
    for org in ("170010101", "170010012", "170010010", "170010014"):
        assert by_org.get(org, {}).get("status") == "working", org
    assert not any(x.get("name") == "Public Advocate" for x in seed["not_read"])
    assert {"District Attorney - Bronx", "Bronx Borough President"} <= {x["name"] for x in seed["not_read"]}
    # The Staten Island DA's "news" page lists newspaper clippings behind email-tracking links, not releases
    # (2026-12-07): a clipping is someone else's story, so it is never read as the office's news.
    assert "170010905" not in by_org
    assert "District Attorney - Staten Island" in {x["name"] for x in seed["not_read"]}


def test_each_release_says_what_kind_it_is_for_the_feeds_kind_filter():
    """All news filters by kind: a digest (routine), a statement, testimony at a Council hearing (a Borough President's
    newsroom posts its testimony beside its releases), or a release."""
    assert cn.item_kind("Your Weekly Update – December 4, 2026") == "digest"
    assert cn.item_kind("Statement From Mayor Mamdani on Senator Chuck Schumer") == "statement"
    assert cn.item_kind("City Council Committee on Education Oversight Hearing – Examining School Bus Transportation") == "testimony"
    assert cn.item_kind("Committees on Parks and Recreation and Disabilities Oversight – Accessibility of Parks") == "testimony"
    assert cn.item_kind("Council Approves Major E-Bike Safety Legislation") == "release"
    assert [k for k, _ in cn.ITEM_KINDS] == ["release", "statement", "testimony", "digest"]


def test_a_board_meeting_carries_its_borough_and_a_hearing_its_full_committee_names():
    """The Calendar's borough filter narrows boards (a hearing is citywide), and the Following filter matches a
    council_committee follow, stored by the committee's FULL name, against a hearing's `bodies`."""
    assert nc.borough("Manhattan Community Board # 2") == "Manhattan"
    assert nc.borough("Staten Island Community Board 1") == "Staten Island"
    assert nc.borough("Some Other Board") is None
    [b] = nc.boards([{"date": "2026-12-08", "time": "6:30 pm", "title": "Full Board", "board": "Brooklyn Community Board 7",
                      "board_name": "Brooklyn Community Board # 7", "url": "u", "org_id": 1}])
    assert b["borough"] == "Brooklyn" and b["bodies"] == []
    items, _ = nc.council([
        {"event_id": 1, "body_name": "Committee on Children and Youth", "starts_at": "2026-12-10T15:00:00+00:00",
         "location": "Chambers", "status": "", "legistar_url": "", "matters": []},
        {"event_id": 2, "body_name": "Committee on Civil Service and Labor", "starts_at": "2026-12-10T15:00:00+00:00",
         "location": "Chambers", "status": "", "legistar_url": "", "matters": []}])
    assert items[0]["bodies"] == ["Committee on Children and Youth", "Committee on Civil Service and Labor"]
    assert items[0]["borough"] is None
