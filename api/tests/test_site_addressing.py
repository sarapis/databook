"""Addressing on project sites: who a question is waiting on, apart from who may read it
(PROJECT-SITES-PLAN decision 45; compiler v1.10.0, `to=`).

`audience` stays VISIBILITY, exactly public or members; `to` is ADDRESSING. These pin:
the rows hold `to` and write it back byte for byte (the conformance sample uses it on a
public and a members question); the editor's rules refuse an undeclared or repeated
name and the removal of one still in use; "waiting on you" counts only open public
questions addressed to the viewer, with the round rule; and who an addressee IS (its
email addresses) never leaves the editors' endpoint.
"""
import importlib.util
import json
import os
import re
from datetime import datetime, timezone

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SAMPLE = os.path.join(ROOT, "project-site/conformance/sample")
EXPECTED = os.path.join(ROOT, "project-site/conformance/expected/manifest.json")


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


sc = _load("sitecontent_a", "api/modules/sitecontent.py")
ps = _load("projectsites_a", "api/modules/projectsites.py")
sw = _load("sitewrite_a", "api/modules/sitewrite.py")
sw.sc, sw.ps = sc, ps
sa = _load("siteaddress_a", "api/modules/siteaddress.py")


def _model(root=SAMPLE):
    return json.loads(json.dumps(sc.parse_tree(root), default=str))


def _q(m, slug):
    return next(q for q in m["questions"] if q["slug"] == slug)


# --- the rows -------------------------------------------------------------------

def test_the_conformance_sample_is_addressed_so_the_round_trip_covers_it():
    m = _model()
    assert _q(m, "what-scope")["to"] == "reviewers"
    assert _q(m, "members-only")["to"] == "reviewers, ana"
    assert _q(m, "what-scope")["audience"] == "public", "addressing never changes visibility"
    assert set(m["config"]["addressees"]) == {"reviewers", "ana"}


def test_an_addressed_document_comes_back_byte_for_byte(tmp_path):
    sc.render_tree(_model(), str(tmp_path))
    rel = "content/guide.md"
    assert (tmp_path / rel).read_bytes() == open(os.path.join(SAMPLE, rel), "rb").read()


def test_a_question_addressed_after_it_was_written_puts_to_beside_its_audience():
    m = _model()
    q = _q(m, "cadence")
    assert q.get("to") is None and "to" not in q["attr_order"]
    q["to"] = "ana"
    block = sc._question_block(q)
    assert re.search(r"audience=public to=ana group=", block), block
    q["to"] = "reviewers, ana"
    assert 'to="reviewers, ana"' in sc._question_block(q)


def test_the_table_holds_to_in_its_own_column_and_the_people_apart():
    assert "ADD COLUMN IF NOT EXISTS addressed_to text" in sc.DDL
    assert "CREATE TABLE IF NOT EXISTS project_site_addressee_person" in sc.DDL
    # The people are never in the config the site is compiled from.
    assert "email" not in json.dumps(_model()["config"])


# --- the editor's rules -----------------------------------------------------------

def test_to_is_checked_against_the_declared_addressees():
    m = _model()
    assert sw.addressed_to(m, ["reviewers", "ana"]) == "reviewers, ana"
    assert sw.addressed_to(m, "ana,reviewers") == "ana, reviewers"
    assert sw.addressed_to(m, "") is None and sw.addressed_to(m, None) is None
    with pytest.raises(sw.Refused, match="no addressee platfrom"):
        sw.addressed_to(m, "platfrom")
    with pytest.raises(sw.Refused, match="twice"):
        sw.addressed_to(m, "ana ana")


def test_an_edit_can_address_and_unaddress_a_question():
    m = _model()
    q = sw.update_question(m, "cadence", {"to": ["ana"]})
    assert q["to"] == "ana"
    q = sw.update_question(m, "cadence", {"to": ""})
    assert q["to"] is None
    with pytest.raises(sw.Refused):
        sw.update_question(m, "cadence", {"to": "nobody"})


def test_a_new_question_takes_its_addressees():
    m = _model()
    q = sw.new_question(m, {"slug": "new-q", "audience": "public", "group": "scope",
                            "body_md": "New?", "to": "ana"})
    assert q["to"] == "ana"


def test_an_addressee_a_question_still_waits_on_cannot_be_removed():
    m = _model()
    with pytest.raises(sw.Refused, match="still wait on ana"):
        sw.set_addressees(m, [{"key": "reviewers", "name": "Reviewers"}])
    out = sw.set_addressees(m, [{"key": "reviewers", "name": "Reviewers"}, {"key": "ana", "name": "Ana"},
                                {"key": "platform-team", "name": "Platform team", "describes": "The UN team."}])
    assert list(out) == ["reviewers", "ana", "platform-team"]
    assert m["config"]["addressees"]["platform-team"] == {"name": "Platform team", "describes": "The UN team."}


def test_a_retired_question_releases_its_addressees():
    m = _model()
    sw.retire_question(m, "members-only")
    sw.update_question(m, "what-scope", {"to": None})
    assert sw.set_addressees(m, []) == {} and "addressees" not in m["config"]


