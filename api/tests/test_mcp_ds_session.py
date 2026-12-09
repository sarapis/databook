"""The Digital Services tools' reads of the api share ONE HTTP session for the life of the MCP
process (design study 2026-11-20, step 5): each uncached call used to open and close a session
and its connection pool of its own."""
import asyncio
import os
import sys

import pytest

if os.environ.get('REQUIRE_MCP') != '1':
    pytest.importorskip('mcp')

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, API)
import mcp_server as ms  # noqa: E402


class _Resp:
    status = 200

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    def raise_for_status(self):
        pass

    async def json(self, content_type=None):
        return {"rows": [1]}


def test_every_uncached_read_uses_the_one_session_and_none_is_closed(monkeypatch):
    made, got = [], []

    class Session:
        closed = False

        def __init__(self, *a, **k):
            made.append(self)

        def get(self, url, headers=None, timeout=None):
            got.append((self, url, timeout.total))
            return _Resp()

        async def close(self):
            self.closed = True

    monkeypatch.setattr(ms.aiohttp, "ClientSession", Session)
    monkeypatch.setattr(ms, "_ds_session", None)
    ms._ds_cache.clear()

    async def reads():
        return [await ms._ds_get("/oce/example", n=i) for i in range(3)]
    assert asyncio.run(reads()) == [{"rows": [1]}] * 3
    assert len(made) == 1 and len(got) == 3 and all(s is made[0] for s, _, _ in got)
    assert not made[0].closed and {t for _, _, t in got} == {90}, "the 90 s wait is unchanged"
    asyncio.run(ms._ds_get("/oce/example", n=9))
    assert len(made) == 2, "a new event loop gets a session of its own"
    ms._ds_cache.clear()
