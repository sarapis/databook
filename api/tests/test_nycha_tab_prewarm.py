"""#1516: each NYCHA tab's unfiltered view is warmed at startup and after a cache clear.

The cache is per process and keyed on the request's arguments, so a warm only helps when it
fills the SAME keys a reader's request makes. These tests pin that: the keys the warm fills
are the ones the controller's default URLs produce, and the defaults it uses are the
controller's own.
"""
import asyncio
import importlib
import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CONTROLLER = (ROOT / "app/app/Http/Controllers/Organizations.php").read_text()


@pytest.fixture
def nycha(monkeypatch):
    mod = importlib.import_module("routers.nycha")
    monkeypatch.setattr(mod, "_not_ready", lambda domain, empty: None)
    monkeypatch.setattr(mod, "_spending_fy_missing", lambda fy: False)
    keys = []

    async def record(key, fn):
        keys.append(key)
        return {"available": True, "latest_year": 2026} if key == "nycha:spending:summary" else {"available": True}
    monkeypatch.setattr(mod, "_cached_async", record)
    vendors = []

    async def vendors_page(fn, *args):
        vendors.append(args)
        return {"available": True}
    monkeypatch.setattr(mod, "to_duckdb_thread", vendors_page)
    monkeypatch.setattr(mod, "_available", lambda d: True)
    mod._recorded = (keys, vendors)
    return mod


def test_the_warm_fills_the_keys_a_readers_unfiltered_request_makes(nycha):
    asyncio.run(nycha.prewarm_tab_defaults())
    keys, vendors = nycha._recorded
    # Each is what FastAPI builds from the URL Organizations.php sends for a tab opened bare.
    assert keys == [
        "nycha:budget:summary",
        "nycha:budget:units:None:basis:desc:1:50",           # /oce/nycha/budget/units
        "nycha:budget:rec:None:None:modified:desc:1:25",     # budget/records?limit=25&page=1&sort=modified&order=desc
        "nycha:revenue:summary",
        "nycha:revenue:sources:None:recognized:desc:1:50",   # /oce/nycha/revenue/sources
        "nycha:revenue:rec:None:None:recognized:desc:1:25",
        "nycha:contracts:summary",
        "nycha:contracts:None:None:current:desc:1:25",       # contracts?limit=25&page=1&sort=current&order=desc
        "nycha:spending:summary",
        "nycha:spending:dev:2026:spending:desc:1:50",        # by-development?sort=spending&limit=50&fiscal_year=<latest>
        "nycha:spend:rec:2026:None:None:None:amount:desc:1:25",
    ]
    assert vendors == [(None, "spending", "desc", 1, 25)]   # vendors?limit=25&page=1&sort=spending&order=desc


def _case(section):
    m = re.search(r"case '" + re.escape(section) + r"':(.*?)(?=\n\t\t\t\tcase '|\n\t\t\tdefault)", CONTROLLER, re.S)
    assert m, section
    return m.group(1)


@pytest.mark.parametrize("section,tab,part", [
    ("procurement-nycha-budget", "budget", "records"),
    ("procurement-nycha-revenue", "revenue", "records"),
    ("procurement-nycha-contracts", "contracts", "list"),
    ("procurement-nycha-spending", "spending", "records"),
    ("procurement-nycha-vendors", "vendors", "list"),
])
def test_the_warm_uses_the_controllers_own_defaults(nycha, section, tab, part):
    body = _case(section)
    want = nycha.TAB_DEFAULTS[tab][part]
    sort = re.search(r"textInput\('sort', '(\w+)'\)", body).group(1)
    assert sort == want["sort"], f"{section} opens sorted by {sort}"
    limits = {int(n) for n in re.findall(r"limit=(\d+)", body)} | {int(n) for n in re.findall(r"\$\w*lim\s*=\s*(\d+)", body)}
    assert want["limit"] in limits, f"{section} sends limit {limits}"


def test_the_spending_tab_development_list_matches_the_controller(nycha):
    body = _case("procurement-nycha-spending")
    assert "/oce/nycha/spending/by-development?sort=spending&limit=50" in body
    assert nycha.TAB_DEFAULTS["spending"]["by_development"] == {"sort": "spending", "limit": 50}


def test_a_review_decision_rewarms_after_it_clears():
    src = (ROOT / "api/routers/review.py").read_text()
    body = src[src.index("def _clear_nycha_cache"):]
    body = body[:body.index("\n\n\n")]
    assert body.index("nycha.clear_cache()") < body.index("nycha.rewarm_soon()")


def test_startup_runs_the_warm():
    src = (ROOT / "api/main.py").read_text()
    assert '("nycha-tabs", prewarm_tab_defaults)' in src


def test_rewarm_outside_a_loop_does_nothing(nycha):
    nycha.rewarm_soon()   # no running loop: returns without raising
