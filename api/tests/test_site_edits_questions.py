"""site_edits.py edits a question's text too (owner, 2026-11-15): Time to hire's figures moved
(350 -> 288 days) and the members-wait question still typed the old number, which the edits file
could not reach. A question edit follows the document rule: each old text matches EXACTLY once,
and a refused edit changes nothing, documents included."""
import importlib.util
import json
import os

import pytest

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, "modules", rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


sw = _load("sitewrite_q", "sitewrite.py")
sw.sc, sw.ps = _load("sitecontent_q", "sitecontent.py"), _load("projectsites_q", "projectsites.py")

Q = "The median exam takes 350 days from the close of applications to an established list."


def _model():
    return {"documents": [{"slug": "time-to-hire", "kind": "document", "status": "published",
                           "title": "Time to hire", "body_md": "# Time\n\nThe median is 350 days.\n\n{{question:members-wait}}\n"}],
            "questions": [{"slug": "members-wait", "number": 7, "status": "open", "doc_slug": "time-to-hire",
                           "body_md": Q, "why_md": "It counts days.", "audience": "public", "to": None}],
            "pages": [], "config": {"project": {"id": "civil-service-reform"}, "audiences": {"public": {}}}}


def test_a_question_and_a_document_change_in_one_file():
    m = _model()
    spec = {"documents": {"time-to-hire": [["350 days", "288 days"]]},
            "questions": {"members-wait": {"body_md": [["takes 350 days", "takes 288 days"]],
                                           "why_md": [["counts days", "counts the days"]]}}}
    assert sw.apply_edits(m, spec) == ["time-to-hire"]
    assert sw.edited_questions(spec) == ["members-wait"]
    q = m["questions"][0]
    assert "takes 288 days" in q["body_md"] and q["why_md"] == "It counts the days."
    assert q["status"] == "open" and q["number"] == 7          # nothing but the text moved


def test_a_refused_question_edit_changes_nothing():
    for bad in ({"questions": {"members-wait": {"body_md": [["no such text", "x"]]}}},
                {"questions": {"members-wait": {"body_md": [["e", "x"]]}}},          # matches many times
                {"questions": {"nope": {"body_md": [["a", "b"]]}}},
                {"questions": {"members-wait": {"status": [["open", "resolved"]]}}},  # text fields only
                {"questions": {"members-wait": {}}},
                {"documents": {"time-to-hire": [["350 days", "288 days"]]},           # a good doc edit
                 "questions": {"members-wait": {"body_md": [["absent", "x"]]}}}):     # beside a bad one
        m = _model()
        was = json.dumps(m, sort_keys=True)
        with pytest.raises(sw.Refused):
            sw.apply_edits(m, bad)
        assert json.dumps(m, sort_keys=True) == was, f"a refused edit changed the model: {bad}"


def test_site_edits_writes_the_edited_questions_inside_the_publish_transaction():
    src = open(os.path.join(API, "site_edits.py"), encoding="utf-8").read()
    t = src.index("async with conn.transaction():")
    w = src.index("sitewrite.write_question(")
    assert t < w < src.index("sitebuild.publish("), "questions are written with the documents, before the publish"
    assert src.index("sitebuild.build(") < t, "built (figures gate) before anything is written"