@pytest.mark.parametrize("bad, msg", [({"key": "Bad Key", "name": "x"}, "lowercase"),
                                      ({"key": "ok", "name": " "}, "needs a name")])
def test_an_addressee_needs_a_key_and_a_name(bad, msg):
    with pytest.raises(sw.Refused, match=msg):
        sw.set_addressees(_model(), [bad])


def test_the_restore_and_edit_lists_carry_to():
    assert "to" in sw.QUESTION_EDITABLE and "to" in sw.QUESTION_RESTORED


# --- waiting on you ---------------------------------------------------------------

def _manifest(**over):
    m = json.load(open(EXPECTED))
    q = next(q for q in m["questions"] if q["slug"] == "what-scope")
    q.update(over)
    return m


R1 = datetime(2026, 9, 1, tzinfo=timezone.utc)          # the sample's round r1 opened


def _ps():
    import importlib.util
    spec = importlib.util.spec_from_file_location('projectsites_addr', os.path.join(ROOT, 'api', 'modules', 'projectsites.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _view(m, member):
    """What the router passes: the VIEWER's manifest (projectsites.for_viewer)."""
    return _ps().for_viewer('sample', m, {}, member=member)['manifest']


def test_an_open_public_question_addressed_to_you_waits_on_you():
    assert sa.waiting(_view(_manifest(), False), ["reviewers"], {}) == ["what-scope"]


def test_it_waits_on_nobody_else():
    assert sa.waiting(_view(_manifest(), False), ["ana"], {}) == []
    assert sa.waiting(_view(_manifest(), True), [], {}) == []


@pytest.mark.parametrize("over", [{"resolved": "#scope"}, {"hidden": True}])
def test_resolved_and_hidden_questions_do_not_wait(over):
    assert "what-scope" not in sa.waiting(_view(_manifest(**over), True), ["reviewers"], {})


def test_a_members_question_waits_on_members_only():
    """Phase 5 (2026-10-18): members answer members-only questions, so one waits on a
    member it is addressed to, and never on anyone else (their manifest lacks it)."""
    m = json.load(open(EXPECTED))
    assert "members-only" in [q["slug"] for q in m["questions"] if "ana" in sa.names(q)]
    assert sa.waiting(_view(m, False), ["ana"], {}) == [], 'not a member: it is not in their manifest'
    assert sa.waiting(_view(m, True), ["ana"], {}) == ["members-only"]
    turned = _manifest(audience="members")
    assert "what-scope" not in sa.waiting(_view(turned, False), ["reviewers"], {})
    assert "what-scope" in sa.waiting(_view(turned, True), ["reviewers"], {})


def test_your_answer_since_the_round_opened_takes_it_off_your_list():
    assert sa.waiting(_view(_manifest(), False), ["reviewers"], {"what-scope": R1.replace(day=2)}) == []


def test_an_answer_from_before_the_question_was_reasked_does_not_count():
    # Moved to round r2 (opened 2026-09-17): the 2026-09-02 answer answered the old wording.
    m = _manifest(asked="r2")
    assert sa.waiting(_view(m, False), ["reviewers"], {"what-scope": R1.replace(day=2)}) == ["what-scope"]


def test_waiting_on_counts_open_questions_per_addressee():
    assert sa.waiting_on(json.load(open(EXPECTED))) == {"reviewers": 2, "ana": 1}


def test_emails_are_cleaned_and_a_bad_one_refused_not_dropped():
    assert sa.clean_emails("B@x.org, a@x.org\nb@x.org") == ["a@x.org", "b@x.org"]
    assert sa.clean_emails(["a@x.org"]) == ["a@x.org"]
    with pytest.raises(ValueError, match="not an email"):
        sa.clean_emails("a@x.org, nobody")


# --- who an addressee is stays with the editors ------------------------------------

ROUTER = open(os.path.join(ROOT, "api/routers/project_sites.py")).read()


def _handler(name):
    m = re.search(r"\nasync def %s\(.*?(?=\n@router|\nasync def |\Z)" % name, ROUTER, re.S)
    assert m, name
    return m.group(0)


def test_the_people_are_read_only_by_the_editor_endpoints():
    readers = [n for n in re.findall(r"\nasync def (\w+)\(", ROUTER) if "siteaddress.people(" in _handler(n)]
    assert readers == ["content"]
    assert "await _editor(request, project)" in _handler("content")
    assert "await _project_admin(request, project)" in _handler("edit_addressees"), "Settings › Questions"


def test_the_live_payload_says_only_what_waits_on_this_viewer():
    live = _handler("live")
    assert 'out["waiting"] = await _waiting(project, access["person"], out["manifest"])' in live
    w = _handler("_waiting")
    assert "addressees_of(conn, project, person.email)" in w and "people(" not in w
    assert "out[\"manifest\"]" in live, "computed over the VIEWER's manifest, so nothing hidden is counted"
