"""A facility's page (routers/facilities.py; Following plan §6d): the record and the capital projects mapped at it."""
import importlib.util
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _load():
    sys.modules.setdefault("postgrex", types.SimpleNamespace(PostgresModelAsync=None))
    spec = importlib.util.spec_from_file_location("_facilities", os.path.join(ROOT, "api", "routers", "facilities.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


f = _load()


def test_only_projects_mapped_within_about_120_metres_count_nearest_first():
    lat, lng = 40.7000, -73.9500
    rows = [{"fms_id": "far", "description": "B", "lat": 40.7020, "lng": -73.9500},     # ~222 m
            {"fms_id": "near", "description": "A", "lat": 40.7005, "lng": -73.9500},    # ~56 m
            {"fms_id": "at", "description": "C", "lat": 40.7000, "lng": -73.9500},
            {"fms_id": "none", "description": "D", "lat": None, "lng": None}]
    got = f.nearby(lat, lng, rows)
    assert [r["fms_id"] for r in got] == ["at", "near"]
    assert got[1]["metres"] == 56 and "lat" not in got[0]
    b = f.box(lat, lng)
    assert b[0] < lat < b[1] and b[2] < lng < b[3]
    assert round((b[1] - b[0]) / 2 * 69, 3) == f.NEAR_MILES


def test_the_endpoint_is_mounted_and_its_failures_are_never_a_cacheable_empty_answer():
    src = open(os.path.join(ROOT, "api", "routers", "facilities.py"), encoding="utf-8").read()
    assert "status_code=503" in src and '"no-store"' in src
    main = open(os.path.join(ROOT, "api", "main.py"), encoding="utf-8").read()
    assert "app.include_router(facilities_router)" in main
    assert f.UID.match("K010001") and f.UID.match("0" * 32) and not f.UID.match("a'b")
