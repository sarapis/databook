"""An independent body's stored parent is not stated on its own page until reviewed (option from
the 2026-11-17 titles review, entry 9): EEPC read "Reports to Mayor's Office" beside its own
description, "an independent City agency". The org chart keeps the link."""
import importlib.util
import os

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_the_profile_drops_an_unreviewed_parent_and_the_chart_keeps_it():
    spec = importlib.util.spec_from_file_location("orgfilter_p", os.path.join(API, "modules", "orgfilter.py"))
    of = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(of)
    assert "Advisory or Regulatory Organization" in of.PARENT_UNREVIEWED_TYPES
    src = open(os.path.join(API, "main.py"), encoding="utf-8").read()
    guard = "if r.get('type') in orgfilter.PARENT_UNREVIEWED_TYPES:"
    assert guard in src
    body = src[src.index(guard):src.index("return _org_payload(out)", src.index(guard))]
    assert "r['parent_id'] = r['parent_name'] = r['parent_type'] = None" in body and "r['joint_parents'] = []" in body
    assert src.count("in orgfilter.PARENT_UNREVIEWED_TYPES") == 1, "only the profile drops it; the chart keeps the link"
