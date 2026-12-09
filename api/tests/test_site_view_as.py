"""A manager's "View as: Manager · Member · Public" on a project site (design study
2026-11-21, D1): the api only ever NARROWS what a viewer may see. Fictional data only."""
import importlib.util
import itertools
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _ps():
    spec = importlib.util.spec_from_file_location("projectsites_viewas", os.path.join(ROOT, "modules", "projectsites.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_view_as_public_only_narrows():
    ps = _ps()
    for member, manager, padmin in itertools.product([True, False], repeat=3):
        real = {"member": member, "manager": manager, "project_admin": padmin}
        for as_ in (None, "", "member", "public", "manager", "admin", "MEMBER"):
            got = ps.narrow_access(real, as_)
            for k in real:
                assert not (got[k] and not real[k]), f"{as_} gave {k} to {real}"
    assert ps.narrow_access({"member": True, "manager": True, "project_admin": True}, "public") == \
        {"member": False, "manager": False, "project_admin": False}
    assert ps.narrow_access({"member": True, "manager": True, "project_admin": True}, "member") == \
        {"member": True, "manager": False, "project_admin": False}
    assert ps.narrow_access({"member": False, "manager": False, "project_admin": False}, "member")["member"] is False, \
        "a non-member asking to be seen as a member stays a non-member"
    assert ps.narrow_access({"member": True, "manager": True, "project_admin": False}, "manager") == \
        {"member": True, "manager": True, "project_admin": False}, "an unknown value changes nothing"


def test_only_a_read_is_narrowed_and_the_site_read_reports_the_real_access():
    src = open(os.path.join(ROOT, "routers", "project_sites.py"), encoding="utf-8").read()
    body = src[src.index("async def _access("):src.index("\nasync def _waiting(")]
    assert 'request.method in ("GET", "HEAD")' in body, "a write never takes ?as="
    assert "ps.narrow_access(real, as_)" in body
    assert '"person": None if as_ == "public" else person' in body, "as the public: nothing waits on a person"
    live = src[src.index("async def live("):src.index("\nPUBLICATIONS_SQL")]
    assert '"real_manager": access["real"]["manager"]' in live and '"as": access["as"]' in live
    # Every read goes through _access, so the source and the files narrow too.
    for fn in ("live", "source", "standalone_file"):
        f = src[src.index(f"async def {fn}("):]
        assert "await _access(request, project)" in f[:f.index("\n@") if "\n@" in f else len(f)], fn
