"""main.log_slow_requests: one `[slow]` line per api request taking API_SLOW_REQUEST_S (default
1s) or longer (performance, 2026-10-31). /master-orders cost ~1s on every call for weeks and
nothing recorded it (#1126, #1132). Run through the real app (the `client` fixture)."""
import logging
import os
import re

import pytest

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SLOW = "routers.slowlog"


def _lines(caplog):
    return [r for r in caplog.records if r.name == SLOW]


@pytest.mark.asyncio
async def test_a_slow_request_logs_one_line_with_its_route_and_never_its_query(client, caplog, monkeypatch):
    monkeypatch.setenv("API_SLOW_REQUEST_S", "0")
    with caplog.at_level(logging.INFO, logger=SLOW):
        resp = await client.get("/oce/budget/summary", params={"note": "someone@example.org"})
    (rec,) = _lines(caplog)
    assert rec.levelno == logging.INFO, "a log line, not a Sentry breadcrumb or event"
    assert re.fullmatch(rf"\[slow\] GET /oce/budget/summary \d+\.\d{{3}}s {resp.status_code} "
                        r"route=/oce/budget/summary", rec.getMessage()), rec.getMessage()
    assert "example.org" not in rec.getMessage(), "the query string is never logged"


@pytest.mark.asyncio
async def test_a_fast_request_logs_nothing(client, caplog, monkeypatch):
    monkeypatch.setenv("API_SLOW_REQUEST_S", "60")
    with caplog.at_level(logging.INFO, logger=SLOW):
        await client.get("/oce/budget/summary")
    assert _lines(caplog) == []


def test_it_is_the_outermost_middleware_and_defaults_to_one_second():
    src = open(os.path.join(API, "main.py"), encoding="utf-8").read()
    i = src.index("async def log_slow_requests(")
    assert not re.search(r'@app\.middleware\(|add_middleware\(', src[i:]), \
        "a middleware registered after it would sit outside its timing"
    assert 'os.getenv("API_SLOW_REQUEST_S", "1.0")' in src
    assert 'logging.getLogger("routers.slowlog")' in src, "INFO is kept only under the app's own logger roots"
