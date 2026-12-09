"""The budget explorer's and budget/revenue caches are BOUNDED (review 2026-11-14 M7): their keys carry
a caller's fiscal_year and vs= list, and a plain dict kept one full payload per variant until the 3 GB
container was OOM-killed."""
import asyncio

from cachetools import TTLCache

from routers import budget_revenue as br
from routers import budget_stages as bs


def test_both_caches_are_bounded_ttl_caches():
    for mod in (bs, br):
        assert isinstance(mod._CACHE, TTLCache), mod.__name__
        assert 0 < mod._CACHE.maxsize <= 2048


def test_a_thousand_fiscal_years_keep_the_cache_at_its_bound(monkeypatch):
    monkeypatch.setattr(bs, "_CACHE", TTLCache(maxsize=bs._CACHE.maxsize, ttl=bs._TTL))

    async def fill():
        for fy in range(1000):
            await bs._memo(f"org:1:{fy}::None", lambda: _payload())
    async def _payload():
        return {"available": True, "rows": [0] * 10}
    asyncio.run(fill())
    assert len(bs._CACHE) == bs._CACHE.maxsize
