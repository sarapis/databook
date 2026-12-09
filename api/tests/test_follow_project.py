"""Following a project (docs/TASKS-PLAN.md §4; Following plan Phase 4).

Pinned, each a class of mistake:
  - a project is followed by its slug; anything else is refused;
  - PUBLIC ONLY, FAIL CLOSED: a private project yields nothing, and on a public one a members-only or draft
    document, a members-only question, a question inside a hidden document, or a resolved one is never news;
  - a project's first look is a baseline (a site's whole history is not news), a later look reports only what
    is new;
  - the detector never looks at a private project, so going public later is a baseline, not a burst;
  - a post's event is once per post (dedupe) and carries the post's public address.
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


fl = _load("_follows_project", "modules", "follows.py")
TODAY = dt.date(2026, 12, 3)


def _manifest(read="public"):
    return {"project": {"name": "Digital Services", "read": read},
            "docs": [{"slug": "overview", "type": "doc"},
                     {"slug": "decisions/2026-10-10-a", "type": "decision", "title": "Decision A"},
                     {"slug": "decisions/2026-10-11-draft", "type": "decision", "title": "Draft", "status": "draft"},
                     {"slug": "decisions/2026-10-12-members", "type": "decision", "title": "Members", "status": "members"},
                     {"slug": "inside", "type": "doc", "status": "members"}],
            "questions": [{"number": 1, "audience": "public", "body": "<p>Open public?</p>", "doc": "overview", "resolved": None},
                          {"number": 2, "audience": "members", "body": "<p>Members only</p>", "doc": "overview"},
                          {"number": 3, "audience": "public", "body": "<p>In a hidden doc</p>", "doc": "inside"},
                          {"number": 4, "audience": "public", "body": "<p>Resolved</p>", "doc": "overview", "resolved": "2026-11-01"},
                          {"number": 5, "audience": "public", "body": "<p>Hidden</p>", "doc": "overview", "hidden": True}]}


def test_a_project_is_its_slug():
    assert fl.clean("project", "Digital-Services", {})["target"] == "digital-services"
    for bad in ("", "-x", "a b", "../etc", "x" * 70):
        with pytest.raises(fl.Invalid):
            fl.clean("project", bad, {})
    assert fl.MATCH["project"]("digital-services") == {"project:digital-services"}


def test_only_what_the_public_may_read_is_ever_news():
    pub = fl.project_public(_manifest())
    assert pub == {"decisions": {"decisions/2026-10-10-a": "Decision A"}, "questions": {"1": "Open public?"}}
    assert fl.project_public(_manifest(read="members")) == {"decisions": {}, "questions": {}}
    assert fl.project_private({"project": {}}) is False and fl.project_private({"project": {"read": "members"}}) is True


def test_the_first_look_is_a_baseline_and_a_later_one_reports_only_what_is_new():
    events, state = fl.project_site_events(None, _manifest(), "digital-services", TODAY)
    assert events == [] and state == {"decisions": ["decisions/2026-10-10-a"], "questions": ["1"]}
    later = _manifest()
    later["docs"].append({"slug": "decisions/2026-12-01-b", "type": "decision", "title": "Decision B"})
    later["questions"].append({"number": 6, "audience": "public", "body": "<p>New one?</p>", "doc": "overview"})
    later["questions"].append({"number": 7, "audience": "members", "body": "<p>Never</p>", "doc": "overview"})
    events, state2 = fl.project_site_events(state, later, "digital-services", TODAY)
    assert [(e["event"], e["dedupe"]) for e in events] == [
        ("project_decision", "project_decision|digital-services|decisions/2026-12-01-b"),
        ("project_question", "project_question|digital-services|6")]
    assert events[0]["record_url"].endswith("/sites/digital-services/decisions/2026-12-01-b")
    assert events[1]["record_url"].endswith("/sites/digital-services/questions/6")
    assert all(e["scope"] == ["project:digital-services"] for e in events)
    assert fl.project_site_events(state2, later, "digital-services", TODAY)[0] == [], "nothing twice"


def test_a_post_is_one_event_with_its_public_address():
    e = fl.project_post_event("digital-services", "Digital Services", "updates/2026-12-03-hi", "Hi", "https://databook.nyc/sites/digital-services/updates/2026-12-03-hi", TODAY)
    assert e["event"] == "project_post" and e["dedupe"] == "project_post|digital-services|updates/2026-12-03-hi"
    assert e["record_url"].endswith("/updates/2026-12-03-hi") and e["occurred_on"] == "2026-12-03"
    fl.event_args(e, True)          # it is a well-formed event


def test_the_options_hear_posts_and_decisions_and_questions_only_when_asked():
    kinds = json.load(open(os.path.join(API, "seed", "follow_kinds.json")))
    kind = next(k for k in (kinds["kinds"] if isinstance(kinds, dict) else kinds) if k.get("kind") == "project")
    opts = {o["key"]: o.get("on") for o in kind["options"]}
    assert opts == {"project_post": True, "project_decision": True, "project_question": False,
                    "project_document": True, "project_data": True}


def _detector():
    d = _load("_bfe_project", "build_follow_events.py")
    d.fl = fl
    return d


class Conn:
    def __init__(self, followed, live, state=None):
        self.followed, self.live, self.state, self.events, self.puts = followed, live, dict(state or {}), [], []

    async def fetch(self, sql, *args):
        if sql == _detector().PUBLIC_PROJECTS_SQL:
            # The read takes public sites only (its WHERE); every public site, followed or not (the news page).
            return [{"project": p, "manifest": json.dumps(m), "fragments": json.dumps({"overview": "<p>Text</p>"})}
                    for p, m in self.live.items() if (m.get("project") or {}).get("read", "public") == "public"]
        if "FROM follow_state" in sql:
            return [{"target": t, "state": s} for t, s in self.state.items() if t in args[1]]
        raise AssertionError(sql)

    async def fetchval(self, sql, *args):
        self.events.append(args)
        return 1

    async def execute(self, sql, *args):
        self.puts.append(args[1])
        self.state[args[1]] = json.loads(args[2])


def test_the_detector_never_looks_at_a_private_project_and_baselines_the_rest():
    d = _detector()
    conn = Conn(["digital-services", "secret"], {"digital-services": _manifest(), "secret": _manifest(read="members")})
    out = asyncio.run(d.projects(conn, TODAY))
    assert out["project_events"] == 0 and conn.puts == ["digital-services"], "a baseline, and no look at the private one"
    later = _manifest()
    later["docs"].append({"slug": "decisions/2026-12-01-b", "type": "decision", "title": "Decision B"})
    conn.live["digital-services"] = later
    out = asyncio.run(d.projects(conn, TODAY))
    assert out["project_events"] == 1
    assert asyncio.run(d.projects(Conn([], {}), TODAY)) == {"projects_live": 0, "project_events": 0}
    assert "projects" in d.DETECTORS
