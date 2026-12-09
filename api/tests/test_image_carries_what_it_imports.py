"""The api image pins numpy and shapely only if code that runs in it imports them.

Dropped 2026-10-02: after the FDNY battalion code was retired (#544), nothing in api/
imported shapely, and numpy was there only because shapely required it (`pip show
numpy` -> Required-by: shapely). scripts/build_district_geo.py still uses shapely,
but it runs on a developer machine. If api/ code imports either again, the pin must
come back with it, or the import fails in the image while the host suite passes.
"""
import os
import re

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _imported_in_api(mod):
    pat = re.compile(rf"^\s*(import|from)\s+{mod}\b", re.M)
    hits = []
    for root, dirs, files in os.walk(API):
        dirs[:] = [d for d in dirs if d not in ("tests", "__pycache__")]
        for f in files:
            if f.endswith(".py"):
                p = os.path.join(root, f)
                if pat.search(open(p, encoding="utf-8", errors="ignore").read()):
                    hits.append(os.path.relpath(p, API))
    return hits


def _pinned(name):
    deps = open(os.path.join(API, "dependencies"), encoding="utf-8").read()
    return bool(re.search(rf"^{name}==", deps, re.M | re.I))


def test_numpy_and_shapely_are_pinned_exactly_when_api_code_imports_them():
    for mod in ("shapely", "numpy"):
        users = _imported_in_api(mod)
        assert bool(users) == _pinned(mod), (
            f"{mod}: imported by {users or 'nothing'} but "
            f"{'pinned' if _pinned(mod) else 'NOT pinned'} in api/dependencies")
