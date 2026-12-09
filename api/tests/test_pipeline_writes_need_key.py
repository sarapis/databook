"""Every write route under /pipeline needs the machine key (2026-10-02).

Until then none of them checked anything and nginx does not gate /pipeline/ on
api.databook.nyc, so anyone could deactivate a dataset or change its natural_key
(PATCH /pipeline/registry/{table}), start full data checks and stats rebuilds,
create normalizer configs, and write notes on unmapped entities.
"""
import ast
import os
from unittest.mock import AsyncMock, patch

import pytest

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WRITES = [
    ("PATCH", "/pipeline/registry/contracts?is_active=false"),
    ("POST", "/pipeline/auto-populate"),
    ("POST", "/pipeline/unmapped/1/resolve?notes=x"),
    ("POST", "/pipeline/briefing/refresh"),
    ("POST", "/pipeline/check"),
    ("POST", "/pipeline/rebuild-stats"),
    ("POST", "/pipeline/check/contracts"),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("method,path", WRITES)
@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}], ids=["no-key", "wrong-key"])
async def test_a_write_without_the_key_is_401_and_touches_nothing(client, method, path, headers):
    from routers import data_pipeline as dp
    with patch.object(dp.PostgresModelAsync, "execute", new_callable=AsyncMock) as ex:
        r = await client.request(method, path, headers=headers)
    assert r.status_code == 401, (path, r.status_code, r.text[:200])
    assert ex.await_count == 0, f"{path}: the database was written without a key"


@pytest.mark.asyncio
async def test_the_key_gets_past_the_guard(client):
    from routers import data_pipeline as dp
    with patch.object(dp.PostgresModelAsync, "execute", new_callable=AsyncMock) as ex:
        r = await client.post("/pipeline/unmapped/1/resolve?notes=x", headers={"X-API-Key": "test-secret-key"})
    assert r.status_code == 200, r.text[:200]
    assert ex.await_count == 1


@pytest.mark.asyncio
async def test_the_query_form_of_the_key_is_not_accepted(client):
    """?api_key= lands in uvicorn's access log in plaintext (#192)."""
    r = await client.post("/pipeline/check?api_key=test-secret-key")
    assert r.status_code == 401


def test_every_write_route_in_the_router_declares_the_guard():
    tree = ast.parse(open(os.path.join(API, "routers", "data_pipeline.py"), encoding="utf-8").read())
    writes, unguarded = 0, []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for d in node.decorator_list:
                if (isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)
                        and d.func.attr in ("post", "put", "patch", "delete")):
                    writes += 1
                    if not any(k.arg == "dependencies" and getattr(k.value, "id", "") == "_KEY" for k in d.keywords):
                        unguarded.append(node.name)
    assert writes >= 7, f"found only {writes} write routes: the scan is broken"
    assert not unguarded, f"write routes without the machine-key guard: {unguarded}"
