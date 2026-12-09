"""The licence set (routers/licenses._load) is built once and shared (performance #1126).

_load() is ~a dozen queries over the contract grain (0.7-1.6s each on prod; 8 at once all
took ~4.5s). Every licences endpoint but /oce/licenses ran it per request, so a crawler
walking the master agreement pages (/master-orders) at ~1/s took the site to 504 for 15
minutes on 2026-10-30. Endpoints read _loaded(): one build per TTL, single flight.
"""
import ast
import asyncio
import os

import routers.licenses as L

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = open(os.path.join(API, "routers", "licenses.py"), encoding="utf-8").read()


def _callers_of(src, name):
    tree = ast.parse(src)
    out = set()
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for n in ast.walk(fn):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == name:
                    out.add(fn.name)
    return out


def test_no_endpoint_builds_the_licence_set_itself():
    assert _callers_of(SRC, "_load") == {"_loaded"}, (
        "an endpoint calls _load() directly: read the shared set through _loaded()")
    assert len(_callers_of(SRC, "_loaded")) >= 8


def _run(coro):
    return asyncio.run(coro)


def _with_fake_load(rows_available=True):
    calls = []

    async def fake_load():
        calls.append(1)
        await asyncio.sleep(0.05)
        if not rows_available:
            return {"available": False, "reason": "down"}
        return {"available": True, "rows": [{"contract_id": "MA1", "v": 1}],
                "in_approval": [{"contract_id": "X"}], "classes": {}}
    return fake_load, calls


def test_concurrent_callers_share_one_build_and_get_their_own_rows():
    real = L._load
    fake, calls = _with_fake_load()
    L._load = fake
    L.clear_cache(payload=False)
    try:
        async def go():
            first = await asyncio.gather(*(L._loaded() for _ in range(8)))
            first[0]["rows"][0]["v"] = 99           # a caller annotating its rows
            first[0]["rows"].append({"contract_id": "junk"})
            again = await L._loaded()
            return first, again
        first, again = _run(go())
        assert len(calls) == 1, f"8 concurrent callers built the set {len(calls)} times"
        assert all(f["available"] for f in first)
        assert again["rows"] == [{"contract_id": "MA1", "v": 1}], "a caller's edit leaked into the shared set"
        assert len(calls) == 1
        L.clear_cache(payload=False)
        _run(L._loaded())
        assert len(calls) == 2, "clear_cache did not force a rebuild"
    finally:
        L._load = real
        L.clear_cache(payload=False)


def test_a_failed_build_is_not_kept():
    real = L._load
    fake, calls = _with_fake_load(rows_available=False)
    L._load = fake
    L.clear_cache(payload=False)
    try:
        assert _run(L._loaded())["available"] is False
        _run(L._loaded())
        assert len(calls) == 2, "an unavailable licence set was cached"
    finally:
        L._load = real
        L.clear_cache(payload=False)


def test_a_swapped_load_never_reads_a_stale_set():
    real = L._load
    fake1, c1 = _with_fake_load()
    fake2, c2 = _with_fake_load()
    try:
        L._load = fake1
        L.clear_cache(payload=False)
        _run(L._loaded())
        L._load = fake2
        _run(L._loaded())
        assert (len(c1), len(c2)) == (1, 1)
    finally:
        L._load = real
        L.clear_cache(payload=False)


def test_every_decision_that_changes_the_set_clears_it_through_the_one_owner():
    for rel in ("routers/review.py", "routers/opportunity_contribute.py"):
        src = open(os.path.join(API, rel), encoding="utf-8").read()
        assert "lic._CACHE.clear()" not in src, f"{rel} clears the payload but not the shared set"
        assert "clear_cache(" in src, rel
    review = open(os.path.join(API, "routers", "review.py"), encoding="utf-8").read()
    i = review.index("_refresh_digital_reform_soon()\n        try:")
    assert "clear_cache(payload=False)" in review[i:i + 400], (
        "an accepted category changes digital_contract_enrichment: the shared set must be rebuilt")
