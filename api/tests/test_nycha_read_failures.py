"""Review 2026-11-20 M11 and M12: a failed NYCHA read is never served as "no data".

M11: a query that raised inside an endpoint was a 500 `{"detail": ...}`; reqOCE decodes any status, so the page's
fallback never fired and it said "not yet available" or "No contracts match your filters". Now each JSON endpoint
answers the 503 `no-store` marked `read_failed`, in its own empty shape.

M12: the vendor rollup stored a None side when a lake FAILED to read, cached 24 h, so one failed read at the 04:00
pre-warm hid NYCHA activity on every vendor profile for a day. Now a side that is None because its lake failed
raises, and nothing is cached.
"""
import asyncio
import importlib
import json

import pytest
from fastapi.responses import JSONResponse


@pytest.fixture
def nycha(monkeypatch):
    mod = importlib.import_module("routers.nycha")
    monkeypatch.setattr(mod, "_CACHE", {})
    monkeypatch.setattr(mod, "_avail_why", {})
    return mod


def _is_read_failed(out, **shape):
    assert isinstance(out, JSONResponse), out
    assert out.status_code == 503 and out.headers["cache-control"] == "no-store"
    body = json.loads(out.body)
    assert body["read_failed"] is True and body["available"] is False
    for k, v in shape.items():
        assert body[k] == v, k
    return body


@pytest.mark.parametrize("call", [
    lambda m: m.nycha_contracts(),
    lambda m: m.nycha_contracts_summary(),
    lambda m: m.nycha_budget_units(),
    lambda m: m.nycha_spending_records(),
])
def test_a_query_that_fails_is_a_503_read_failed_not_a_500(nycha, monkeypatch, call):
    monkeypatch.setattr(nycha, "_not_ready", lambda domain, empty: None)
    monkeypatch.setattr(nycha, "_spending_years", lambda: [2025], raising=False)

    async def boom(key, fn):
        raise RuntimeError("IO Error: connection reset")
    monkeypatch.setattr(nycha, "_cached_async", boom)
    out = asyncio.run(call(nycha))
    _is_read_failed(out)


def test_the_list_endpoints_keep_their_list_shape(nycha, monkeypatch):
    monkeypatch.setattr(nycha, "_not_ready", lambda domain, empty: None)

    async def boom(key, fn):
        raise RuntimeError("x")
    monkeypatch.setattr(nycha, "_cached_async", boom)
    _is_read_failed(asyncio.run(nycha.nycha_contracts()), data=[], total=0, page=1, pages=1)


def _lakes(nycha, monkeypatch, contracts, spending):
    """`contracts`/`spending`: "absent" or "unreadable" (neither lake reads)."""
    def avail(domain):
        nycha._avail_why[domain] = contracts
        return False

    def spend():
        nycha._avail_why["nycha_spending"] = spending
        return False
    monkeypatch.setattr(nycha, "_available", avail)
    monkeypatch.setattr(nycha, "_spending_available", spend)


def test_a_rollup_with_a_failed_lake_is_refused_and_never_cached(nycha, monkeypatch):
    _lakes(nycha, monkeypatch, contracts="ok-but-unread", spending="unreadable")
    with pytest.raises(nycha.NychaUnreadable):
        nycha.vendor_activity_for_names(["ACME"])
    assert "nycha:vendor-rollup" not in nycha._CACHE, "a rollup with a failed side must not be kept 24 h"
    # the several-names path keeps the exact query, and the same rule
    with pytest.raises(nycha.NychaUnreadable):
        nycha.vendor_activity_for_names(["ACME", "ACME LLC"])
    assert not any(k.startswith("nycha:vendor-activity:") for k in nycha._CACHE)


def test_a_lake_not_ingested_yet_is_still_no_activity(nycha, monkeypatch):
    _lakes(nycha, monkeypatch, contracts="absent", spending="absent")
    assert nycha.vendor_activity_for_names(["ACME"]) is None


def test_the_vendor_activity_and_profile_endpoints_say_the_read_failed(nycha, monkeypatch):
    _lakes(nycha, monkeypatch, contracts="unreadable", spending="absent")
    _is_read_failed(asyncio.run(nycha.nycha_vendor_activity("ACME")))
    _is_read_failed(asyncio.run(nycha.nycha_vendor("ACME")), vendor="ACME", contract_list=[])


def test_a_contract_in_an_unreadable_lake_is_not_a_missing_contract(nycha, monkeypatch):
    _lakes(nycha, monkeypatch, contracts="unreadable", spending="absent")
    _is_read_failed(asyncio.run(nycha.nycha_contract("C1")))
    _lakes(nycha, monkeypatch, contracts="absent", spending="absent")
    assert asyncio.run(nycha.nycha_contract("C1")) == {"available": False}
