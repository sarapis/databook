"""The NYCHA and payroll answer caches are bounded, whatever the callers send.

⚠⚠ THE DEFECT (Alix's full review 2026-11-10, M15): `routers/nycha.py`'s
`_CACHE` (keys embed q/sort/order/page, 24h TTL) and `routers/payroll.py`'s
`_MEMO` (keys embed q/agency, 1h TTL) were plain dicts with no eviction, so any
anonymous client could grow the api's memory by one entry per distinct query
string. Both are now `cachetools.TTLCache` with the same TTLs, as
`routers/buildings.py` already does.

The tests drive the real wrappers (`_cached`, `_cached_async`, `_memo`) with
maxsize + N distinct keys and check the cache never holds more than maxsize.
"""
import asyncio
import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from routers import nycha, payroll  # noqa: E402


def test_the_nycha_cache_keeps_its_day_long_ttl_and_a_bound():
    assert nycha._CACHE.ttl == 86400 and nycha._CACHE.maxsize == nycha._CACHE_MAX


def test_the_payroll_memo_keeps_its_hour_long_ttl_and_a_bound():
    assert payroll._MEMO.ttl == 3600 and payroll._MEMO.maxsize == payroll._MEMO_MAX


def test_the_nycha_sync_cache_never_grows_past_maxsize():
    nycha.clear_cache()
    n = nycha._CACHE_MAX + 300
    for i in range(n):
        assert nycha._cached(f"search|q={i}|page=1", lambda i=i: {"i": i}) == {"i": i}
    assert len(nycha._CACHE) <= nycha._CACHE_MAX
    # The newest entry is served from the cache, not recomputed.
    assert nycha._cached(f"search|q={n - 1}|page=1", lambda: {"i": "recomputed"}) == {"i": n - 1}
    nycha.clear_cache()
    assert len(nycha._CACHE) == 0


def test_the_nycha_async_cache_never_grows_past_maxsize(monkeypatch):
    async def inline(fn, *a):
        return fn(*a)
    monkeypatch.setattr(nycha, "to_duckdb_thread", inline)
    nycha.clear_cache()

    async def run():
        for i in range(nycha._CACHE_MAX + 300):
            await nycha._cached_async(f"vendors|q={i}", lambda i=i: [i])
    asyncio.run(run())
    assert len(nycha._CACHE) <= nycha._CACHE_MAX
    nycha.clear_cache()


def test_the_nycha_cache_survives_writes_from_many_pool_threads():
    """`_cached` runs on DuckDB pool threads; concurrent writes must not corrupt it."""
    nycha.clear_cache()
    errors = []

    def worker(t):
        try:
            for i in range(nycha._CACHE_MAX):
                nycha._cached(f"t{t}|{i}", lambda: i)
        except Exception as e:  # noqa: BLE001
            errors.append(e)
    threads = [threading.Thread(target=worker, args=(t,)) for t in range(8)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert not errors and len(nycha._CACHE) <= nycha._CACHE_MAX
    nycha.clear_cache()


def test_a_cached_none_is_still_a_hit():
    nycha.clear_cache()
    calls = []
    for _ in range(3):
        nycha._cached("empty", lambda: calls.append(1))
    assert calls == [1]
    nycha.clear_cache()


def test_the_payroll_memo_never_grows_past_maxsize():
    payroll._MEMO.clear()

    async def run():
        for i in range(payroll._MEMO_MAX + 300):
            async def make(i=i):
                return {"q": i}
            assert await payroll._memo(f"titles|q={i}|agency=", make) == {"q": i}
    asyncio.run(run())
    assert len(payroll._MEMO) <= payroll._MEMO_MAX
    payroll._MEMO.clear()
