"""An org row's free text leaves the api with its literal escapes made real (modules/orgtext): 221 descriptions
(every community board) carried the two characters backslash-n, printed on every profile as text."""
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
spec = importlib.util.spec_from_file_location("_orgtext", os.path.join(ROOT, "api", "modules", "orgtext.py"))
ot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ot)


def test_literal_escapes_become_line_breaks():
    s = "Neighborhoods: LIC, Woodside\\n- Chair: A  \\r\\n- District Manager: B"
    assert ot.text(s) == "Neighborhoods: LIC, Woodside\n- Chair: A\n- District Manager: B"
    assert ot.text("plain") == "plain" and ot.text(None) is None


def test_every_payload_shape_is_cleaned():
    assert ot.clean({"rows": [{"description": "a\\nb"}]})["rows"][0]["description"] == "a\nb"
    assert ot.clean([{"description": "a\\nb", "name": "x\\ny"}]) == [{"description": "a\nb", "name": "x\\ny"}]
    assert ot.clean({"description": "a\\nb"}) == {"description": "a\nb"}
    assert ot.clean("error") == "error"


def test_every_org_payload_passes_through_it():
    for p in (("api", "main.py"), ("api", "routers", "place.py")):
        with open(os.path.join(ROOT, *p), encoding="utf-8") as fh:
            src = fh.read()
        assert src.count("orgprivate.strip(") == src.count("orgtext.clean(orgprivate.strip("), p
