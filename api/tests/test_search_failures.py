"""Review M11 (owner, 2026-11-15): an internal failure is a 503 with `no-store`, never a cacheable
200 "no data" (the pattern of routers/districtdata._unavailable).

`/get/search` and `/get/search/suggest` drop a group whose query failed (`_rows` answers []), so an
EMPTY answer with a failed query could not tell "no matches" from "broken": it is now a 503. A
partial answer (some group found something) is still served, `no-store` and `incomplete`, and a
table not built yet (a fresh environment, CI's empty stack) is neither
(test_review_lows_api_routers.py::test_a_missing_table_is_not_a_failed_search).
"""
from unittest.mock import AsyncMock, patch

import pytest

from tests.test_search import _fake_rows, _real


def _with_failing(table_fragment):
    """select_safe as test_search's canned rows, except a query naming `table_fragment` raises."""
    def rows(sql, params):
        if table_fragment in sql.lower():
            raise RuntimeError("connection reset")
        return _fake_rows(sql, params)
    return rows


@pytest.fixture
def db():
    with patch("routers.search.PostgresModelAsync.select_safe", new_callable=AsyncMock) as m, \
         patch("routers.search.contractgrain", _real("contractgrain")):
        yield m


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/get/search", "/get/search/suggest"])
async def test_a_failed_search_that_found_nothing_is_a_503_no_store(client, db, path):
    db.side_effect = RuntimeError("timeout")
    r = await client.get(path, params={"q": "garcia"})
    assert r.status_code == 503
    assert r.headers["cache-control"] == "no-store"
    assert r.json()["incomplete"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/get/search", "/get/search/suggest"])
async def test_a_search_that_answered_is_a_cacheable_200(client, db, path):
    db.side_effect = _fake_rows
    r = await client.get(path, params={"q": "health"})
    assert r.status_code == 200
    assert r.json()["incomplete"] is False
    assert "no-store" not in r.headers.get("cache-control", "")


@pytest.mark.asyncio
async def test_no_matches_without_a_failure_is_a_200(client, db):
    db.side_effect = lambda sql, params: []
    r = await client.get("/get/search", params={"q": "zzqx"})
    assert r.status_code == 200
    assert r.json()["total"] == 0 and r.json()["incomplete"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/get/search", "/get/search/suggest"])
async def test_a_partial_answer_is_served_no_store_and_marked(client, db, path):
    db.side_effect = _with_failing("wegov_orgs")
    r = await client.get(path, params={"q": "health"})
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    body = r.json()
    assert body["incomplete"] is True
    if path == "/get/search":
        assert body["total"] > 0
        assert "organizations" not in {g["type"] for g in body["groups"]}
    else:
        assert body["suggestions"]
