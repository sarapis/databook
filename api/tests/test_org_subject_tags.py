"""The agencies' subject tags are hidden until someone reviews them (owner, 2026-11-14).

`wegov_orgs.tags` holds legacy values from the retired Airtable base. No code writes them
and nobody reviewed them, and many are wrong. The column and its data stay; no public
reader serves them and no page shows them.

The api side rides on `orgprivate.strip()`, which every public whole-row org read already
calls (test_org_private_columns.py guards that); the tags are its UNREVIEWED_COLUMNS.
"""
import importlib.util
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))


def _orgprivate():
    spec = importlib.util.spec_from_file_location(
        "orgprivate_real", os.path.join(ROOT, "api", "modules", "orgprivate.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_the_tags_are_stripped_from_every_payload_shape():
    op = _orgprivate()
    assert "tags" in op.UNREVIEWED_COLUMNS
    wrapped = {"rows": [{"id": 1, "name": "DOC", "tags": '["Civic Services"]'}, {"id": 2, "name": "x"}]}
    assert op.strip(wrapped) == {"rows": [{"id": 1, "name": "DOC"}, {"id": 2, "name": "x"}]}
    assert op.strip([{"id": 1, "tags": "[]"}]) == [{"id": 1}]
    assert op.strip({"id": 1, "tags": "[]"}) == {"id": 1}


def test_no_page_shows_an_org_tag():
    views = os.path.join(ROOT, "app", "resources", "views")
    for name in ("orgsAgencies.blade.php", "orgsAll.blade.php", os.path.join("sub", "orgheader.blade.php")):
        v = open(os.path.join(views, name)).read()
        assert not re.search(r"\[['\"]tags['\"]\]", v), name
        assert "filter-tags" not in v and "tagFlt" not in v, name
    ctl = open(os.path.join(ROOT, "app", "app", "Http", "Controllers", "Organizations.php")).read()
    assert "defTag" not in ctl
