"""A Council topic and a City Record search (docs/FOLLOWING-EXPANSION-PLAN.md §7, Phase 6): saved searches by words.

Pinned, each a class of mistake:
  - the words ARE the follow: the same words in another case or spacing are one follow, a topic and a City Record
    search with the same words are two, and no words is refused (a topic that hears every bill);
  - a word matches the START of a word in the bill's name or title (the solicitations search's rule), never inside one
    ("rent" is not "parent");
  - a topic hears a new bill and its later steps, never "laid over" (125 of ~700 actions) or a referral;
  - a notice never comes from court notices or changes in personnel (they name private people), and a notice with no
    organization is still a City Record search's news;
  - procurement notices are offered off; the notices detector reads nothing while nobody follows a search, and its
    first run is a baseline.
"""
import asyncio
import datetime as dt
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


fl = _load("_follows_topics", "modules", "follows.py")
TODAY = dt.date(2026, 12, 3)
BILL = {"file": "Int 1200-2026", "name": "Rent stabilization notices.", "title": "A Local Law in relation to tenant notices",
        "committee": "Committee on Housing and Buildings", "history": [
            {"Date": "2026-12-01", "Action": "Introduced by Council", "BodyName": "City Council"},
            {"Date": "2026-12-01", "Action": "Referred to Comm by Council", "BodyName": "City Council"},
            {"Date": "2026-12-02", "Action": "Laid Over by Committee", "BodyName": "Committee on Housing and Buildings"},
            {"Date": "2026-12-03", "Action": "Approved by Committee", "BodyName": "Committee on Housing and Buildings"}]}


def _topic(q, **options):
    return {"kind": "council_topic", "params": {"q": q}, "options": options}


def test_the_words_are_the_follow():
    a = fl.clean("council_topic", "", {"q": "  Rent   Stabilization "})
    b = fl.clean("council_topic", "anything", {"q": "rent stabilization"})
    assert a["target"] == b["target"] and a["params"] == {"q": "Rent Stabilization"}
    assert fl.clean("notices", "", {"q": "rent stabilization"})["target"] != a["target"], "two kinds, two follows"
    for kind in ("council_topic", "notices"):
        with pytest.raises(fl.Invalid):
            fl.clean(kind, "", {"q": " -- "})
    assert fl.match_keys("council_topic", a["target"]) == {"council_topics"}
    assert fl.match_keys("notices", "x") == {"notices"}
    assert fl.topic_label(a["params"]) == 'Council bills: "Rent Stabilization"'
    assert set(fl.WORD_SEARCH_KINDS) >= {"council_topic", "notices"}


def test_a_word_matches_the_start_of_a_word_never_inside_one():
    assert fl.words_match("rent stab", "Rent stabilization notices.")
    assert not fl.words_match("rent", "Notices to parents")
    assert not fl.words_match("", "anything"), "no words match nothing"


def test_a_topic_hears_a_new_bill_and_its_later_steps_never_laid_over_or_referred():
    ev = fl.council_events(BILL, TODAY)
    assert all("council_topics" in e["scope"] and "Rent stabilization" in e["facts"]["text"] for e in ev)
    heard = [e["event"] for e in ev if fl.wants(_topic("tenant"), e)]
    assert heard == ["council_introduced", "council_committee_vote"]
    assert [e["event"] for e in ev if fl.wants(_topic("tenant", council_progress=False), e)] == ["council_introduced"]
    assert not any(fl.wants(_topic("parking"), e) for e in ev)


def test_a_notice_never_names_private_people_and_needs_no_organization():
    r = {"RequestID": "20261201009", "SectionName": "Agency Rules", "ShortTitle": "Sidewalk cafe rules",
         "AgencyName": "Department of Consumer and Worker Protection", "start_date_parsed": TODAY, "event_date_parsed": None}
    e = fl.org_notice_event(r)
    assert e["scope"] == ["notices"] and e["facts"]["org_id"] is None and e["event"] == "org_rules"
    assert fl.org_notice_event({**r, "wegov-org-id": "170010012"})["scope"] == ["org:170010012", "notices"]
    for sec in fl.NEVER_SECTIONS:
        assert fl.org_notice_event({**r, "SectionName": sec}) is None
    f = {"kind": "notices", "params": {"q": "consumer"}, "options": {}}
    assert fl.wants(f, e), "the agency's words match too"
    assert not fl.wants({**f, "params": {"q": "parking"}}, e)
    proc = fl.org_notice_event({**r, "SectionName": "Procurement"})
    assert not fl.wants(f, proc), "procurement notices are offered off"
    assert fl.wants({**f, "options": {"org_notices_other": True}}, proc)


def test_the_welcome_email_lists_only_matching_events():
    rows = [{"event": "org_rules", "facts": {"text": "Sidewalk cafe rules"}, "sentence": "a", "record_url": None,
             "source_url": None, "occurred_on": TODAY, "created_at": dt.datetime(2026, 12, 3), "news": True},
            {"event": "org_rules", "facts": {"text": "Parking rules"}, "sentence": "b", "record_url": None,
             "source_url": None, "occurred_on": TODAY, "created_at": dt.datetime(2026, 12, 3), "news": True}]
    assert [x["sentence"] for x in fl.lately("notices", {"q": "sidewalk"}, rows)] == ["a"]


class Conn:
    def __init__(self, followed, first=True):
        self.followed, self.first, self.reads, self.inserted = followed, first, [], []

    async def fetchval(self, sql, *a):
        if "kind = 'notices'" in sql:
            return 1 if self.followed else None
        if "kind = 'detector'" in sql:
            return None if self.first else 1
        self.inserted.append(a)
        return 1

    async def fetch(self, sql, *a):
        if "project_site_live" in sql:
            return []                   # no project names City Record words (modules/projectfeed)
        self.reads.append(a)
        return [{"RequestID": "1", "SectionName": "Agency Rules", "ShortTitle": "Rules", "TypeOfNoticeDescription": None,
                 "wegov-org-name": None, "AgencyName": "DOT", "start_date_parsed": TODAY, "event_date_parsed": None,
                 "wegov-org-id": None},
                {"RequestID": "2", "SectionName": "Court Notices", "ShortTitle": "Someone", "TypeOfNoticeDescription": None,
                 "wegov-org-name": None, "AgencyName": "Law", "start_date_parsed": TODAY, "event_date_parsed": None,
                 "wegov-org-id": None}]

    async def execute(self, sql, *a):
        return None


def test_the_notices_detector_reads_only_for_a_follower_and_starts_with_a_baseline():
    d = _load("_bfe_notices", "build_follow_events.py")
    d.fl = fl
    idle = Conn(followed=False)
    assert asyncio.run(d.notices(idle, TODAY)) == {"notices_followed": 0, "notice_events": 0} and not idle.reads
    c = Conn(followed=True)
    out = asyncio.run(d.notices(c, TODAY))
    assert out["notice_events"] == 1 and out["notices_baseline"] is True
    assert "Court Notices" not in c.reads[0][0] and c.reads[0][1] == TODAY - dt.timedelta(days=7)
    assert "notices" in d.DETECTORS
